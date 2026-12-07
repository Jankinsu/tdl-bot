#!/usr/bin/env python3
"""Telegram entry point and interaction routing; no services are started on import."""
import os
import re
import secrets
import signal
import threading
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from config import load_config
from database import Database
from downloader import Downloader
from media import Media, MediaError, VIDEO_SUFFIXES, named_file, validate_name
from storage import MIN_FREE_BYTES, Storage, StorageError
from telegram_api import Telegram

LINK_RE = re.compile(r"https://(?:www\.)?t\.me/[^\s<>\"']+", re.IGNORECASE)
PAGE_SIZE = 8
TTL = 300
MAX_TOKENS = 512


def extract_link(text):
    match = LINK_RE.search(text)
    if not match:
        return None
    candidate = match.group().rstrip(".,;)]}，。；）")
    if len(candidate) > 500:
        return None
    try:
        parsed = urlsplit(candidate)
        if (parsed.scheme != "https" or parsed.hostname not in ("t.me", "www.t.me")
                or parsed.username is not None or parsed.password is not None or parsed.port is not None):
            return None
    except ValueError:
        return None
    if not re.fullmatch(r"/(?:c/\d+|[A-Za-z0-9_]{5,32})/\d+(?:/\d+){0,2}/?", parsed.path):
        return None
    return candidate


def parse_download(text):
    lines = text.splitlines()
    if len(lines) == 2:
        first, name = map(str.strip, lines)
        url = extract_link(first)
        if url == first and not extract_link(name):
            return url, validate_name(name)
    return extract_link(text), None


def compact(text, limit):
    clean = "".join(c if c.isprintable() else "�" for c in text)
    return clean if len(clean) <= limit else clean[:limit - 1] + "…"


def format_size(total):
    size = float(total)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if size < 1024 or unit == "TiB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024


class Tokens:
    def __init__(self):
        self.entries = {}
        self.lock = threading.Lock()

    def make(self, action, *args):
        with self.lock:
            now = time.monotonic()
            self.entries = {k: v for k, v in self.entries.items() if v[0] > now}
            if len(self.entries) >= MAX_TOKENS:
                self.entries.pop(next(iter(self.entries)))
            token = secrets.token_urlsafe(9)
            self.entries[token] = now + TTL, action, args
            return token

    def take(self, token):
        with self.lock:
            val = self.entries.get(token)
            if val is None or val[0] <= time.monotonic():
                return None
            if val[1] in {"apply", "cancel"}:
                del self.entries[token]
            return val[1:]


HELP = """发送 Telegram 消息链接下载。若要命名，第一行只放链接、第二行放名称。
/files 浏览视频 · /search 关键词 搜索 · /rename 选择要改名的视频
/status 下载状态 · /storage 磁盘与媒体统计 · /delete 选择视频永久删除
/archive 任务编号 新名称 继续归档冲突任务（不重下）
/cancel 取消当前交互 · /start 主菜单 · /help 帮助
当前只浏览媒体目录第一层；不会覆盖已有文件；永久删除必须二次确认。"""


class Bot:
    def __init__(self, config, db, telegram, storage, media, clock=time.monotonic):
        self.config, self.db, self.telegram = config, db, telegram
        self.storage, self.media = storage, media
        self.tokens, self.clock = Tokens(), clock
        self.session = None
        self.downloader = Downloader(config, db, storage, media, self.download_event)

    def button(self, label, action, *args):
        return label, self.tokens.make(action, *args)

    def send(self, text, rows=None):
        return self.telegram.send_message(self.config.owner_id, text, rows)

    def show(self, text, rows=None, message_id=None):
        if message_id is not None:
            return self.telegram.edit_message(self.config.owner_id, message_id, text, rows)
        return self.send(text, rows)

    def menu(self, mid=None):
        self.session = None
        self.show("👋 下载助手在线。发送 Telegram 消息链接即可排队。", [
            [self.button("📂 我的视频", "files", "", "time", 0), self.button("🔍 搜索视频", "search")],
            [self.button("📋 下载状态", "status"), self.button("💾 存储状态", "storage")],
            [self.button("📖 使用帮助", "help")],
        ], mid)

    def set_session(self, action, *args):
        self.session = self.clock() + TTL, action, args

    def get_session(self):
        if self.session is not None and self.session[0] <= self.clock():
            self.session = None
        return self.session

    def files(self, query="", sort="time", page=0, mid=None):
        self.session = None
        all_rows = self.media.search_media(query, sort)
        last = max(0, (len(all_rows) - 1) // PAGE_SIZE)
        page = min(max(page, 0), last)
        rows = [[self.button(compact(info.name, 42), "detail", info.relative_path, info.identity, query, sort, page)]
                for info in all_rows[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]]
        nav = []
        if page:
            nav.append(self.button("⬅️ 上一页", "files", query, sort, page - 1))
        if page < last:
            nav.append(self.button("下一页 ➡️", "files", query, sort, page + 1))
        if nav:
            rows.append(nav)
        rows.append([self.button(label, "files", query, key, 0)
                     for key, label in (("time", "时间"), ("name", "名称"), ("size", "大小"))])
        rows.append([self.button("主菜单", "menu")])
        desc = f"🔍 搜索：{compact(query, 120)}" if query else "📂 我的视频"
        self.show(f"{desc}\n{len(all_rows)} 个视频 · 第 {page + 1}/{last + 1} 页", rows, mid)

    def detail(self, path, expected, query="", sort="time", page=0, mid=None):
        info = self.media.get_media_info(path, expected)
        when = datetime.fromtimestamp(info.modified_at).strftime("%Y-%m-%d %H:%M")
        self.show(f"📄 {compact(info.name, 240)}\n大小：{format_size(info.size_bytes)}\n"
                  f"修改时间：{when}\n路径：{compact(info.relative_path, 240)}",
                  [[self.button("重命名", "rename", path, expected),
                    self.button("🗑️ 删除", "delete", path, expected, query, sort, page)], [
                      self.button("返回列表", "files", query, sort, page)]], mid)

    def status(self, mid=None):
        counts, running, blocked = self.db.summary()
        try:
            self.storage.check_media_access()
            free = self.storage.get_storage_info().free
            storage = "正常" if free >= MIN_FREE_BYTES else "可用磁盘空间不足 2 GiB"
        except (OSError, StorageError) as exc:
            storage = str(exc) if isinstance(exc, StorageError) else "存储不可用"
        text = (f"📋 正在下载/归档：{('#' + str(running)) if running else '无'}\n"
                f"等待：{counts.get('queued', 0)}，完成：{counts.get('done', 0)}，失败：{counts.get('failed', 0)}\n"
                f"待处理归档：{', '.join('#' + str(n) for n in blocked) if blocked else '无'}\n"
                f"💾 存储：{storage}\n目录：{self.storage.root}")
        rows = [[self.button(f"继续归档 #{job_id}", "archive", job_id)] for job_id in blocked[:10]]
        rows.append([self.button("主菜单", "menu")])
        self.show(text, rows, mid)

    def storage_info(self, mid=None):
        usage = self.storage.get_storage_info()
        items = self.media.list_media()
        self.show(f"💾 磁盘总容量：{format_size(usage.total)}\n已用：{format_size(usage.used)}\n"
                  f"可用：{format_size(usage.free)}\n"
                  f"第一层视频：{len(items)} 个 · {format_size(sum(x.size_bytes for x in items))}",
                  [[self.button("主菜单", "menu")]], mid)

    def download_event(self, event, row, data):
        job_id = row["id"]
        if event in {"done", "reused"}:
            headline = "✅ 下载完成" if event == "done" else "✅ 已有相同任务的文件，未重复下载"
            lines = [f"• {compact(path, 160)} · {format_size(size)}" for path, size, _ in data[:8]]
            if len(data) > 8:
                lines.append(f"另有 {len(data) - 8} 个文件")
            buttons = [[self.button("文件详情：" + compact(path, 36), "detail", path, fp)]
                       for path, _, fp in data[:8]
                       if Path(path).suffix.casefold() in VIDEO_SUFFIXES]
            buttons.append([self.button("我的视频", "files", "", "time", 0)])
            self.send(f"{headline}：任务 #{job_id}\n" + "\n".join(lines), buttons)
        elif event == "start":
            self.send(f"⬇️ 开始下载任务 #{job_id}")
        elif event == "failed":
            self.send(f"❌ 下载失败：任务 #{job_id}（{compact(data, 400)}）。请检查下载日志。")
        elif event == "paused":
            self.send(f"⏸ 下载暂停，队列已保存。{compact(data, 400)}\n存储恢复后自动继续。")
        elif event == "conflict":
            self.send(f"⏸ 任务 #{job_id} 待处理，原文件未覆盖：{compact(data, 400)}\n"
                      f"重命名后继续归档，不会重新下载。也可用 /archive {job_id} 新名称。",
                      [[self.button("继续归档", "archive", job_id)]])

    def begin_rename(self, path, expected, mid=None):
        info = self.media.get_media_info(path, expected)
        self.set_session("rename", path, expected)
        self.show(f"请输入「{compact(info.name, 160)}」的新名称，扩展名会保留。", [
            [self.button("取消", "cancel", self.session[0])]], mid)

    def begin_delete(self, path, expected, query="", sort="time", page=0, mid=None):
        info = self.media.get_media_info(path, expected)
        self.set_session("confirm_delete", path, expected, query, sort, page)
        self.show(f"⚠️ 确认永久删除？\n文件：{compact(info.name, 240)}\n"
                  f"大小：{format_size(info.size_bytes)}\n删除后无法通过 Bot 恢复。", [[
            self.button("确认删除", "apply", self.session[0]),
            self.button("取消", "cancel", self.session[0]),
        ]], mid)

    def begin_archive(self, job_id, mid=None):
        self.set_session("archive", job_id)
        self.show(f"请输入任务 #{job_id} 尚未归档文件的新名称。", [
            [self.button("取消", "cancel", self.session[0])]], mid)

    def apply_archive(self, job_id, name):
        self.downloader.retry_archive(job_id, name)
        self.session = None
        self.send(f"📥 任务 #{job_id} 已加入归档队列，不会重新下载。")

    def session_input(self, text, session):
        _, action, params = session
        if action == "search":
            self.files(text)
        elif action == "archive":
            self.apply_archive(params[0], text)
        elif action == "rename":
            name = validate_name(text)
            path, expected = params
            info = self.media.get_media_info(path, expected)
            target = named_file(name, info.suffix)
            self.set_session("confirm", path, expected, name)
            self.send(f"确认改名？\n{compact(info.name, 240)} → {compact(target, 240)}", [[
                self.button("确认", "apply", self.session[0]),
                self.button("取消", "cancel", self.session[0]),
            ]])
        else:
            self.send("请点确认或取消，也可以发送 /cancel。")

    def callback(self, token, mid):
        button = self.tokens.take(token)
        if button is None:
            self.send("按钮已过期，请发送 /start 或 /files 刷新。")
            return
        action, args = button
        if action == "files":
            self.files(*args, mid=mid)
        elif action == "detail":
            self.detail(*args, mid=mid)
        elif action == "rename":
            self.begin_rename(*args, mid=mid)
        elif action == "delete":
            self.begin_delete(*args, mid=mid)
        elif action == "archive":
            self.begin_archive(*args, mid=mid)
        elif action == "search":
            self.set_session("search")
            self.show("请输入关键词。", [[self.button("取消", "cancel", self.session[0])]], mid)
        elif action == "menu":
            self.menu(mid)
        elif action == "help":
            self.show(HELP, [[self.button("主菜单", "menu")]], mid)
        elif action == "status":
            self.status(mid)
        elif action == "storage":
            self.storage_info(mid)
        elif action in {"cancel", "apply"}:
            session = self.get_session()
            if session is None or args[0] != session[0]:
                self.send("此操作已过期，未修改文件。")
                return
            if action == "cancel":
                self.session = None
                self.show("已取消。", [[self.button("主菜单", "menu")]], mid)
            elif session[1] == "confirm_delete":
                path, expected, query, sort, page = session[2]
                self.session = None
                result = self.media.delete_media(path, expected)
                self.show(f"✅ 视频已删除：{compact(result.name, 240)}",
                          [[self.button("返回视频列表", "files", query, sort, page)]], mid)
            elif session[1] == "confirm":
                path, expected, name = session[2]
                self.session = None
                result = self.media.rename_media(path, name, expected)
                self.show(f"✅ 当前文件名：{compact(result.name, 240)}",
                          [[self.button("我的视频", "files", "", "time", 0)]], mid)

    def process_update(self, update):
        update_id = int(update["update_id"])
        if update_id < self.db.offset():
            return
        cb = update.get("callback_query")
        msg = (cb.get("message") if cb else update.get("message")) or {}
        sender = (cb if cb else msg).get("from") or {}
        chat = msg.get("chat") or {}
        owner = self.config.owner_id
        if not (sender.get("id") == owner and chat.get("id") == owner and chat.get("type") == "private"):
            self.db.consume(update_id)
            return
        try:
            if cb:
                self.db.consume(update_id)
                self.telegram.answer_callback(cb["id"])
                self.callback(cb.get("data", ""), msg.get("message_id"))
                return
            text = (msg.get("text") or "").strip()
            if not text:
                self.db.consume(update_id)
                return
            if not text.startswith("/"):
                url, name = parse_download(text)
                if url:
                    ok, reply = self.db.consume(update_id, url=url, requested_name=name, chat_id=owner)
                    if ok and reply:
                        self.send(reply)
                    return
            self.db.consume(update_id)
            if text.startswith("/"):
                command, *rest = text.split(maxsplit=1)
                self.command(command, rest[0] if rest else "")
            elif (session := self.get_session()) is not None:
                self.session_input(text, session)
            else:
                self.send("请发送 Telegram 消息链接，例如 https://t.me/telegram/193，或发送 /start。")
        except (MediaError, StorageError, OSError) as exc:
            self.db.consume(update_id)
            detail = str(exc) if not isinstance(exc, OSError) else "磁盘操作未完成，请检查磁盘及 /files。"
            self.send(f"⚠️ {compact(detail, 600)}")

    def command(self, command, arg):
        if command in {"/files", "/rename", "/delete"}:
            self.files()
        elif command == "/search":
            if arg:
                self.files(arg)
            else:
                self.set_session("search")
                self.send("请输入关键词，或用 /cancel 取消。")
        elif command == "/archive":
            job, *name = arg.split(maxsplit=1) or [""]
            if not job.isascii() or not job.isdigit() or len(job) > 18:
                raise MediaError("用法：/archive 任务编号 新名称")
            if name:
                self.apply_archive(int(job), name[0])
            else:
                self.begin_archive(int(job))
        elif command == "/start":
            self.menu()
        elif command == "/status":
            self.status()
        elif command == "/storage":
            self.storage_info()
        elif command == "/cancel":
            self.session = None
            self.send("已取消当前交互；不会取消正在下载的任务。")
        elif command == "/help":
            self.send(HELP)
        else:
            self.send("未知命令，发送 /help 查看用法。")


def main():
    os.umask(0o077)
    config = load_config()
    if not os.access(config.tdl_bin, os.X_OK) or not Path(config.tdl_bin).is_file():
        raise SystemExit(f"tdl executable not found: {config.tdl_bin}")
    config.state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    db = Database(config.db_path)
    db.init_db(config.state_dir / "offset")
    storage = Storage(config)
    bot = Bot(config, db, Telegram(config.token, config.api_proxy), storage, Media(storage, db))
    stop = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    threading.Thread(target=bot.downloader.worker, args=(stop,), name="download-worker", daemon=True).start()
    print(f"tdl-bot started; media={storage.root}; required_mount={storage.required_mount}", flush=True)
    while not stop.is_set():
        try:
            for update in bot.telegram.updates(db.offset()):
                if stop.is_set():
                    break
                bot.process_update(update)
        except Exception as exc:
            print(f"Polling error: {type(exc).__name__}; retry in 5s", flush=True)
            stop.wait(5)
    print("tdl-bot stopped", flush=True)


if __name__ == "__main__":
    main()
