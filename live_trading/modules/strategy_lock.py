"""Process lock shared by every configuration writing the same live strategy."""

from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import re
import stat


LOCK_FD_ENV = "QLIB_STRATEGY_LOCK_FD"


class StrategyLockError(RuntimeError):
    """Another process owns the strategy, or inherited ownership is invalid."""


@contextmanager
def strategy_lock(strategy_id, lock_root, *, inherited_fd=None):
    """Hold an exclusive lock; nested children may borrow the inherited descriptor.

    The descriptor must point to this strategy's regular lock file and must pass
    a real nonblocking flock. An environment marker alone never grants ownership.
    Closing a borrowed duplicate does not unlock the outer pipeline's descriptor.
    Lock files remain on disk to preserve their inode across waiting processes.
    """
    if not isinstance(strategy_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", strategy_id):
        raise StrategyLockError("invalid strategy identifier")
    root = Path(lock_root)
    root.mkdir(parents=True, exist_ok=True)
    path = root / f"strategy_{strategy_id}.lock"
    previous = os.environ.get(LOCK_FD_ENV)
    inherited = inherited_fd if inherited_fd is not None else previous
    descriptor = None
    try:
        if inherited is not None:
            try:
                candidate = int(inherited)
                actual, expected = os.fstat(candidate), path.stat(follow_symlinks=False)
                if (not stat.S_ISREG(actual.st_mode) or not stat.S_ISREG(expected.st_mode)
                        or (actual.st_dev, actual.st_ino) != (expected.st_dev, expected.st_ino)):
                    raise ValueError("wrong lock file")
                descriptor = os.dup(candidate)
            except (OSError, TypeError, ValueError) as exc:
                raise StrategyLockError(f"invalid inherited strategy lock: {path}") from exc
        else:
            descriptor = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise StrategyLockError(f"another pipeline holds {path}") from exc
        os.set_inheritable(descriptor, True)
        os.environ[LOCK_FD_ENV] = str(descriptor)
        yield descriptor
    finally:
        if descriptor is not None:
            os.close(descriptor)
        if previous is None:
            os.environ.pop(LOCK_FD_ENV, None)
        else:
            os.environ[LOCK_FD_ENV] = previous
