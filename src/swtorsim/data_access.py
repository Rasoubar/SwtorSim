"""Keeps the files a web request names inside the project's data folder.

The local web servers (local_server.py) pass file names and ability ids from the browser, and from files other people
shared, on to the loaders. While ``web_request()`` is active the loaders refuse anything outside ``data/``. The command
line and the hosted browser build are not limited.
"""

import os
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parents[2] / "data"

_IN_WEB_REQUEST: ContextVar[bool] = ContextVar("swtorsim_in_web_request", default=False)


@contextmanager
def web_request():
    """Limits this thread's file loading to the data folder."""
    token = _IN_WEB_REQUEST.set(True)
    try:
        yield
    finally:
        _IN_WEB_REQUEST.reset(token)


@lru_cache(maxsize=None)
def _allowed_folders(data_dir: Path) -> tuple[str, ...]:
    """The data folder, plus the real place of any subfolder that is a link (say, one ``extractor`` shared by copies)."""
    folders = {data_dir, data_dir.resolve(), *(child.resolve() for child in data_dir.iterdir() if child.is_dir())}
    return tuple(os.path.normcase(folder) for folder in folders)


def confine_to_data(path):
    """Returns ``path`` unchanged. During a web request, raises ValueError if it is outside the data folder.

    Checks the text of the path, before the disk is touched: on Windows, merely looking whether a network path like
    ``\\\\server\\share`` exists already sends the user's sign-in to that server.
    """
    text = str(path).strip()
    if not _IN_WEB_REQUEST.get() or text in ("", "."):
        return path
    full = os.path.normcase(os.path.normpath(os.path.join(DATA_DIR.parent, text)))
    if not any(full == folder or full.startswith(folder + os.sep) for folder in _allowed_folders(DATA_DIR)):
        raise ValueError(f"Only files inside the project's data folder can be used here: {text}")
    return path
