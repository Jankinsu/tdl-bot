import sqlite3
from unittest.mock import Mock, patch

from bot import Bot
from common import BotTestCase
from downloader import Downloader
from media import MediaError
from storage import StorageError
from telegram_api import Telegram


class DeleteTests(BotTestCase):
    def test_delete_manual_video_and_keep_other_files(self):
        self.file("old.mp4")
        self.file("keep.mp4", b"keep")
        info = self.media.get_media_info("old.mp4")
        self.assertEqual(self.media.delete_media(info.name, info.identity), info)
        self.assertFalse((self.root / info.name).exists())
        self.assertEqual((self.root / "keep.mp4").read_bytes(), b"keep")
        self.assertEqual(self.db.ops(), [])

    def test_reject_stale_identity_and_unsafe_paths(self):
        self.file("old.mp4")
        info = self.media.get_media_info("old.mp4")
        self.file("old.mp4", b"replacement")
        self.file(".staging/1/hidden.mp4")
        self.file("album/sub.mp4")
        self.file("notes.txt")
        (self.root / "link.mp4").symlink_to(self.root / "old.mp4")
        (self.root / "directory.mp4").mkdir()
        for name in ("old.mp4", ".staging/1/hidden.mp4", "album/sub.mp4",
                     "../outside.mp4", "notes.txt", "link.mp4", "directory.mp4"):
            with self.subTest(name=name), self.assertRaises(MediaError):
                self.media.delete_media(name, info.identity)
        self.assertEqual((self.root / "old.mp4").read_bytes(), b"replacement")
        self.assertTrue((self.root / "link.mp4").is_symlink())
        self.assertEqual(self.db.ops(), [])

    def test_mount_failure_and_low_space(self):
        self.file("old.mp4")
        info = self.media.get_media_info("old.mp4")
        with patch.object(self.storage, "check_mount", side_effect=StorageError("offline")):
            with self.assertRaises(StorageError):
                self.media.delete_media(info.name, info.identity)
        self.assertTrue((self.root / info.name).exists())
        with patch.object(self.storage, "check_download_space", side_effect=StorageError("full")):
            self.media.delete_media(info.name, info.identity)
        self.assertFalse((self.root / info.name).exists())

    def test_recovery_after_unlink_before_commit(self):
        self.file("old.mp4")
        info = self.media.get_media_info("old.mp4")
        with patch.object(self.db, "complete_op", side_effect=RuntimeError("stop")):
            with self.assertRaises(RuntimeError):
                self.media.delete_media(info.name, info.identity)
        self.assertFalse((self.root / info.name).exists())
        self.assertEqual(self.db.ops()[0]["operation"], "delete")
        self.db.init_db()
        self.media.recover_renames()
        self.assertEqual(self.db.ops(), [])

    def test_recovery_before_unlink_and_replacement(self):
        for name in ("delete.mp4", "replace.mp4"):
            self.file(name)
            info = self.media.get_media_info(name)
            self.db.plan_delete(name, info.identity, info.size_bytes)
        self.file("replace.mp4", b"new content")
        self.media.recover_renames()
        self.assertFalse((self.root / "delete.mp4").exists())
        self.assertEqual((self.root / "replace.mp4").read_bytes(), b"new content")
        self.assertEqual(self.db.ops(), [])

    def test_protect_partially_archived_file(self):
        self.file("old.mp4")
        info = self.media.get_media_info("old.mp4")
        self.db.consume(1, url="https://t.me/telegram/1", chat_id=42)
        job = self.db.next_job()
        self.db.claim(job["id"])
        self.db.plan([(".staging/1/old.mp4", info.name, info.identity, info.size_bytes)], job["id"])
        with self.assertRaises(MediaError):
            self.media.delete_media(info.name, info.identity)
        self.assertTrue((self.root / info.name).exists())

    def test_delete_unrelated_conflict_target_allowed(self):
        self.file("old.mp4")
        info = self.media.get_media_info("old.mp4")
        self.db.consume(1, url="https://t.me/telegram/1", chat_id=42)
        job = self.db.next_job()
        self.db.claim(job["id"])
        self.db.plan([(".staging/1/old.mp4", info.name, "different", 100)], job["id"])
        self.media.delete_media(info.name, info.identity)
        self.assertFalse((self.root / info.name).exists())

    def test_history_preserves_all_members_and_prevents_partial_reuse(self):
        url = "https://t.me/telegram/1"
        infos = []
        for name in ("one.mp4", "two.mp4"):
            self.file(name)
            infos.append(self.media.get_media_info(name))
        self.db.consume(1, url=url, chat_id=42)
        job = self.db.next_job()
        self.db.claim(job["id"])
        with self.db.connect() as conn:
            for info in infos:
                conn.execute("""INSERT INTO job_files(job_id,relative_path,size_bytes,created_at,identity)
                             VALUES(?,?,?,?,?)""", (job["id"], info.name, info.size_bytes, 1, info.identity))
        self.db.finish(job["id"], "done")
        self.media.delete_media(infos[0].name, infos[0].identity)
        with self.db.connect() as conn:
            rows = conn.execute("SELECT * FROM job_files ORDER BY id").fetchall()
        self.assertEqual(len(rows), 2)
        self.assertIsNotNone(rows[0]["deleted_at"])
        self.assertIsNone(rows[1]["deleted_at"])
        self.assertEqual(self.db.summary()[0], {"done": 1})
        self.db.consume(2, url=url, chat_id=42)
        next_job = self.db.next_job()
        self.assertEqual(self.db.history(url, next_job["id"]), [])
        # Verify the worker actually chooses the download path.
        runner = Downloader(self.config, self.db, self.storage, self.media, Mock())
        with patch.object(runner, "_download", side_effect=MediaError("mock download")) as download:
            runner.execute_job(next_job)
        download.assert_called_once()

    def test_migrate_schema_one_preserves_moves(self):
        self.db.path.unlink()
        with sqlite3.connect(self.db.path) as conn:
            conn.executescript("""
                CREATE TABLE state(key TEXT PRIMARY KEY,value TEXT NOT NULL);
                INSERT INTO state VALUES('offset','42');
                CREATE TABLE jobs(id INTEGER PRIMARY KEY,update_id INTEGER UNIQUE,url TEXT,
                    chat_id INTEGER,status TEXT,created_at INTEGER,started_at INTEGER,
                    finished_at INTEGER,error TEXT,requested_name TEXT,finalize_state TEXT);
                CREATE TABLE job_files(id INTEGER PRIMARY KEY,job_id INTEGER,relative_path TEXT,
                    size_bytes INTEGER,created_at INTEGER,identity TEXT);
                CREATE TABLE file_ops(id INTEGER PRIMARY KEY,job_id INTEGER,source TEXT,
                    target TEXT,identity TEXT,size_bytes INTEGER,applied INTEGER DEFAULT 0);
                INSERT INTO jobs VALUES(1,41,'url',42,'done',1,1,2,NULL,NULL,NULL);
                INSERT INTO job_files VALUES(1,1,'old.mp4',5,1,'identity');
                INSERT INTO file_ops VALUES(1,NULL,'old.mp4','new.mp4','identity',5,0);
                PRAGMA user_version=1;
            """)
        self.db.init_db()
        self.db.init_db()
        self.assertEqual(self.db.offset(), 42)
        self.assertEqual(self.db.ops()[0]["operation"], "move")
        with self.db.connect() as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 3)
            self.assertIsNone(conn.execute("SELECT deleted_at FROM job_files").fetchone()[0])
        self.assertEqual(len(list(self.base.glob("*.bak"))), 1)


class DeleteBotTests(BotTestCase):
    def setUp(self):
        super().setUp()
        self.api = Mock(spec=Telegram)
        self.clock = 1
        self.bot = Bot(self.config, self.db, self.api, self.storage, self.media, lambda: self.clock)
        self.counter = 0
        self.file("sample.mp4")
        self.info = self.media.get_media_info("sample.mp4")

    def tap(self, token, user=42, chat_type="private"):
        self.counter += 1
        self.bot.process_update({"update_id": self.counter, "callback_query": {
            "id": "callback", "from": {"id": user}, "data": token,
            "message": {"message_id": 10, "chat": {"id": 42, "type": chat_type}}}})

    def begin(self):
        self.bot.command("/delete", "")
        self.tap(self.api.send_message.call_args.args[2][0][0][1])
        self.tap(self.api.edit_message.call_args.args[3][0][1][1])
        buttons = self.api.edit_message.call_args.args[3][0]
        return buttons[0][1], buttons[1][1]

    def test_confirm_and_replay(self):
        confirm, _ = self.begin()
        self.assertTrue((self.root / "sample.mp4").exists())
        self.tap(confirm)
        self.tap(confirm)
        self.assertFalse((self.root / "sample.mp4").exists())

    def test_cancel_expiry_and_non_owner(self):
        confirm, cancel = self.begin()
        self.tap(cancel)
        self.tap(confirm)
        self.assertTrue((self.root / "sample.mp4").exists())
        confirm, _ = self.begin()
        self.tap(confirm, user=9)
        self.tap(confirm, chat_type="group")
        self.clock += 301
        self.tap(confirm)
        self.assertTrue((self.root / "sample.mp4").exists())

    def test_replaced_between_confirmation_and_apply(self):
        confirm, _ = self.begin()
        self.file("sample.mp4", b"replacement")
        self.tap(confirm)
        self.assertEqual((self.root / "sample.mp4").read_bytes(), b"replacement")
