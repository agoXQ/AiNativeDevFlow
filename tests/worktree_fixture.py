"""Private, disposable Git fixtures outside OS temp and managed worktree roots."""
import os
from pathlib import Path
import tempfile


def persistent_directory():
    parent = Path(os.environ.get("DEVFLOW_TEST_ROOT", Path.home()/".devflow"/"test-runs"))
    parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if (parent.resolve() != parent or parent.stat().st_uid != os.getuid()
            or parent.stat().st_mode & 0o077):
        raise ValueError("Use a private, absolute DEVFLOW_TEST_ROOT without links")
    return tempfile.TemporaryDirectory(dir=parent, prefix="flow-")
