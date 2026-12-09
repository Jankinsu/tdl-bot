"""Single worker: download to a dedicated attempt directory and apply a durable archive plan."""
import os
import subprocess
import tempfile
from pathlib import Path

from media import (Conflict, MediaError, exists_nofollow, identity, named_file,
                   stat_regular, sync_directories, validate_name)
from storage import StorageError


class Downloader:
    def __init__(self, config, db, storage, media, notify):
        self.config, self.db, self.storage, self.media = config, db, storage, media
        self.notify = notify

    def _stage_dir(self, job_id):
        root = self.storage.check_media_access(write=True, create=True)
        stage = root / ".staging"
        if stage.is_symlink():
            raise MediaError("下载临时目录不能是符号链接。")
        stage.mkdir(mode=0o700, exist_ok=True)
        job = stage / str(job_id)
        if job.is_symlink():
            raise MediaError("任务临时目录不能是符号链接。")
        job.mkdir(mode=0o700, exist_ok=True)
        # Never mistake partial files from an interrupted attempt for fresh output.
        return Path(tempfile.mkdtemp(prefix="attempt-", dir=job))

    def _download(self, row):
        if row["target_dir"]:
            self.media.directory(row["target_dir"])
        path = self._stage_dir(row["id"])
        env = os.environ.copy()
        env["TDL_PROXY"] = self.config.tdl_proxy
        with (self.config.state_dir / "downloads.log").open("a", encoding="utf-8") as log:
            log.write(f"\n=== task #{row['id']} ===\n")
            log.flush()
            result = subprocess.run(
                [self.config.tdl_bin, "dl", "-u", row["url"], "-d", str(path),
                 "--skip-same", "--disable-progress-ps"],
                stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, env=env, check=False,
            )
        if result.returncode:
            raise MediaError(f"tdl 退出码 {result.returncode}")
        self.storage.check_media_access(write=True)
        results = []
        for file in sorted(path.iterdir(), key=lambda p: (p.name.casefold(), p.name)):
            if file.name.startswith("."):
                continue
            st = stat_regular(file)
            if st and st.st_size > 0 and file.suffix.casefold() not in {".part", ".tmp", ".download"}:
                fd = os.open(file, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                try:
                    if identity(os.fstat(fd)) != identity(st):
                        raise MediaError("归档前临时文件已发生变化。")
                    os.fsync(fd)
                finally:
                    os.close(fd)
                results.append((file, st))
        if not results:
            raise MediaError("tdl 已退出，但任务目录没有可归档的文件。")
        entries = []
        for index, (file, st) in enumerate(results, start=1):
            target = (named_file(row["requested_name"], file.suffix, index if len(results) > 1 else None)
                      if row["requested_name"] else file.name)
            target = str(Path(row["target_dir"]) / target)
            entries.append((str(file.relative_to(self.storage.root)), target, identity(st), st.st_size))
        # Persist directory entries before recording a plan that depends on them.
        sync_directories(results[0][0], path, path.parent, path.parent.parent)
        self.db.plan(entries, row["id"])

    def _finalize(self, row):
        job_id = row["id"]
        problem = None
        with self.media.lock:
            ops = self.db.ops(job_id)
            try:
                if len({op["target"].casefold() for op in ops}) != len(ops):
                    raise Conflict("同一个任务的多个文件目标名称冲突。")
                for op in ops:
                    source = self.media._path(op["source"], staging=True, write=True)
                    target = self.media._path(op["target"], write=True)
                    if exists_nofollow(source) and exists_nofollow(target):
                        raise Conflict(f"已有同名文件：{target.name}")
                for op in ops:
                    self.media._apply(op)
                done = self.db.ops(job_id, pending=False)
                if not done or not all(self.media.matches(op["target"], op["identity"]) for op in done):
                    raise MediaError("已归档文件发生变化，请核对正式目录。")
                self.db.finish(job_id, "done")
            except (MediaError, OSError) as exc:
                problem = str(exc) if isinstance(exc, MediaError) else f"磁盘操作失败：{type(exc).__name__}"
                self.db.block(job_id, problem)
        if problem is not None:
            self.notify("conflict", row, problem)
            return
        # rmdir only: never wipe files, including partial files from earlier attempts.
        for op in done:
            folder = (self.storage.root / op["source"]).parent
            try:
                self.storage.check_mount()
                folder.rmdir()
                folder.parent.rmdir()
            except (OSError, StorageError):
                pass
        self.notify("done", row, [(op["target"], op["size_bytes"], op["identity"]) for op in done])

    def retry_archive(self, job_id, new_name):
        new_name = validate_name(new_name)
        with self.media.lock:
            pending = self.db.ops(job_id)
            if not pending:
                raise MediaError("没有找到可继续归档的任务。")
            all_ops = self.db.ops(job_id, pending=False)
            targets = []
            for index, op in enumerate(all_ops, start=1):
                if op["applied"]:
                    continue
                source = self.media._path(op["source"], staging=True, write=True)
                st = stat_regular(source)
                if st is None:
                    if self.media.matches(op["target"], op["identity"]):
                        self.media._apply(op)
                        continue
                    raise MediaError("临时文件已丢失，请先核对磁盘。")
                if identity(st) != op["identity"]:
                    raise MediaError("临时文件已变更，请先核对磁盘。")
                target = named_file(new_name, source.suffix, index if len(all_ops) > 1 else None)
                target = str(Path(op["target"]).with_name(target))
                if exists_nofollow(self.media._path(target, write=True)):
                    raise Conflict(f"已有同名文件：{target}")
                targets.append((op["id"], target))
            if not self.db.retarget(job_id, new_name, targets):
                raise MediaError("该任务不在待归档状态。")

    def execute_job(self, row):
        if row["finalize_state"] == "ready":
            self._finalize(row)
            return
        if not self.db.claim(row["id"]):
            return
        self.notify("start", row, None)
        try:
            if not row["requested_name"]:
                with self.media.lock:
                    previous = self.db.history(row["url"], row["id"])
                    if previous and all(str(Path(r["relative_path"]).parent) == (row["target_dir"] or ".")
                                        and self.media.matches(r["relative_path"], r["identity"]) for r in previous):
                        self.db.record_reused(row["id"], previous)
                    else:
                        previous = []
                if previous:
                    self.notify("reused", row, [(r["relative_path"], r["size_bytes"], r["identity"]) for r in previous])
                    return
            self._download(row)
        except (OSError, StorageError, MediaError) as exc:
            detail = str(exc) if not isinstance(exc, OSError) else type(exc).__name__
            self.db.finish(row["id"], "failed", detail)
            self.notify("failed", row, detail)
            return
        self._finalize(row)

    def worker(self, stop):
        storage_notified = False
        while not stop.is_set():
            try:
                self.storage.check_media_access(write=True)
                self.media.recover_renames()
            except (OSError, StorageError):
                pass
            row = self.db.next_job()
            if not row:
                storage_notified = False
                stop.wait(2)
                continue
            try:
                if row["finalize_state"] == "ready":
                    self.storage.check_media_access(write=True)
                else:
                    self.storage.check_download_space()
            except (OSError, StorageError) as exc:
                if not storage_notified:
                    self.notify("paused", row, str(exc) if isinstance(exc, StorageError) else type(exc).__name__)
                    storage_notified = True
                stop.wait(15)
                continue
            storage_notified = False
            try:
                self.execute_job(row)
            except Exception as exc:
                # Persisted state is left intact for diagnosis/restart rather than guessing.
                print(f"Worker task #{row['id']}: {type(exc).__name__}", flush=True)
                stop.wait(5)
