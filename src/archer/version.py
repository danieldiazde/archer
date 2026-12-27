"""A name for the exact code that is running."""

import hashlib
import json
import platform
from importlib.metadata import version
from pathlib import Path


def _digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def code_sha256() -> str:
    """Every forecast is saved with this, so it can be traced to the exact code."""
    package = Path(__file__).resolve().parent
    files = {
        str(p.relative_to(package)): _digest(p.read_bytes())
        for p in sorted(package.rglob("*.py"))
    }
    deps = {k: version(k) for k in ("pydantic", "pandas", "pandas-market-calendars")}
    return _digest(json.dumps([platform.python_version(), deps, files]).encode())
