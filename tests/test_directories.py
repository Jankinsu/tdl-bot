from pathlib import Path
from unittest.mock import Mock, patch

from bot import Bot, parse_download_target
from common import BotTestCase
from downloader import Downloader
from media import Conflict, MediaError
from telegram_api import Telegram


class DirectoryTests(BotTestCase):
    def test_path_syntax(self):
        url = "https://t.me/telegram/123"
        for suffix, name, folder in [("", None, None), (" name.mp4", "name.mp4", None),
                                      ("\n剧集/01.mp4", "01.mp4", "剧集"),
                                      (" 剧集/", None, "剧集")]:
            self.assertEqual(parse_download_target(url + suffix), (url, name, folder))
        for bad in ("../x", "/x", "a/b/c", ".staging/x", "a/../x", "a\\b"):
            with self.subTest(bad=bad), self.assertRaises(MediaError):
                parse_download_target(url + " " + bad)

    def test_directory_scan_move_rename_delete(self):
        self.media.directory("剧集", create=True)
        self.file("episode.mp4")
        self.file("剧集/second.mp4")
        self.file("剧集/nested/ignored.mp4")
        self.file(".staging/1/secret.mp4")
        (self.root / "linked").symlink_to(self.root / "剧集", target_is_directory=True)
        self.assertEqual(self.media.directories(), ["剧集"])
        self.assertEqual(len(self.media.list_media()), 1)
        self.assertEqual(len(self.media.list_media(directory=None)), 2)
        info = self.media.get_media_info("episode.mp4")
        moved = self.media.move_media(info.relative_path, "剧集", info.identity)
        self.assertEqual(moved.relative_path, "剧集/episode.mp4")
        renamed = self.media.rename_media(moved.relative_path, "第一集", moved.identity)
        self.assertEqual(renamed.relative_path, "剧集/第一集.mp4")
        self.media.delete_media(renamed.relative_path, renamed.identity)
        self.assertFalse((self.root / renamed.relative_path).exists())
        self.assertEqual(self.media.search_media("剧集")[0].relative_path, "剧集/second.mp4")

    def test_move_conflict_and_recovery(self):
        self.file("episode.mp4")
        self.file("剧集/episode.mp4", b"untouched")
        info = self.media.get_media_info("episode.mp4")
        with self.assertRaises(Conflict):
            self.media.move_media(info.relative_path, "剧集", info.identity)
        self.assertEqual((self.root / "剧集/episode.mp4").read_bytes(), b"untouched")
        (self.root / "剧集/episode.mp4").unlink()
        with patch.object(self.db, "complete_op", side_effect=RuntimeError("crash")):
            with self.assertRaises(RuntimeError):
                self.media.move_media(info.relative_path, "剧集", info.identity)
        self.media.recover_renames()
        self.assertFalse(self.db.ops())
        self.assertTrue((self.root / "剧集/episode.mp4").is_file())

    def test_symlinks_and_unsafe_directories(self):
        self.file("real/clip.mp4")
        (self.root / "link").symlink_to(self.root / "real", target_is_directory=True)
        for name in ("link", "../outside", ".staging", "real/nested"):
            with self.subTest(name=name), self.assertRaises(MediaError):
                self.media.directory(name, create=True)
        with self.assertRaises(MediaError):
            self.media.get_media_info("link/clip.mp4")

    def test_target_persisted_and_archive_retry_stays_in_folder(self):
        self.file("剧集/第一集.mp4", b"existing")
        self.db.consume(1, url="https://t.me/telegram/1", requested_name="第一集",
                        chat_id=42, target_dir="剧集")
        self.db.set_preference("download_dir", "其他")
        row = self.db.next_job()
        self.assertEqual(row["target_dir"], "剧集")
        runner = Downloader(self.config, self.db, self.storage, self.media, Mock())
        def simulate(args, **kwargs):
            from types import SimpleNamespace
            (Path(args[args.index("-d") + 1]) / "clip.mp4").write_bytes(b"new")
            return SimpleNamespace(returncode=0)
        with patch("downloader.subprocess.run", side_effect=simulate):
            runner.execute_job(row)
        self.assertEqual(self.db.summary()[2], [1])
        runner.retry_archive(1, "第二集")
        with patch("downloader.subprocess.run") as run:
            runner.execute_job(self.db.next_job())
            run.assert_not_called()
        self.assertEqual((self.root / "剧集/第二集.mp4").read_bytes(), b"new")
        self.assertEqual((self.root / "剧集/第一集.mp4").read_bytes(), b"existing")

    def test_interactive_confirm_and_explicit_path(self):
        api = Mock(spec=Telegram)
        bot = Bot(self.config, self.db, api, self.storage, self.media)
        self.db.set_preference("download_mode", "interactive")
        def send(n, value):
            bot.process_update({"update_id": n, "message": {"from": {"id": 42},
                "chat": {"id": 42, "type": "private"}, "text": value}})
        def tap(n, token):
            bot.process_update({"update_id": n, "callback_query": {"id": "q", "from": {"id": 42},
                "data": token, "message": {"message_id": 1, "chat": {"id": 42, "type": "private"}}}})
        send(1, "https://t.me/telegram/1")
        self.assertIsNone(self.db.next_job())
        token = api.send_message.call_args.args[2][0][0][1]
        tap(2, token)
        tap(3, token)
        self.assertEqual(self.db.summary()[0], {"queued": 1})
        send(4, "https://t.me/telegram/2 剧集/02.mp4")
        self.assertTrue((self.root / "剧集").is_dir())
        with self.db.connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE update_id=4").fetchone()
            self.assertEqual(row["target_dir"], "剧集")
            self.assertEqual(row["requested_name"], "02.mp4")
