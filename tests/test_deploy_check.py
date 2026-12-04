import importlib.util
import sqlite3
import os
import shutil
import subprocess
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
        home_patch = patch.object(checks.Path, "home", return_value=self.home)
        home_patch.start()
        self.addCleanup(home_patch.stop)
        mount_patch = patch.object(checks, "mountpoints", return_value=[])
        self.mounts = mount_patch.start()
        self.addCleanup(mount_patch.stop)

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



class UninstallShellTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.repo = self.home / "apps/tdl-bot"
        self.state = self.home / ".local/state/tdl-bot"
        self.config = self.home / ".config/tdl-bot"
        self.unit = self.home / ".config/systemd/user/tdl-bot.service"
        self.bin = self.home / "bin"
        self.media = self.home / "Downloads/telegram"
        for p in (self.repo / "scripts", self.state, self.config, self.unit.parent,
                  self.bin, self.media):
            p.mkdir(parents=True, exist_ok=True)
        source = Path(__file__).resolve().parents[1] / "scripts"
        for name in ("uninstall.sh", "deploy_check.py"):
            shutil.copyfile(source / name, self.repo / "scripts" / name)
        (self.config / "settings.env").write_text("TDL_BOT_REQUIRED_MOUNT=\n")
        self.unit.write_text("[Service]\n")
        (self.media / "keep.mp4").write_bytes(b"keep")
        self.log = self.home / "calls"
        self.stub("id", "#!/bin/sh\necho 1000\n")
        self.stub("systemctl", """#!/bin/sh
echo "$*" >> "$MOCK_LOG"
case "$2" in
 show-environment|disable|daemon-reload|reset-failed) exit 0 ;;
 stop) exit "${FAIL_STOP:-0}" ;;
 show)
   case "$4" in
     --property=LoadState) echo loaded ;;
     --property=ActiveState) echo inactive ;;
     --property=MainPID|--property=ControlPID) echo 0 ;;
     --property=ControlGroup|--property=DropInPaths) echo ;;
     *) exit 1 ;;
   esac ;;
 *) exit 1 ;;
esac
""")

    def stub(self, name, body):
        path = self.bin / name
        path.write_text(body)
        path.chmod(0o700)

    def run_script(self, *args, fail_stop=False):
        env = dict(os.environ, HOME=str(self.home),
                   PATH=str(self.bin) + ":" + os.environ["PATH"],
                   MOCK_LOG=str(self.log), FAIL_STOP="1" if fail_stop else "0")
        return subprocess.run(["bash", str(self.repo / "scripts/uninstall.sh"), *args],
                              env=env, capture_output=True, text=True)

    def test_dry_run_does_not_stop_or_remove(self):
        result = self.run_script("--purge", "--dry-run")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(self.unit.exists())
        self.assertFalse(any(line.startswith("--user stop") for line in self.log.read_text().splitlines()))

    def test_stop_failure_preserves_all_data(self):
        result = self.run_script("--purge", "--yes", fail_stop=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(self.unit.exists())
        self.assertTrue(self.repo.exists())
        self.assertTrue(self.state.exists())

    def test_normal_uninstall(self):
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.unit.exists())
        self.assertTrue(self.repo.exists())
        self.assertTrue(self.state.exists())

    def test_purge_preserves_media(self):
        result = self.run_script("--purge", "--yes")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.repo.exists())
        self.assertFalse(self.state.exists())
        self.assertTrue((self.media / "keep.mp4").exists())


if __name__ == "__main__":
    unittest.main()
