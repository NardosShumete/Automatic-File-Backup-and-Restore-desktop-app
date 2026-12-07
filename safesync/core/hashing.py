"""SHA-256 helpers for source files and completed snapshots."""

from __future__ import annotations

import hashlib
from pathlib import Path

from safesync.core.cancellation import CancelToken

CHUNK_SIZE = 1024 * 1024


def sha256_file(path: Path, cancel_token: CancelToken | None = None) -> str:
    """Return the SHA-256 digest of a file, checking cancellation between reads."""
    digest = hashlib.sha256()
    with path.open("rb") as file_handle:
        while True:
            if cancel_token is not None:
                cancel_token.raise_if_cancelled()
            chunk = file_handle.read(CHUNK_SIZE)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()
