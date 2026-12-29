"""Files that are complete and safe on the disk as soon as the call returns, even if the power fails right after it."""

import os
import tempfile
from pathlib import Path


def settle(path):
    """Force to the disk what has been written to a file or folder."""
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass  # some file systems cannot do it for folders
    finally:
        os.close(fd)


def write(path, data, mode=0o600):
    """The old file stays until the new one is complete."""
    path = Path(path)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".new-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data.encode("utf-8") if isinstance(data, str) else data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    settle(path.parent)


def move(old, new):
    os.replace(old, new)
    settle(Path(new).parent)
    if Path(old).parent != Path(new).parent:
        settle(Path(old).parent)
