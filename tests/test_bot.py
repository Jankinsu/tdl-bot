from unittest.mock import Mock

from bot import Bot, parse_download
from common import BotTestCase
from telegram_api import Telegram


class BotTests(BotTestCase):
    def setUp(self):
        super().setUp()
        self.api = Mock(spec=Telegram)
        self.clock = 1
        self.bot = Bot(self.config, self.db, self.api, self.storage, self.media, lambda: self.clock)
        self.id = 0

    def send(self, text, user=42, chat_type="private"):
        self.id += 1
        self.bot.process_update({"update_id": self.id, "message": {
            "from": {"id": user}, "chat": {"id": 42, "type": chat_type}, "text": text,
        }})

    def tap(self, tok, user=42, chat_type="private"):
        self.id += 1
        self.bot.process_update({"update_id": self.id, "callback_query": {
            "id": "query", "from": {"id": user}, "data": tok,
            "message": {"message_id": 10, "chat": {"id": 42, "type": chat_type}},
        }})

    def test_legacy_and_named_links(self):
        self.assertEqual(parse_download("前缀 https://t.me/telegram/5 后缀"), ("https://t.me/telegram/5", None))
        self.send("https://t.me/c/101/5\n篮球训练")
        self.assertEqual(self.db.next_job()["requested_name"], "篮球训练")
        self.send("https://t.me/telegram/6\n../坏名字")
        self.assertEqual(self.db.summary()[0], {"queued": 1})
        self.assertEqual(self.db.offset(), 3)

    def test_non_owner_or_group_cannot_queue_or_use_callbacks(self):
        self.send("https://t.me/telegram/10", user=9)
        self.send("https://t.me/telegram/10", chat_type="group")
        self.tap(self.bot.tokens.make("menu"), user=9)
        self.tap(self.bot.tokens.make("menu"), chat_type="group")
        self.assertIsNone(self.db.next_job())
        self.api.send_message.assert_not_called()
        self.api.answer_callback.assert_not_called()
        self.assertEqual(self.db.offset(), 5)

    def test_telegram_rename_flow_confirm_and_replay(self):
        self.file("sample.mp4")
        self.send("/files")
        detail = self.api.send_message.call_args.args[2][0][0][1]
        self.tap(detail)
        rename = self.api.edit_message.call_args.args[3][0][0][1]
        self.tap(rename)
        self.send("新的名称")
        self.assertTrue((self.root / "sample.mp4").exists())
        apply = self.api.send_message.call_args.args[2][0][0][1]
        self.tap(apply)
        self.tap(apply)
        self.assertTrue((self.root / "新的名称.mp4").exists())
        self.assertFalse((self.root / "sample.mp4").exists())

    def test_expired_confirmation_does_not_modify_media(self):
        self.file("sample.mp4")
        info = self.media.get_media_info("sample.mp4")
        self.tap(self.bot.tokens.make("rename", info.name, info.identity))
        self.send("new")
        apply = self.api.send_message.call_args.args[2][0][0][1]
        self.clock += 301
        self.tap(apply)
        self.assertTrue((self.root / "sample.mp4").exists())

    def test_link_takes_precedence_while_waiting_for_rename(self):
        self.file("sample.mp4")
        info = self.media.get_media_info("sample.mp4")
        self.tap(self.bot.tokens.make("rename", info.name, info.identity))
        self.send("https://t.me/telegram/20")
        self.assertTrue((self.root / "sample.mp4").exists())
        self.assertEqual(self.db.next_job()["url"], "https://t.me/telegram/20")
        self.send("/cancel")
        self.assertIsNone(self.bot.session)

    def test_pagination_and_search(self):
        for i in range(13):
            self.file(f"video-{i:02}.mp4")
        self.send("/files")
        rows = self.api.send_message.call_args.args[2]
        self.assertEqual(len(rows), 12)
        self.tap(rows[8][0][1])
        self.assertIn("第 2/2 页", self.api.edit_message.call_args.args[2])
        self.send("/search VIDEO-01")
        self.assertIn("1 个视频", self.api.send_message.call_args.args[1])

    def test_archive_command_missing_argument_shows_usage(self):
        self.send("/archive")
        self.assertIn("用法", self.api.send_message.call_args.args[1])
