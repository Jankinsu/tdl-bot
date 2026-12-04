from dataclasses import replace
from unittest.mock import patch

from common import BotTestCase
from storage import Storage, StorageError


class StorageTests(BotTestCase):
    def test_unmounted_never_creates_dir(self):
        missing = self.base / "unmounted"
        storage = Storage(replace(self.config, media_dir=missing / "media", required_mount=missing))
        with self.assertRaises(StorageError):
            storage.check_download_space()
        self.assertFalse(missing.exists())

    def test_low_space_still_allows_renaming(self):
        self.file("clip.mp4")
        info = self.media.get_media_info("clip.mp4")
        with patch("storage.shutil.disk_usage") as usage:
            usage.return_value.free = 1
            with self.assertRaises(StorageError):
                self.storage.check_download_space()
            self.assertEqual(self.media.rename_media("clip.mp4", "safe", info.identity).name, "safe.mp4")

    def test_symlinked_media_root_refused(self):
        alias = self.base / "alias"
        alias.symlink_to(self.root)
        storage = Storage(replace(self.config, media_dir=alias))
        with self.assertRaises(StorageError):
            storage.check_media_access()
