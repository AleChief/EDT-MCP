"""What the scan makes on disk it makes in the place it names. A link that stands there is never followed: no folder
is made, emptied or filled behind one, and no file is written behind one.
"""

from __future__ import annotations

import contextlib
import os
import stat
from pathlib import Path

JUNCTION = getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", None)  # Windows: a link to a folder that reads as a folder


def folder(path: Path) -> tuple | None:
    """What tells the folder that stands here from another one that may come to stand in its place. None when no
    folder stands here: nothing, a file, or a link to a folder, since it is the link that is looked at."""
    try:
        found = os.lstat(path)
    except OSError:
        return None
    if not stat.S_ISDIR(found.st_mode) or getattr(found, "st_reparse_tag", 0) == JUNCTION:
        return None
    return found.st_dev, found.st_ino


def link(path: Path) -> bool:
    """Whether a link stands here, whatever it leads to: a symbolic link or a junction."""
    try:
        found = os.lstat(path)
    except OSError:
        return False
    return stat.S_ISLNK(found.st_mode) or getattr(found, "st_reparse_tag", 0) == JUNCTION


def put(path: Path, data: bytes) -> None:
    """Writes a file anew. What stood in its place is removed first, and a link as the link it is: what it leads to
    is neither written nor removed."""
    with contextlib.suppress(FileNotFoundError):
        os.unlink(path)
    with open(path, "xb") as out:  # not through a link either: this fails on whatever came to stand there since
        out.write(data)


def replace(path: Path, data: bytes) -> None:
    """Puts a file in the place of the one before it at once: a reader never finds a part of it. The file is written
    beside its place, as put() writes, and then takes it. A link that stands in the place is removed first, as the
    link it is: a file does not take the place of a link to a folder on every system."""
    draft = path.with_name(path.name + ".part")
    put(draft, data)
    if link(path):
        os.unlink(path)
    os.replace(draft, path)
