"""SQLite owns queue, polling offset and recoverable file-operation intents."""
import sqlite3
import time
from contextlib import closing, contextmanager

SCHEMA = 3
MAX_PENDING = 20


def now():
    return int(time.time())


class Database:
    def __init__(self, path):
        self.path = path

    @contextmanager
    def connect(self):
        conn = sqlite3.connect(self.path, timeout=20)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init_db(self, old_offset=None):
        existed = self.path.exists()
        with self.connect() as conn:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            if version > SCHEMA:
                raise RuntimeError("Database is newer than this version of tdl-bot")
            jobs_exist = conn.execute("SELECT 1 FROM sqlite_master WHERE name='jobs'").fetchone()
            if existed and jobs_exist and version < SCHEMA:
                path = self.path.with_name(f"{self.path.name}.pre-v{SCHEMA + 1}-{time.time_ns()}.bak")
                with path.open("xb"):
                    pass
                with closing(sqlite3.connect(path)) as backup:
                    conn.backup(backup)
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            conn.execute("""CREATE TABLE IF NOT EXISTS jobs (
                id INTEGER PRIMARY KEY AUTOINCREMENT, update_id INTEGER NOT NULL UNIQUE,
                url TEXT NOT NULL, chat_id INTEGER NOT NULL,
                status TEXT NOT NULL CHECK (status IN ('queued','running','done','failed')),
                created_at INTEGER NOT NULL, started_at INTEGER, finished_at INTEGER, error TEXT
            )""")
            conn.execute("CREATE INDEX IF NOT EXISTS jobs_by_status ON jobs(status,id)")
            if version < 1:
                conn.execute("ALTER TABLE jobs ADD COLUMN requested_name TEXT")
                conn.execute("ALTER TABLE jobs ADD COLUMN finalize_state TEXT")
                conn.execute("""CREATE TABLE job_files (
                    id INTEGER PRIMARY KEY, job_id INTEGER NOT NULL REFERENCES jobs(id),
                    relative_path TEXT NOT NULL, size_bytes INTEGER NOT NULL,
                    created_at INTEGER NOT NULL, identity TEXT NOT NULL,
                    UNIQUE(job_id,relative_path)
                )""")
                conn.execute("CREATE INDEX job_files_by_path ON job_files(relative_path)")
                conn.execute("""CREATE TABLE file_ops (
                    id INTEGER PRIMARY KEY, job_id INTEGER REFERENCES jobs(id),
                    source TEXT NOT NULL, target TEXT NOT NULL, identity TEXT NOT NULL,
                    size_bytes INTEGER NOT NULL, applied INTEGER NOT NULL DEFAULT 0
                )""")
                conn.execute("CREATE INDEX file_ops_by_job ON file_ops(job_id,applied,id)")
                conn.execute("PRAGMA user_version=1")
            if version < 2:
                conn.execute("ALTER TABLE job_files ADD COLUMN deleted_at INTEGER")
                conn.execute("ALTER TABLE file_ops ADD COLUMN operation TEXT NOT NULL DEFAULT 'move'")
                conn.execute("PRAGMA user_version=2")
            if version < 3:
                conn.execute("ALTER TABLE jobs ADD COLUMN target_dir TEXT NOT NULL DEFAULT ''")
                conn.execute("PRAGMA user_version=3")
            offset = 0
            if old_offset is not None and not conn.execute("SELECT 1 FROM state WHERE key='offset'").fetchone():
                try:
                    offset = int(old_offset.read_text().strip())
                except (OSError, ValueError):
                    pass
            conn.execute("INSERT OR IGNORE INTO state(key,value) VALUES('offset',?)", (str(offset),))
            conn.execute("""UPDATE jobs SET status='queued', started_at=NULL
                            WHERE status='running' AND finalize_state IS NULL""")

    def preference(self, key, default=""):
        with self.connect() as conn:
            row = conn.execute("SELECT value FROM state WHERE key=?", (key,)).fetchone()
            return row["value"] if row else default

    def set_preference(self, key, value):
        with self.connect() as conn:
            conn.execute("INSERT INTO state(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))

    def offset(self):
        with self.connect() as conn:
            return int(conn.execute("SELECT value FROM state WHERE key='offset'").fetchone()[0])

    def consume(self, update_id, *, url=None, requested_name=None, chat_id=None, target_dir=""):
        """Offset + accepting the download are one transaction, even on Telegram replay."""
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            offset = int(conn.execute("SELECT value FROM state WHERE key='offset'").fetchone()[0])
            if update_id < offset:
                return False, None
            reply = None
            if url:
                existing = conn.execute(
                    "SELECT id FROM jobs WHERE url=? AND status IN ('queued','running') LIMIT 1",
                    (url,)).fetchone()
                count = conn.execute(
                    "SELECT COUNT(*) FROM jobs WHERE status IN ('queued','running')").fetchone()[0]
                if existing:
                    reply = f"📌 相同链接已在队列中（任务 #{existing['id']}）"
                elif count >= MAX_PENDING:
                    reply = "⚠️ 当前待处理任务已达到上限 20 个，请稍后再试。"
                else:
                    result = conn.execute(
                        """INSERT INTO jobs(update_id,url,chat_id,status,created_at,requested_name,target_dir)
                           VALUES(?,?,?,'queued',?,?,?)""", (update_id, url, chat_id, now(), requested_name, target_dir))
                    reply = f"📥 已加入下载队列：任务 #{result.lastrowid}" + (f"\n保存目录：{target_dir}/" if target_dir else "")
            conn.execute("UPDATE state SET value=? WHERE key='offset'", (str(update_id + 1),))
            return True, reply

    def summary(self):
        with self.connect() as conn:
            counts = {r["status"]: r["n"] for r in conn.execute(
                "SELECT status, COUNT(*) n FROM jobs GROUP BY status")}
            active = conn.execute("""SELECT id FROM jobs WHERE status='running'
                                  AND COALESCE(finalize_state,'') != 'blocked' ORDER BY id LIMIT 1""").fetchone()
            blocked = [r["id"] for r in conn.execute(
                "SELECT id FROM jobs WHERE finalize_state='blocked' ORDER BY id")]
            return counts, active["id"] if active else None, blocked

    def next_job(self):
        with self.connect() as conn:
            return conn.execute("""SELECT * FROM jobs WHERE status='queued' OR
                (status='running' AND finalize_state='ready')
                ORDER BY CASE WHEN finalize_state='ready' THEN 0 ELSE 1 END, id LIMIT 1""").fetchone()

    def claim(self, job_id):
        with self.connect() as conn:
            return conn.execute("""UPDATE jobs SET status='running', started_at=?
                WHERE id=? AND status='queued'""", (now(), job_id)).rowcount == 1

    def finish(self, job_id, status, error=None):
        with self.connect() as conn:
            conn.execute("""UPDATE jobs SET status=?, finished_at=?, error=?, finalize_state=NULL
                            WHERE id=?""", (status, now(), error, job_id))
            if status == "done":
                conn.execute("DELETE FROM file_ops WHERE job_id=?", (job_id,))

    def history(self, url, job_id):
        with self.connect() as conn:
            result = conn.execute("""SELECT j.id FROM jobs j JOIN job_files f ON f.job_id=j.id
                WHERE url=? AND j.id!=? AND status='done' ORDER BY j.id DESC LIMIT 1""",
                                  (url, job_id)).fetchone()
            if not result:
                return []
            rows = conn.execute("SELECT * FROM job_files WHERE job_id=? ORDER BY id",
                                (result["id"],)).fetchall()
            # Never treat a subset of a multi-file download as a complete result.
            return [] if any(r["deleted_at"] is not None for r in rows) else rows

    def record_reused(self, job_id, rows):
        with self.connect() as conn:
            conn.executemany("""INSERT INTO job_files(job_id,relative_path,size_bytes,created_at,identity)
                              VALUES(?,?,?,?,?)""",
                             [(job_id, r["relative_path"], r["size_bytes"], now(), r["identity"]) for r in rows])
            conn.execute("UPDATE jobs SET status='done',finished_at=? WHERE id=?", (now(),job_id))

    def plan(self, entries, job_id=None):
        with self.connect() as conn:
            ids = []
            for source, target, identity, size in entries:
                ids.append(conn.execute("""INSERT INTO file_ops(job_id,source,target,identity,size_bytes)
                                            VALUES(?,?,?,?,?)""",
                                        (job_id, source, target, identity, size)).lastrowid)
            if job_id is not None:
                conn.execute("UPDATE jobs SET finalize_state='ready' WHERE id=?", (job_id,))
            return ids

    def plan_media_move(self, source, target, identity, size):
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("""SELECT 1 FROM file_ops WHERE
                (job_id IS NULL AND (source IN (?,?) OR target IN (?,?)))
                OR (job_id IS NOT NULL AND target=? AND identity=?) LIMIT 1""",
                (source, target, source, target, source, identity)).fetchone():
                return None
            if conn.execute("""SELECT 1 FROM job_files f JOIN jobs j ON f.job_id=j.id
                WHERE f.relative_path=? AND f.identity=? AND f.deleted_at IS NULL
                AND j.status IN ('queued','running') LIMIT 1""", (source, identity)).fetchone():
                return None
            # Existing deleted provenance at the destination must not cause a UNIQUE
            # constraint failure after the filesystem rename.
            if conn.execute("""SELECT 1 FROM job_files a JOIN job_files b ON a.job_id=b.job_id
                WHERE a.relative_path=? AND a.identity=? AND a.deleted_at IS NULL
                AND b.relative_path=? LIMIT 1""", (source, identity, target)).fetchone():
                return None
            return conn.execute("""INSERT INTO file_ops(job_id,source,target,identity,size_bytes)
                VALUES(NULL,?,?,?,?)""", (source, target, identity, size)).lastrowid

    def plan_delete(self, relative, identity, size):
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            # Protect files participating in unfinished renames or archives,
            # including already-applied members of a partially archived job.
            if conn.execute("""SELECT 1 FROM file_ops
                WHERE (job_id IS NULL AND (source=? OR target=?))
                   OR (job_id IS NOT NULL AND target=? AND identity=?)
                LIMIT 1""", (relative, relative, relative, identity)).fetchone():
                return None
            if conn.execute("""SELECT 1 FROM job_files f JOIN jobs j ON f.job_id=j.id
                WHERE f.relative_path=? AND f.identity=? AND f.deleted_at IS NULL
                AND j.status IN ('queued','running') LIMIT 1""", (relative, identity)).fetchone():
                return None
            return conn.execute("""INSERT INTO file_ops(job_id,source,target,identity,size_bytes,operation)
                VALUES(NULL,?, '',?,?,'delete')""", (relative, identity, size)).lastrowid

    def ops(self, job_id=None, pending=True):
        with self.connect() as conn:
            return conn.execute("SELECT * FROM file_ops WHERE job_id IS ?"
                                + (" AND applied=0" if pending else "") + " ORDER BY id",
                                (job_id,)).fetchall()

    def complete_op(self, op):
        with self.connect() as conn:
            if op["operation"] == "delete":
                conn.execute("""UPDATE job_files SET deleted_at=?
                                WHERE relative_path=? AND identity=? AND deleted_at IS NULL""",
                             (now(), op["source"], op["identity"]))
                conn.execute("DELETE FROM file_ops WHERE id=?", (op["id"],))
            elif op["job_id"] is None:
                conn.execute("""UPDATE job_files SET relative_path=?
                                WHERE relative_path=? AND identity=? AND deleted_at IS NULL""",
                             (op["target"], op["source"], op["identity"]))
                conn.execute("DELETE FROM file_ops WHERE id=?", (op["id"],))
            else:
                conn.execute("""INSERT INTO job_files(job_id,relative_path,size_bytes,created_at,identity)
                                VALUES(?,?,?,?,?)""",
                             (op["job_id"], op["target"], op["size_bytes"], now(), op["identity"]))
                conn.execute("UPDATE file_ops SET applied=1 WHERE id=?", (op["id"],))

    def drop_media_op(self, op_id):
        with self.connect() as conn:
            conn.execute("DELETE FROM file_ops WHERE id=? AND job_id IS NULL", (op_id,))

    def block(self, job_id, reason):
        with self.connect() as conn:
            conn.execute("UPDATE jobs SET finalize_state='blocked', error=? WHERE id=?", (reason, job_id))

    def retarget(self, job_id, name, targets):
        with self.connect() as conn:
            if conn.execute("""UPDATE jobs SET finalize_state='ready', error=NULL, requested_name=?
                               WHERE id=? AND status='running' AND finalize_state='blocked'""",
                            (name, job_id)).rowcount != 1:
                return False
            conn.executemany("UPDATE file_ops SET target=? WHERE id=? AND job_id=? AND applied=0",
                             [(target, oid, job_id) for oid, target in targets])
            return True
