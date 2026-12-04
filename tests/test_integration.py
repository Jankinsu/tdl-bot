from dataclasses import replace
from urllib.parse import parse_qs
import json
from unittest.mock import MagicMock, Mock

from bot import Bot
from common import BotTestCase
from telegram_api import Telegram


class IntegrationTests(BotTestCase):
    def test_real_child_process_from_telegram_update_to_disk_and_status(self):
        tdl = self.base / "fake-tdl"
        tdl.write_text("#!/bin/sh\n"
                       'test "$1" = dl && test "$2" = -u && test "$4" = -d || exit 8\n'
                       'printf real-output > "$5/upstream.mp4"\n')
        tdl.chmod(0o700)
        api = Mock(spec=Telegram)
        bot = Bot(replace(self.config, tdl_bin=str(tdl)), self.db, api, self.storage, self.media)
        bot.process_update({"update_id": 1, "message": {
            "from": {"id": 42}, "chat": {"id": 42, "type": "private"},
            "text": "https://t.me/telegram/1\n实际进程",
        }})
        bot.downloader.execute_job(self.db.next_job())
        self.assertEqual((self.root / "实际进程.mp4").read_text(), "real-output")
        self.assertEqual(self.db.offset(), 2)
        self.assertEqual(self.db.summary()[0], {"done": 1})
        self.assertIn("实际进程.mp4", api.send_message.call_args.args[1])

    def test_telegram_encodes_inline_keyboard_and_updates_as_json(self):
        api = Telegram("dummy", "")
        api.opener = MagicMock()
        response = api.opener.open.return_value.__enter__.return_value
        response.read.return_value = '{"ok": true, "result": []}'
        api.send_message(42, "中文", [[("改名", "token")]])
        req = api.opener.open.call_args.args[0]
        params = parse_qs(req.data.decode())
        self.assertEqual(json.loads(params["reply_markup"][0])["inline_keyboard"][0][0]["text"], "改名")
        api.updates(5)
        req = api.opener.open.call_args.args[0]
        self.assertEqual(json.loads(parse_qs(req.data.decode())["allowed_updates"][0]), ["message", "callback_query"])
