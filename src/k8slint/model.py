"""지적 사항(Finding)과 심각도 정의."""
from __future__ import annotations
from dataclasses import asdict, dataclass

SEVERITIES = ("INFO", "LOW", "MEDIUM", "HIGH")
RANK = {s: i for i, s in enumerate(SEVERITIES)}


@dataclass
class Finding:
    rule: str
    severity: str
    message: str
    file: str
    document: int
    kind: str | None
    name: str | None
    namespace: str | None
    path: str | None
    container: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)
