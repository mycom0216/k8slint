"""비밀 값 판별. 값 자체는 어떤 출력에도 넣지 않는다(리포트에는 환경변수 이름만 나온다)."""
from __future__ import annotations
import re

SECRET_NAME_RE = re.compile(
    r"(PASSWORD|PASSWD|SECRET|TOKEN|API[_-]?KEY|PRIVATE[_-]?KEY|CREDENTIAL|ACCESS[_-]?KEY)",
    re.IGNORECASE,
)


def is_secret_env_name(name: object) -> bool:
    return isinstance(name, str) and SECRET_NAME_RE.search(name) is not None
