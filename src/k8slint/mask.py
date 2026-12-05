"""비밀 값 판별. 값 자체는 어떤 출력에도 넣지 않는다(리포트에는 환경변수 이름만 나온다)."""
from __future__ import annotations
import re

SECRET_NAME_RE = re.compile(
    r"(PASSWORD|PASSWD|SECRET|TOKEN|API[_-]?KEY|PRIVATE[_-]?KEY|CREDENTIAL|ACCESS[_-]?KEY)",
    re.IGNORECASE,
)


# 이름만으로 민감 변수 후보를 분류하는 휴리스틱이다. 값이 진짜 비밀인지 판정하거나 값을 복호화하지 않는다.
def is_secret_env_name(name: object) -> bool:
    return isinstance(name, str) and SECRET_NAME_RE.search(name) is not None
