import sqlite3

from common import BotTestCase


class DatabaseTests(BotTestCase):
    def test_migrate_real_legacy_schema_and_preserve_offset(self):
        self.db.path.unlink()
        with sqlite3.connect(self.db.path) as conn:
            conn.executescript("""
                CREATE TABLE state(key TEXT PRIMARY KEY, value TEXT NOT NULL);
                INSERT INTO state VALUES('offset','21');
                CREATE TABLE jobs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    update_id INTEGER NOT NULL UNIQUE, url TEXT NOT NULL, chat_id INTEGER NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('queued','running','done','failed')),
                    created_at INTEGER NOT NULL, started_at INTEGER, finished_at INTEGER, error TEXT
                );
                INSERT INTO jobs VALUES(2,20,'https://t.me/telegram/20',42,'running',1,2,NULL,NULL);
            """)
        self.db.init_db()
        self.db.init_db()
        self.assertEqual(self.db.offset(), 21)
        self.assertEqual(self.db.next_job()["id"], 2)
        self.assertEqual(self.db.next_job()["status"], "queued")
        backups = list(self.base.glob("*.bak"))
        self.assertEqual(len(backups), 1)
        with sqlite3.connect(backups[0]) as conn:
            self.assertEqual(conn.execute("SELECT status FROM jobs").fetchone()[0], "running")

    def test_migrate_offset_file_once(self):
        self.db.path.unlink()
        old = self.base / "offset"
        old.write_text("123")
        self.db.init_db(old)
        old.write_text("999")
        self.db.init_db(old)
        self.assertEqual(self.db.offset(), 123)

    def test_enqueue_atomic_with_replay_and_duplicate_url(self):
        url = "https://t.me/telegram/200"
        self.assertTrue(self.db.consume(22, url=url, requested_name="测试", chat_id=42)[0])
        self.assertFalse(self.db.consume(22, url=url, requested_name="other", chat_id=42)[0])
        self.assertIn("已在队列", self.db.consume(23, url=url, chat_id=42)[1])
        self.assertEqual(self.db.offset(), 24)
        self.assertEqual(self.db.next_job()["requested_name"], "测试")
        self.assertEqual(self.db.summary()[0], {"queued": 1})

    def test_queue_limit_and_newer_db_refused(self):
        for i in range(1, 22):
            result = self.db.consume(i, url=f"https://t.me/telegram/{i}", chat_id=42)
        self.assertIn("上限", result[1])
        self.assertEqual(self.db.summary()[0], {"queued": 20})
        with self.db.connect() as conn:
            conn.execute("PRAGMA user_version=99")
        with self.assertRaises(RuntimeError):
            self.db.init_db()
