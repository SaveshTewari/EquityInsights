"""Safe path joining for user-supplied file names (v0.2).

Backup-restore (and any future download/restore endpoint) must treat a
client-supplied name as a *basename only*: never join it directly onto a
base directory.  :func:`join_within_base` enforces that contract.
"""

from __future__ import annotations

import re
from pathlib import Path

__all__ = ["join_within_base"]

_DRIVE_RE = re.compile(r"^[A-Za-z]:")


def join_within_base(base, name) -> Path:
    """Join *name* onto *base*, raising ``ValueError`` on traversal.

    *name* must be a single plain file name: no path separators
    (``/`` or ``\\\\``), no ``..`` component/substring, not ``.``/``..``
    itself, not absolute (POSIX or Windows-drive), not empty, and no NUL
    bytes.  The resolved result is additionally verified to lie directly
    inside the resolved base.  Returns the candidate :class:`Path`
    (the file need not exist).
    """
    if name is None:
        raise ValueError("file name must not be empty")
    candidate_name = str(name)
    if not candidate_name or not candidate_name.strip():
        raise ValueError("file name must not be empty")
    if "\x00" in candidate_name:
        raise ValueError("file name contains a NUL byte")
    if candidate_name in (".", "..") or ".." in candidate_name:
        raise ValueError(f"unsafe file name: {candidate_name!r}")
    if "/" in candidate_name or "\\" in candidate_name:
        raise ValueError(f"file name must be a basename only: {candidate_name!r}")
    if Path(candidate_name).is_absolute() or _DRIVE_RE.match(candidate_name):
        raise ValueError(f"file name must not be absolute: {candidate_name!r}")
    if Path(candidate_name).name != candidate_name:
        raise ValueError(f"file name must be a basename only: {candidate_name!r}")

    base_path = Path(base).expanduser().resolve()
    candidate = base_path / candidate_name
    # Defence in depth: the resolved candidate must sit directly in base.
    # ``resolve()`` on a not-yet-existing file still normalises the parent,
    # and catches a pre-existing symlink inside base pointing out of it.
    resolved_parent = candidate.parent.resolve()
    if resolved_parent != base_path:
        raise ValueError(f"file escapes base directory: {candidate_name!r}")
    return candidate
