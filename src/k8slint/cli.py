from __future__ import annotations
import argparse
import os
import sys

from .model import RANK
from .report import build_report, render_json, render_md
from .rules import analyze, issue_finding
from .yamlmini import parse_json_stream, parse_yaml_stream


class InputError(Exception):
    pass


def collect_files(paths: list) -> list:
    out = []
    for p in paths:
        if os.path.isdir(p):
            names = sorted(n for n in os.listdir(p) if n.lower().endswith((".yaml", ".yml", ".json")))
            out.extend(os.path.join(p, n) for n in names)
        else:
            out.append(p)
    return [p.replace("\\", "/") for p in out]


def analyze_files(paths: list):
    """(파일 정보 목록, 지적 목록)을 돌려준다. 읽을 수 없는 파일이 있으면 InputError."""
    files_info: list = []
    entries: list = []
    findings: list = []
    for path in paths:
        try:
            with open(path, "rb") as fh:
                text = fh.read().decode("utf-8-sig")
        except OSError as exc:
            raise InputError(f"파일을 읽을 수 없습니다: {path} ({exc.strerror})") from exc
        except UnicodeDecodeError as exc:
            raise InputError(f"UTF-8 파일이 아닙니다: {path}") from exc
        is_json = path.lower().endswith(".json")
        result = parse_json_stream(text) if is_json else parse_yaml_stream(text)
        files_info.append({"path": path, "format": "json" if is_json else "yaml", "documents": len(result.docs)})
        entries.extend((path, doc) for doc in result.docs)
        findings.extend(issue_finding("KL900", path, w.document, w.line, w.message) for w in result.warnings)
        findings.extend(issue_finding("KL901", path, e.document, e.line, f"문서를 해석하지 못했습니다: {e.message}") for e in result.errors)
    findings.extend(analyze(entries))
    order = {p: i for i, p in enumerate(paths)}
    findings.sort(key=lambda f: (order[f.file], f.document, f.rule, f.path or ""))
    return files_info, findings


def main(argv: list | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="k8slint")
    sub = parser.add_subparsers(dest="cmd", required=True)
    chk = sub.add_parser("check", help="매니페스트 점검")
    chk.add_argument("paths", nargs="+", help="YAML/JSON 파일 또는 디렉터리")
    chk.add_argument("--format", choices=["md", "json"], default="md")
    chk.add_argument("--fail-on", choices=["none", "low", "medium", "high"], default="none")
    args = parser.parse_args(argv)

    paths = collect_files(args.paths)
    if not paths:
        print("점검할 파일이 없습니다.", file=sys.stderr)
        return 2
    try:
        files_info, findings = analyze_files(paths)
    except InputError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    report = build_report(files_info, findings)
    print(render_json(report) if args.format == "json" else render_md(report), end="\n" if args.format == "json" else "")
    if args.fail_on != "none":
        limit = RANK[args.fail_on.upper()]
        if any(RANK[f.severity] >= limit for f in findings):
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
