from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from common import BotTestCase
from downloader import Downloader


class DownloaderTests(BotTestCase):
    def setUp(self):
        super().setUp()
        self.events = []
        self.runner = Downloader(self.config, self.db, self.storage, self.media,
                                 lambda name, row, data: self.events.append((name, row["id"], data)))

    def job(self, name=None, number=1, url="https://t.me/telegram/10"):
        self.db.consume(number, url=url, requested_name=name, chat_id=42)
        return self.db.next_job()

    @staticmethod
    def simulate(args, **kwargs):
        folder = Path(args[args.index("-d") + 1])
        (folder / "b.mkv").write_bytes(b"bbb")
        (folder / "a.mp4").write_bytes(b"aaaa")
        return SimpleNamespace(returncode=0)

    def test_named_multiple_outputs_and_media_rename_updates_history(self):
        with patch("downloader.subprocess.run", side_effect=self.simulate):
            job = self.job("篮球")
            self.runner.execute_job(job)
        self.assertEqual(self.db.summary()[0], {"done": 1})
        self.assertEqual(sorted(x.name for x in self.root.glob("*.*") if x.is_file()),
                         ["篮球_01.mp4", "篮球_02.mkv"])
        info = self.media.get_media_info("篮球_01.mp4")
        self.media.rename_media(info.name, "实战", info.identity)
        with patch("downloader.subprocess.run") as run:
            self.runner.execute_job(self.job(number=2))
            run.assert_not_called()
        self.assertEqual(self.events[-1][0], "reused")
        self.assertIn("实战.mp4", [name for name, _, _ in self.events[-1][2]])
        self.assertEqual(self.db.summary()[0], {"done": 2})

    def test_default_name_and_empty_not_success(self):
        with patch("downloader.subprocess.run", side_effect=self.simulate):
            self.runner.execute_job(self.job())
        self.assertTrue((self.root / "a.mp4").exists())
        with patch("downloader.subprocess.run", return_value=SimpleNamespace(returncode=0)):
            self.runner.execute_job(self.job(number=2, url="https://t.me/telegram/11"))
        self.assertEqual(self.db.summary()[0], {"done": 1, "failed": 1})

    def test_conflict_retry_is_not_a_download_and_pending_keeps_position(self):
        self.file("篮球_02.mkv", b"existing")
        with patch("downloader.subprocess.run", side_effect=self.simulate) as run:
            self.runner.execute_job(self.job("篮球"))
            self.assertEqual(run.call_count, 1)
        self.assertEqual(self.db.summary()[2], [1])
        self.assertEqual((self.root / "篮球_02.mkv").read_bytes(), b"existing")
        self.assertFalse((self.root / "篮球_01.mp4").exists())
        self.runner.retry_archive(1, "训练")
        with patch("downloader.subprocess.run") as run:
            self.runner.execute_job(self.db.next_job())
            run.assert_not_called()
        self.assertTrue((self.root / "训练_01.mp4").is_file())
        self.assertTrue((self.root / "训练_02.mkv").is_file())
        self.assertEqual(self.db.summary()[0], {"done": 1})

    def test_interruption_mid_archive_recovers_without_redownload(self):
        commit = self.db.complete_op
        done = []

        def crash_on_second(op):
            if done:
                raise RuntimeError("power cut")
            commit(op)
            done.append(op["id"])

        with patch("downloader.subprocess.run", side_effect=self.simulate), \
                patch.object(self.db, "complete_op", side_effect=crash_on_second), self.assertRaises(RuntimeError):
            self.runner.execute_job(self.job("恢复"))
        self.assertEqual(len(self.db.ops(1)), 1)
        self.db.init_db()
        with patch("downloader.subprocess.run") as run:
            self.runner.execute_job(self.db.next_job())
            run.assert_not_called()
        self.assertEqual(self.db.summary()[0], {"done": 1})
        self.assertEqual(len(self.events[-1][2]), 2)

    def test_partial_attempt_not_reused(self):
        self.file(".staging/1/attempt-old/invalid.mp4")
        job = self.job()
        self.db.claim(job["id"])
        self.db.init_db()
        with patch("downloader.subprocess.run", side_effect=self.simulate):
            self.runner.execute_job(self.db.next_job())
        self.assertFalse((self.root / "invalid.mp4").exists())
        self.assertTrue((self.root / ".staging/1/attempt-old/invalid.mp4").exists())
