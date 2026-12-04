from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from config import Config
from database import Database
from media import Media
from storage import Storage


class BotTestCase(TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / "media"
        self.root.mkdir()
        self.config = Config("fake", 42, self.base, self.root, None, "", "", "/fake/tdl")
        self.db = Database(self.config.db_path)
        self.db.init_db()
        self.storage = Storage(self.config)
        self.media = Media(self.storage, self.db)

    def file(self, name, data=b"test file"):
        p = self.root / name
        p.parent.mkdir(exist_ok=True, parents=True)
        p.write_bytes(data)
        return p
