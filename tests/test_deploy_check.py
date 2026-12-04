import importlib.util
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("deploy_check", Path(__file__).resolve().parents[1] / "scripts/deploy_check.py")
checks = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checks)


class DeploymentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        self.repo = self.home / "apps/tdl-bot"
        self.config = self.home / ".config/tdl-bot"
        self.state = self.home / ".local/state/tdl-bot"
        for path in (self.repo, self.config, self.state):
            path.mkdir(parents=True)
        self.env = self.config / "settings.env"
        self.env.write_text("TDL_BOT_REQUIRED_MOUNT=\n")
        self.db = self.state / "jobs.sqlite3"
        self.addCleanup(patch.stopall)
        patch.object(checks.Path, "home", return_value=self.home).start()
        self.mounts = patch.object(checks, "mountpoints", return_value=[]).start()

    def test_safe_purge(self):
        checks.purge_check()

    def test_media_overlap(self):
        self.env.write_text(f'TDL_BOT_MEDIA_DIR="{self.repo / "videos"}"\n')
        with self.assertRaisesRegex(ValueError, "overlaps"):
            checks.purge_check(True)

    def test_nested_mount(self):
        self.mounts.return_value = [self.repo / "mnt"]
        with self.assertRaisesRegex(ValueError, "mounted"):
            checks.purge_check(True)

    def test_missing_configuration(self):
        self.env.unlink()
        with self.assertRaisesRegex(ValueError, "Missing settings"):
            checks.purge_check(True)

    def test_symlink_path(self):
        self.state.rmdir()
        self.state.symlink_to(self.repo, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "symlinked"):
            checks.purge_check(True)

    def test_pending_records(self):
        with sqlite3.connect(self.db) as conn:
            conn.execute("CREATE TABLE jobs(status TEXT, finalize_state TEXT)")
            conn.execute("INSERT INTO jobs VALUES('running','blocked')")
            conn.execute("CREATE TABLE file_ops(applied INTEGER)")
            conn.execute("INSERT INTO file_ops VALUES(0)")
        self.assertEqual(checks.pending(self.db), (0, 0, 1, 1))
        with self.assertRaisesRegex(ValueError, "Unfinished"):
            checks.purge_check()
        checks.purge_check(True)
        self.assertTrue(self.db.is_file())

    def test_old_database(self):
        with sqlite3.connect(self.db) as conn:
            conn.execute("CREATE TABLE jobs(status TEXT)")
            conn.execute("INSERT INTO jobs VALUES('queued')")
        self.assertEqual(checks.pending(self.db), (1, 0, 0, 0))

    def test_invalid_configuration(self):
        self.env.write_text("TDL_BOT_MEDIA_DIR=/tmp/\\\npath\n")
        with self.assertRaises(ValueError):
            checks.settings(self.env)
        self.env.write_text("HOME=/tmp\n")
        with self.assertRaises(ValueError):
            checks.settings(self.env)

    def test_quoted_values(self):
        self.env.write_text('TDL_BOT_MEDIA_DIR="/tmp/my videos"\n')
        self.assertEqual(checks.settings(self.env)["TDL_BOT_MEDIA_DIR"], "/tmp/my videos")


if __name__ == "__main__":
    unittest.main()
