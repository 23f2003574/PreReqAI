"""Directories that hold shared state (lock files, analysis slots, authentication counters, job records) must belong to this user and be closed to everyone else.

They live in the system temporary directory under a predictable per-user name, so another local user could pre-create one (world-writable, or a symlink into a place they control) and then
reset throttle counters, hold slots or replace lock files. `private_dir(path)` creates the directory with mode 0700 when it is missing and refuses it (UnsafeDirectory, an OSError) when it is a
symlink, is not a directory, belongs to another user, or is writable by group or others. Windows has no such owner and mode bits, so only the symlink and type checks apply there."""
import os
import stat
from pathlib import Path


class UnsafeDirectory(OSError):
    """A shared-state directory that this user does not exclusively control."""


def check(path):
    """Raises UnsafeDirectory unless `path` is a real directory owned by this user and not writable by group or others."""
    info = os.lstat(path)
    if stat.S_ISLNK(info.st_mode):
        raise UnsafeDirectory(f"{path} is a symbolic link, so it cannot hold shared state")
    if not stat.S_ISDIR(info.st_mode):
        raise UnsafeDirectory(f"{path} is not a directory")
    if hasattr(os, "getuid"):
        if info.st_uid != os.getuid():
            raise UnsafeDirectory(f"{path} belongs to another user")
        if info.st_mode & 0o022:
            raise UnsafeDirectory(f"{path} is writable by other users (mode {stat.S_IMODE(info.st_mode):o}); remove that or set another directory")


def private_dir(path):
    """`path` as a Path, created (0700, with its parents) when missing and verified; UnsafeDirectory when it is not private."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.mkdir(path, 0o700)
    except FileExistsError:
        pass
    check(path)
    return path


def open_private(path, flags=os.O_RDWR | os.O_CREAT, mode=0o600):
    """A file descriptor for `path` that refuses to follow a symbolic link where the system has O_NOFOLLOW."""
    return os.open(path, flags | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0), mode)
