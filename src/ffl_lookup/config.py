"""Where the cache lives."""

from __future__ import annotations

import os
from pathlib import Path


def default_data_dir() -> Path:
    """``$FFL_LOOKUP_HOME``, else ``$XDG_CACHE_HOME/ffl-lookup``, else ``~/.cache/ffl-lookup``."""
    env = os.environ.get("FFL_LOOKUP_HOME")
    if env:
        return Path(env).expanduser()
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "ffl-lookup"
