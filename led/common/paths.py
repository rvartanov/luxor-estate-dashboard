"""Private directories and files with strict modes.

Directories that hold a store or a socket are 0700 and owned by the current
user; database files are 0600. An existing directory or file that is looser,
owned by someone else, or a symbolic link is refused, never silently fixed:
it may belong to someone else, and changing it could hide a mistake.
"""

from __future__ import annotations

import contextlib
import os
import stat
from pathlib import Path

DIR_MODE = 0o700
FILE_MODE = 0o600


class InsecurePathError(Exception):
    """A path exists with a mode or owner that LED does not accept."""


def _check(path: Path, st: os.stat_result, want_mode: int, kind: str) -> None:
    if st.st_uid != os.geteuid():
        raise InsecurePathError(f"{kind} {path} is not owned by the current user")
    if stat.S_IMODE(st.st_mode) & ~want_mode:
        raise InsecurePathError(
            f"{kind} {path} has mode {stat.S_IMODE(st.st_mode):o}, expected {want_mode:o}"
        )


def ensure_private_dir(path: Path) -> Path:
    """Create ``path`` (and missing parents of it) with mode 0700, or check it.

    Only the last component must be private; parents that are created get
    0700 as well, existing parents are left alone.
    """
    path = Path(path)
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        path.parent.mkdir(mode=DIR_MODE, parents=True, exist_ok=True)
        with contextlib.suppress(FileExistsError):
            os.mkdir(path, DIR_MODE)
        os.chmod(path, DIR_MODE)  # mkdir is subject to the umask
        st = os.lstat(path)
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
        raise InsecurePathError(f"{path} is not a plain directory")
    _check(path, st, DIR_MODE, "directory")
    return path


def ensure_private_file(path: Path) -> Path:
    """Create an empty file with mode 0600 if absent, or check the existing one."""
    path = Path(path)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags, FILE_MODE)
    except FileExistsError:
        pass
    else:
        try:
            os.fchmod(fd, FILE_MODE)  # os.open is subject to the umask
        finally:
            os.close(fd)
    st = os.lstat(path)
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        raise InsecurePathError(f"{path} is not a regular file")
    _check(path, st, FILE_MODE, "file")
    return path
