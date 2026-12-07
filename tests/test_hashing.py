"""Tests for file hashing."""

from pathlib import Path

from safesync.core.hashing import sha256_file


def test_sha256_file_returns_expected_digest(tmp_path: Path) -> None:
    """Hashing returns the standard SHA-256 digest for file contents."""
    path = tmp_path / "payload.txt"
    path.write_bytes(b"SafeSync")

    assert sha256_file(path) == (
        "e6dd6807ce4763ea0f23d7e9db674a1fb37e7423db20bba6b4f67498f075498c"
    )
