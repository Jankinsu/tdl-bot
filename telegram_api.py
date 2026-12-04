"""Telegram Bot API adapter. Never log full HTTP exceptions (token in URL)."""
import json
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener


class Telegram:
    def __init__(self, token, proxy):
        self.url = f"https://api.telegram.org/bot{token}/"
        self.opener = build_opener(ProxyHandler({"https": proxy}))

    def call(self, method, **params):
        encoded = {k: json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v
                   for k, v in params.items()}
        req = Request(self.url + method, data=urlencode(encoded).encode("utf-8"))
        with self.opener.open(req, timeout=40) as response:
            payload = json.load(response)
        if not payload.get("ok"):
            raise RuntimeError(f"Bot API {method} returned ok=false")
        return payload["result"]

    def _safe(self, method, **params):
        try:
            self.call(method, **params)
            return True
        except Exception as exc:
            print(f"Telegram {method}: {type(exc).__name__}", flush=True)
            return False

    def updates(self, offset):
        return self.call("getUpdates", offset=offset, timeout=25,
                         allowed_updates=["message", "callback_query"])

    def send_message(self, chat_id, text, rows=None):
        return self._safe("sendMessage", chat_id=chat_id, text=text, **keyboard(rows))

    def edit_message(self, chat_id, message_id, text, rows=None):
        return self._safe("editMessageText", chat_id=chat_id, message_id=message_id,
                          text=text, **keyboard(rows if rows is not None else []))

    def answer_callback(self, callback_id):
        return self._safe("answerCallbackQuery", callback_query_id=callback_id)


def keyboard(rows):
    if rows is None:
        return {}
    return {"reply_markup": {"inline_keyboard": [
        [{"text": label, "callback_data": token} for label, token in row] for row in rows
    ]}}
