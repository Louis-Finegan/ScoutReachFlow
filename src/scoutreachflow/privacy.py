"""Owner-only access to locally generated campaign artifacts on POSIX."""
import os
import stat
from pathlib import Path

from .core import WorkflowError


def private_directory(path):
    path = Path(path)
    if not path.exists():
        private_directory(path.parent)
        path.mkdir(mode=0o700, exist_ok=True)
    if path.is_symlink() or not path.is_dir():
        raise WorkflowError("Choose a real directory, not a symlink.")
    return path


def private_open(path, mode="wb", **kwargs):
    path = Path(path)
    private_directory(path.parent)
    if path.is_symlink():
        raise WorkflowError("Refusing to write a symlink.")
    if path.exists() and not path.is_file():
        raise WorkflowError("Choose a regular file.")
    def opener(name, flags):
        # Open without truncation until permissions have been restricted.
        fd = os.open(name, flags & ~os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0), 0o600)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode) or os.fstat(fd).st_nlink != 1:
                raise WorkflowError("Choose a regular file without hard links.")
            if os.name == "posix":
                os.fchmod(fd, 0o600)
            if flags & os.O_TRUNC:
                os.ftruncate(fd, 0)
            return fd
        except BaseException:
            os.close(fd)
            raise
    return open(path, mode, opener=opener, **kwargs)


def private_text(path, text):
    with private_open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def private_bytes(path, data):
    with private_open(path, "wb") as handle:
        handle.write(data)


def private_state(path):
    path = Path(path)
    with private_open(path, "ab"):
        pass
    for suffix in ("-wal", "-shm", "-journal"):
        sidecar = Path(str(path)+suffix)
        if sidecar.exists() or sidecar.is_symlink():
            with private_open(sidecar, "ab"):
                pass
