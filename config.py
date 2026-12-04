"""Settings and on-disk paths; importing this module has no side effects."""
from __future__ import annotations
import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Config:
    token: str
    owner_id: int
    state_dir: Path
    media_dir: Path
    required_mount: Path | None
    api_proxy: str
    tdl_proxy: str
    tdl_bin: str

    @property
    def db_path(self):
        return self.state_dir / "jobs.sqlite3"


def load_config():
    home = Path.home()
    config_dir = home / ".config/tdl-bot"
    state_dir = home / ".local/state/tdl-bot"
    media_dir = Path(os.environ.get("TDL_BOT_MEDIA_DIR", str(home / "Downloads/telegram"))).expanduser()
    mount = os.environ.get("TDL_BOT_REQUIRED_MOUNT", "").strip()
    required_mount = Path(mount).expanduser() if mount else None
    if not media_dir.is_absolute():
        raise ValueError("TDL_BOT_MEDIA_DIR must be an absolute path")
    if required_mount is not None:
        if not required_mount.is_absolute() or required_mount == Path("/"):
            raise ValueError("TDL_BOT_REQUIRED_MOUNT must be an absolute non-root directory")
        if not media_dir.resolve().is_relative_to(required_mount.resolve()):
            raise ValueError("Download directory must be inside TDL_BOT_REQUIRED_MOUNT")
    return Config(
        (config_dir / "token").read_text(encoding="utf-8").strip(),
        int((config_dir / "allowed_user_id").read_text(encoding="utf-8").strip()),
        state_dir, media_dir, required_mount,
        os.environ.get("TDL_BOT_API_PROXY", "http://127.0.0.1:2080"),
        os.environ.get("TDL_PROXY", "socks5://127.0.0.1:2080"),
        os.environ.get("TDL_BOT_TDL_BIN", "/usr/local/bin/tdl"),
    )
