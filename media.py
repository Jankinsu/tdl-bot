"""Files live on disk; SQLite records intent and download provenance, not a catalogue."""
import ctypes
import errno
import json
import os
import re
import stat
import threading
import unicodedata
from dataclasses import dataclass
from pathlib import Path

VIDEO_SUFFIXES = {".mp4", ".mkv", ".mov", ".avi", ".webm", ".m4v", ".mpg", ".mpeg", ".ts", ".wmv"}
WINDOWS_RESERVED = re.compile(r"^(?:CON|PRN|AUX|NUL|COM[0-9¹²³]|LPT[0-9¹²³])(?:\.|$)", re.I)


class MediaError(Exception):
    pass


class Conflict(MediaError):
    pass


def validate_name(text):
    name = unicodedata.normalize("NFC", text.strip())
    if (not name or name.startswith(".") or name.endswith(".")
            or WINDOWS_RESERVED.match(name)
            or any(c in '<>:"/\\|?*' or unicodedata.category(c) in {"Cc", "Cf", "Cs"} for c in name)):
        raise MediaError("文件名无效：请用普通名称，不带目录、隐藏前缀或保留字符。")
    if len(name.encode("utf-8")) > 220:
        raise MediaError("文件名太长，请缩短后再试。")
    return name


def named_file(name, suffix, number=None):
    name = validate_name(name)
    if suffix and name.casefold().endswith(suffix.casefold()):
        name = validate_name(name[:-len(suffix)])
    if number is not None:
        name += f"_{number:02d}"
    return name + suffix


def identity(st):
    # Moving the same file changes ctime, not mtime, size or inode.
    return json.dumps([st.st_ino, st.st_size, st.st_mtime_ns], separators=(",", ":"))


def stat_regular(path):
    try:
        st = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(st.st_mode):
        return None
    return st


def exists_nofollow(path):
    try:
        path.lstat()
        return True
    except FileNotFoundError:
        return False


@dataclass(frozen=True)
class MediaFile:
    relative_path: str
    name: str
    suffix: str
    size_bytes: int
    modified_at: float
    identity: str


def atomic_move(source, target):
    """Linux no-replace rename. Fail closed on unsupported filesystems."""
    fn = getattr(ctypes.CDLL(None, use_errno=True), "renameat2", None)
    if fn is None:
        raise MediaError("系统不支持无覆盖重命名，文件已保留。")
    fn.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    fn.restype = ctypes.c_int
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    src_fd = os.open(source.parent, flags)
    try:
        dst_fd = os.open(target.parent, flags)
        try:
            if fn(src_fd, os.fsencode(source.name), dst_fd, os.fsencode(target.name), 1):
                err = ctypes.get_errno()
                if err in (errno.EEXIST, errno.ENOTEMPTY):
                    raise Conflict(f"已有同名文件：{target.name}")
                if err in (errno.ENOSYS, errno.EINVAL, errno.EOPNOTSUPP, errno.EXDEV):
                    raise MediaError("磁盘不支持本次无覆盖移动，文件已保留。")
                raise OSError(err, os.strerror(err))
        finally:
            os.close(dst_fd)
    finally:
        os.close(src_fd)


def sync_directories(*paths):
    for path in dict.fromkeys(p.parent for p in paths):
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


class Media:
    def __init__(self, storage, db):
        self.storage = storage
        self.db = db
        self.lock = threading.RLock()

    def _path(self, relative, staging=False, write=False):
        root = self.storage.check_media_access(write=write)
        # Only one public subdirectory level; staging paths are internal.
        rel = Path(relative)
        parts = rel.parts
        ok = (not rel.is_absolute() and ".." not in parts and
              ((len(parts) >= 3 and parts[0] == ".staging") if staging
               else (len(parts) in (1, 2) and all(not p.startswith(".") for p in parts) and str(rel) == relative)))
        if not ok:
            raise MediaError("路径无效或超出媒体目录。")
        path = root / rel
        if not staging and len(parts) == 2:
            self.directory(parts[0])
        parent = path.parent
        while parent != root:
            if parent.is_symlink() or parent.is_mount():
                raise MediaError("不能操作符号链接目录。")
            parent = parent.parent
        if not path.resolve().is_relative_to(root.resolve()):
            raise MediaError("路径超出媒体目录。")
        return path

    def directory(self, name="", create=False):
        root = self.storage.check_media_access(write=create, create=create)
        if not name:
            return root
        if validate_name(name) != name:
            raise MediaError("目录名称无效。")
        path = root / name
        if path.is_symlink() or path.is_mount():
            raise MediaError("不支持符号链接或独立挂载目录。")
        if create:
            with self.lock:
                self.storage.check_mount()
                path.mkdir(mode=0o700, exist_ok=True)
                sync_directories(path)
        if path.is_symlink() or not path.is_dir() or path.is_mount():
            raise MediaError("目录不存在或不是普通媒体子目录。")
        if path.stat().st_dev != root.stat().st_dev:
            raise MediaError("不支持跨文件系统目录。")
        return path

    def directories(self):
        root = self.storage.check_media_access()
        result = []
        for path in root.iterdir():
            try:
                self.directory(path.name)
            except (OSError, MediaError):
                continue
            result.append(path.name)
        return sorted(result, key=lambda name: (name.casefold(), name))

    def list_media(self, query="", sort="time", directory=""):
        root = self.storage.check_media_access()
        found = []
        folders = ([self.directory(directory)] if directory is not None
                   else [root] + [self.directory(name) for name in self.directories()])
        for path in (item for folder in folders for item in folder.iterdir()):
            if path.name.startswith(".") or path.suffix.casefold() not in VIDEO_SUFFIXES:
                continue
            if query.casefold() not in str(path.relative_to(root)).casefold():
                continue
            st = stat_regular(path)
            if st is not None:
                found.append(MediaFile(str(path.relative_to(root)), path.name, path.suffix, st.st_size, st.st_mtime, identity(st)))
        if sort == "name":
            return sorted(found, key=lambda row: (row.name.casefold(), row.name))
        if sort == "size":
            return sorted(found, key=lambda row: (-row.size_bytes, row.name))
        return sorted(found, key=lambda row: (-row.modified_at, row.name))

    def search_media(self, query, sort="time"):
        return self.list_media(query, sort, None)

    def get_media_info(self, relative, expected=None):
        path = self._path(relative)
        st = stat_regular(path)
        if st is None or path.suffix.casefold() not in VIDEO_SUFFIXES or (expected and identity(st) != expected):
            raise MediaError("文件已移动或变更，请刷新列表。")
        return MediaFile(relative, path.name, path.suffix, st.st_size, st.st_mtime, identity(st))

    def matches(self, relative, expected):
        try:
            st = stat_regular(self._path(relative))
        except MediaError:
            return False
        return st is not None and identity(st) == expected

    def _apply_delete(self, op):
        # Confirmed intent only. Never follow symlinks or remove directories.
        source = self._path(op["source"], write=True)
        if source.suffix.casefold() not in VIDEO_SUFFIXES:
            raise MediaError("删除操作仅支持视频文件。")
        self.storage.check_mount()
        fd = os.open(source.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            try:
                st = os.stat(source.name, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                # A previous unlink may have succeeded before SQLite committed.
                st = None
            if st is not None:
                if not stat.S_ISREG(st.st_mode) or identity(st) != op["identity"]:
                    # Never retry a confirmed deletion against a replacement.
                    self.db.drop_media_op(op["id"])
                    raise MediaError("文件已变更，取消原删除操作；请刷新列表。")
                self.storage.check_mount()
                os.unlink(source.name, dir_fd=fd)
            os.fsync(fd)
            self.db.complete_op(op)
        finally:
            os.close(fd)

    def delete_media(self, relative, expected):
        with self.lock:
            if not expected:
                raise MediaError("删除必须验证文件身份。")
            info = self.get_media_info(relative, expected)
            self.storage.check_media_access(write=True)
            oid = self.db.plan_delete(relative, info.identity, info.size_bytes)
            if oid is None:
                raise MediaError("文件存在未完成操作或正在归档，请稍后再试。")
            op = next(o for o in self.db.ops() if o["id"] == oid)
            self._apply_delete(op)
            return info

    def _apply(self, op):
        if op["operation"] == "delete":
            self._apply_delete(op)
            return
        source = self._path(op["source"], staging=op["job_id"] is not None, write=True)
        target = self._path(op["target"], write=True)
        st = stat_regular(source)
        if st is None and not exists_nofollow(source) and self.matches(op["target"], op["identity"]):
            # Rename succeeded before SQLite committed.
            sync_directories(source, target)
        else:
            if st is None or identity(st) != op["identity"]:
                raise MediaError("源文件已变更或丢失，未覆盖目标，请检查原文件。")
            if exists_nofollow(target):
                raise Conflict(f"已有同名文件：{target.name}")
            self.storage.check_mount()
            atomic_move(source, target)
            sync_directories(source, target)
        self.db.complete_op(op)

    def rename_media(self, relative, new_name, expected):
        info = self.get_media_info(relative, expected)
        target = str(Path(relative).with_name(named_file(new_name, info.suffix)))
        return self._move_media(relative, target, expected)

    def move_media(self, relative, directory, expected):
        self.directory(directory)
        target = str(Path(directory) / Path(relative).name)
        return self._move_media(relative, target, expected)

    def _move_media(self, relative, target, expected):
        with self.lock:
            info = self.get_media_info(relative, expected)
            self._path(target, write=True)
            if target == relative:
                return info
            self.storage.check_media_access(write=True)
            if any(op["source"] in (relative, target) or op["target"] in (relative, target)
                   for op in self.db.ops()):
                raise MediaError("文件存在未完成删除操作，请稍后再试。")
            oid = self.db.plan_media_move(relative, target, info.identity, info.size_bytes)
            if oid is None:
                raise MediaError("文件存在未完成操作或正在归档，请稍后再试。")
            op = next(o for o in self.db.ops() if o["id"] == oid)
            try:
                self._apply(op)
            except Conflict:
                self.db.drop_media_op(oid)
                raise
            return self.get_media_info(target, info.identity)

    def recover_renames(self):
        # Retain the existing entry point; recover confirmed deletes as well.
        with self.lock:
            for op in self.db.ops():
                try:
                    self._apply(op)
                except (OSError, MediaError) as exc:
                    # A conflicting external change is not permission to move another file.
                    print(f"Pending media operation #{op['id']}: {type(exc).__name__}", flush=True)
