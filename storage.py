"""Mount, access and download-space checks are deliberately separate."""
import os
import shutil


MIN_FREE_BYTES = 2 * 1024**3


class StorageError(Exception):
    pass


class Storage:
    def __init__(self, config):
        self.root = config.media_dir
        self.required_mount = config.required_mount

    def check_mount(self):
        if self.required_mount is not None:
            mount = self.required_mount
            if mount.is_symlink() or not mount.is_mount():
                raise StorageError(f"移动硬盘未挂载：{mount}")
            if not self.root.resolve().is_relative_to(mount.resolve()):
                raise StorageError("媒体目录不在指定挂载盘内")
        if self.root.is_symlink():
            raise StorageError("媒体根目录不能是符号链接")

    def check_media_access(self, *, write=False, create=False):
        self.check_mount()
        if create:
            self.root.mkdir(parents=True, exist_ok=True)
        if not self.root.is_dir():
            raise StorageError("媒体目录不存在或不可用")
        access = os.R_OK | os.X_OK | (os.W_OK if write else 0)
        if not os.access(self.root, access):
            raise StorageError("媒体目录权限不足")
        return self.root

    def check_download_space(self):
        self.check_media_access(write=True, create=True)
        if self.get_storage_info().free < MIN_FREE_BYTES:
            raise StorageError("可用磁盘空间不足 2 GiB")

    def get_storage_info(self):
        return shutil.disk_usage(self.check_media_access())
