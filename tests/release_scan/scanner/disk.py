"""What the scan makes on disk it makes in the place it names. A link that stands there is never followed: no folder
is made, emptied or filled behind one.
"""

from __future__ import annotations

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
