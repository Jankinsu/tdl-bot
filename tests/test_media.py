from unittest.mock import patch

from common import BotTestCase
from media import Conflict, MediaError, validate_name


class MediaTests(BotTestCase):
    def test_scan_legacy_manual_files_and_case_insensitive_search(self):
        self.file("Legacy.MP4")
        self.file("fresh.webm")
        self.file(".staging/1/clip.mp4")
        self.file("album/other.mp4")
        self.file("notes.txt")
        (self.root / "linked.mp4").symlink_to(self.root / "Legacy.MP4")
        self.assertEqual([m.name for m in self.media.list_media(sort="name")], ["fresh.webm", "Legacy.MP4"])
        self.assertEqual(self.media.search_media("gac")[0].name, "Legacy.MP4")

    def test_consecutive_rename_and_suffix(self):
        self.file("hello.mp4")
        old = self.media.get_media_info("hello.mp4")
        one = self.media.rename_media(old.name, "篮球.MP4", old.identity)
        two = self.media.rename_media(one.name, "又改了", one.identity)
        self.assertEqual(two.name, "又改了.mp4")
        self.assertEqual((self.root / two.name).read_bytes(), b"test file")
        self.assertFalse((self.root / old.name).exists())

    def test_conflicts_stale_handles_names_and_paths(self):
        self.file("source.mp4")
        self.file("target.mp4", b"untouched")
        old = self.media.get_media_info("source.mp4")
        with self.assertRaises(Conflict):
            self.media.rename_media(old.name, "target", old.identity)
        self.assertEqual((self.root / "target.mp4").read_bytes(), b"untouched")
        self.assertEqual(self.db.ops(), [])
        (self.root / old.name).write_bytes(b"replaced")
        with self.assertRaises(MediaError):
            self.media.rename_media(old.name, "another", old.identity)
        for bad in ["../evil", "/abs", "CON.mp4", "a\\b", ".hidden", "bad\nname", "x:", "AUX"]:
            with self.subTest(bad=bad), self.assertRaises(MediaError):
                validate_name(bad)
        with self.assertRaises(MediaError):
            self.media.get_media_info("../target.mp4")

    def test_atomic_no_replace_when_target_appears_after_check(self):
        self.file("source.mp4")
        old = self.media.get_media_info("source.mp4")
        import media
        move = media.atomic_move

        def writer(source, target):
            target.write_bytes(b"external copy")
            move(source, target)

        with patch("media.atomic_move", side_effect=writer), self.assertRaises(Conflict):
            self.media.rename_media(old.name, "race", old.identity)
        self.assertEqual((self.root / "race.mp4").read_bytes(), b"external copy")
        self.assertTrue((self.root / "source.mp4").exists())

    def test_recover_manual_rename_after_disk_before_commit(self):
        self.file("source.mp4")
        old = self.media.get_media_info("source.mp4")
        with patch.object(self.db, "complete_op", side_effect=RuntimeError("stop")), self.assertRaises(RuntimeError):
            self.media.rename_media(old.name, "new", old.identity)
        self.assertEqual(len(self.db.ops()), 1)
        self.media.recover_renames()
        self.assertEqual(self.db.ops(), [])
        self.assertTrue((self.root / "new.mp4").is_file())
