"""Shared source fingerprints and immutable artifact path validation."""

import hashlib
from pathlib import Path

from pydantic import Field

from containshield.models import StrictModel

TERMINAL_AGENT_ERRORS = {
    "LOCAL_MODEL_TIMEOUT",
    "LOCAL_MODEL_HTTP_ERROR",
    "MODEL_UNAVAILABLE",
    "INVALID_MODEL_METADATA",
    "REMOTE_MODEL_FORBIDDEN",
    "MODEL_DIGEST_CHANGED",
    "MALFORMED_RESPONSE_LIMIT",
    "INVALID_OBSERVATION_BINDING",
    "MODEL_OUTPUT_INVALID",
}


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()



class SourceFile(StrictModel):
    path: str
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")



def _inside(root: Path, relative: str | Path) -> Path:
    path = (root / relative).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError("registry path escapes its declared root")
    return path



def source_inventory(root: Path) -> tuple[SourceFile, ...]:
    paths = [path for directory in ("src", "scripts") for path in (root / directory).rglob("*.py")]
    paths.extend(
        root / name
        for name in (
            "pyproject.toml",
            "uv.lock",
            "requirements.txt",
            "requirements-lock.txt",
        )
        if (root / name).exists()
    )
    if not paths:
        raise ValueError("source tree is empty")
    return tuple(
        SourceFile(path=path.relative_to(root).as_posix(), sha256=_sha(path.read_bytes()))
        for path in sorted(paths)
    )



def _tree_hash(files: tuple[SourceFile, ...]) -> str:
    return _sha("".join(f"{item.path}:{item.sha256}\n" for item in files).encode())

