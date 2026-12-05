"""마크다운/JSON 리포트."""
from __future__ import annotations
import json

from . import __version__
from .model import SEVERITIES
from .rules import RULES


# 파일 정보와 지적 목록을 공통 보고서 모델로 모은다. JSON과 Markdown이 별도의 검사 규칙이나 집계를 갖지 않는다.
def build_report(files: list, findings: list) -> dict:
    by_sev = {s: 0 for s in reversed(SEVERITIES)}
    by_rule: dict = {}
    for f in findings:
        by_sev[f.severity] += 1
        by_rule[f.rule] = by_rule.get(f.rule, 0) + 1
    return {
        "tool": "k8slint",
        "version": __version__,
        "files": files,
        "summary": {
            "total": len(findings),
            "by_severity": by_sev,
            "by_rule": dict(sorted(by_rule.items())),
        },
        "findings": [f.to_dict() for f in findings],
    }


def render_json(report: dict) -> str:
    return json.dumps(report, ensure_ascii=False, indent=2)


def render_md(report: dict) -> str:
    s = report["summary"]
    sev = s["by_severity"]
    docs = sum(f["documents"] for f in report["files"])
    out = [
        "# K8sLint 리포트",
        "",
        f"- 검사 파일: {len(report['files'])}개, 문서(리소스): {docs}개",
        f"- 지적: {s['total']}건 (HIGH {sev['HIGH']} · MEDIUM {sev['MEDIUM']} · LOW {sev['LOW']} · INFO {sev['INFO']})",
        "",
    ]
    if not report["findings"]:
        out.append("지적 사항이 없습니다.")
        return "\n".join(out) + "\n"
    out += ["## 규칙별 건수", "", "| 규칙 | 심각도 | 설명 | 건수 |", "|---|---|---|---|"]
    for rule, n in s["by_rule"].items():
        sv, title = RULES[rule]
        out.append(f"| {rule} | {sv} | {title} | {n} |")
    out += ["", "## 지적 목록"]
    current = None
    for f in report["findings"]:
        if f["file"] != current:
            current = f["file"]
            out += ["", f"### {current}", ""]
        who = f"`{f['kind']}/{f['name']}`" if f["kind"] else f"문서 {f['document']}"
        extra = []
        if f["path"]:
            extra.append(f"`{f['path']}`")
        if f["container"]:
            extra.append(f"컨테이너 `{f['container']}`")
        tail = f" ({', '.join(extra)})" if extra else ""
        out.append(f"- **[{f['severity']}] {f['rule']}** {who}{tail} — {f['message']}")
    return "\n".join(out) + "\n"
