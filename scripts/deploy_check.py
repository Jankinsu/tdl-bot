#!/usr/bin/env python3
"""Read-only deployment checks. Never source settings.env as shell code."""
import os
import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
KEYS = {"TDL_BOT_MEDIA_DIR", "TDL_BOT_REQUIRED_MOUNT", "TDL_BOT_TDL_BIN",
        "TDL_BOT_API_PROXY", "TDL_PROXY"}


def settings(path):
    # Accept the project's documented simple EnvironmentFile syntax.
    # Fail closed on ambiguous syntax instead of guessing the media path.
    values = {}
    if not path.exists():
        return values
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith(("#", ";")):
            continue
        key, sep, value = line.partition("=")
        if not sep or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            raise ValueError(f"Unsupported settings.env syntax at line {number}")
        value = value.strip()
        if value.startswith(("'", '"')):
            quote = value[0]
            if len(value) < 2 or value[-1] != quote or quote in value[1:-1]:
                raise ValueError(f"Unsupported quoting at line {number}")
            value = value[1:-1]
        elif "'" in value or '"' in value:
            raise ValueError(f"Unsupported quoting at line {number}")
        if "\\" in value or any(ord(c) < 32 for c in value):
            raise ValueError(f"Unsupported escape/control character at line {number}")
        if key not in KEYS:
            raise ValueError(f"Unsupported setting at line {number}; use documented configuration keys")
        values[key] = value
    return values


def path_guard(path):
    for component in (path, *path.parents):
        if component.is_symlink():
            raise ValueError(f"Refusing symlinked path component: {component}")


def related(a, b):
    return a == b or a.is_relative_to(b) or b.is_relative_to(a)


def mountpoints():
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        yield Path(re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)),
                          line.split()[4]))


def pending(db):
    if not db.exists():
        return 0, 0, 0, 0
    with sqlite3.connect(db.as_uri() + "?mode=ro", uri=True) as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "jobs" not in tables:
            raise ValueError("Unrecognized queue database; preserve it.")
        cols = {r[1] for r in conn.execute("PRAGMA table_info(jobs)")}
        queued = conn.execute("SELECT count(*) FROM jobs WHERE status='queued'").fetchone()[0]
        running = conn.execute("SELECT count(*) FROM jobs WHERE status='running'").fetchone()[0]
        blocked = (conn.execute("SELECT count(*) FROM jobs WHERE finalize_state='blocked'").fetchone()[0]
                   if "finalize_state" in cols else 0)
        ops = (conn.execute("SELECT count(*) FROM file_ops WHERE applied=0").fetchone()[0]
               if "file_ops" in tables else 0)
        return queued, running - blocked, blocked, ops


def preflight():
    from config import load_config
    home = Path.home()
    directory = home / ".config/tdl-bot"
    for key in KEYS:
        os.environ.pop(key, None)
    os.environ.update(settings(directory / "settings.env"))
    cfg = load_config()
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", cfg.token):
        raise ValueError("Invalid BotFather token format")
    if cfg.owner_id <= 0:
        raise ValueError("User ID must be positive")
    if not Path(cfg.tdl_bin).is_absolute() or not Path(cfg.tdl_bin).is_file() or not os.access(cfg.tdl_bin, os.X_OK):
        raise ValueError("Configured tdl must be an absolute executable file")
    if cfg.required_mount and not cfg.required_mount.is_mount():
        print("Notice: media disk is not mounted; downloads will wait.")
    print("Configuration preflight passed.")


def purge_check(discard=False):
    home = Path.home()
    config = home / ".config/tdl-bot"
    state = home / ".local/state/tdl-bot"
    roots = [home / "apps/tdl-bot", config, state]
    envfile = config / "settings.env"
    db = state / "jobs.sqlite3"
    for path in [*roots, envfile, db, Path(str(db)+"-wal"), Path(str(db)+"-shm")]:
        path_guard(path)
    if not envfile.exists() and any(p.exists() for p in roots):
        # Cannot prove where the media were configured to live.
        raise ValueError("Missing settings.env; cannot verify media path for purge. Restore configuration first.")
    values = settings(envfile)
    media = Path(values.get("TDL_BOT_MEDIA_DIR", str(home / "Downloads/telegram"))).expanduser()
    if not media.is_absolute():
        raise ValueError("Media path is not absolute")
    mount = values.get("TDL_BOT_REQUIRED_MOUNT", "")
    protected = [media.resolve()]
    if mount:
        mount = Path(mount).expanduser()
        if not mount.is_absolute() or mount == Path("/"):
            raise ValueError("Invalid configured mount")
        protected.append(mount.resolve())
    for root in roots:
        resolved = root.resolve()
        if any(related(resolved, path) for path in protected):
            raise ValueError(f"Deletion overlaps protected media/mount: {root}")
        if any(p == resolved or p.is_relative_to(resolved) for p in mountpoints()):
            raise ValueError(f"Deletion contains a mounted filesystem: {root}")
    counts = pending(db)
    print("Pending: queued=%d running/ready=%d blocked=%d file_ops=%d" % counts)
    if any(counts) and not discard:
        raise ValueError("Unfinished work: finish it or back up the database and explicitly use --discard-pending.")
    if any(counts):
        print("WARNING: pending records will be lost; staging files outside deletion roots remain.")


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["install"]:
            preflight()
        elif sys.argv[1:] in (["purge"], ["purge", "--discard-pending"]):
            purge_check("--discard-pending" in sys.argv)
        else:
            raise ValueError("Unknown deployment check")
    except (OSError, ValueError, sqlite3.Error) as exc:
        print(f"Deployment check failed: {exc}", file=sys.stderr)
        sys.exit(1)
