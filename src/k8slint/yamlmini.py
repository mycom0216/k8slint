"""제한된 YAML 부분집합 파서 (PyYAML 미사용).

지원: 들여쓰기 매핑, '- ' 리스트(키와 같은 들여쓰기 포함), 스칼라(문자열/정수/실수/true·false/null),
      따옴표 문자열, '#' 주석, '---' 다중 문서, 빈 '[]'/'{}'.
미지원(만나면 경고, 값은 원문 문자열로 보존): 앵커(&)/별칭(*)/태그(!), 플로우 스타일({..}, [..]),
      블록 스칼라(|, >)는 줄바꿈으로 이은 문자열로만 취급.
오류(해당 문서를 건너뜀): 탭 들여쓰기, 중복 키, 닫히지 않은 따옴표, 여러 줄 일반 스칼라, 들여쓰기 불일치.
참고: YAML 1.2처럼 yes/no/on/off는 문자열로 취급한다.
"""
from __future__ import annotations
import json
import re
from dataclasses import dataclass, field


class YamlError(Exception):
    def __init__(self, message: str, line: int):
        super().__init__(message)
        self.message = message
        self.line = line


@dataclass
class Line:
    no: int
    indent: int
    text: str


@dataclass
class ParseIssue:
    document: int
    line: int | None
    message: str


@dataclass
class Doc:
    index: int  # 1부터 시작, 내용이 있는 문서만 센다
    data: object
    start_line: int


@dataclass
class ParseResult:
    docs: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    errors: list = field(default_factory=list)


# 따옴표 내부의 #을 데이터로 보존한다. 따옴표 밖에서도 공백 뒤의 #만 인라인 주석으로 간주한다.
def _strip_comment(s: str) -> str:
    quote = None
    i = 0
    while i < len(s):
        ch = s[i]
        prev = s[i - 1] if i else " "
        if quote:
            if quote == '"' and ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in "\"'" and prev in " \t":
            quote = ch
        elif ch == "#" and prev in " \t":
            return s[:i]
        i += 1
    return s


def _find_colon(text: str) -> int:
    """따옴표 밖의 첫 '키: ' 콜론 위치. 없으면 -1. 플로우로 시작하면 -1."""
    if text[:1] in ("{", "["):
        return -1
    quote = None
    i = 0
    while i < len(text):
        ch = text[i]
        if quote:
            if quote == '"' and ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in "\"'" and (i == 0 or text[i - 1] in " \t"):
            quote = ch
        elif ch == ":" and (i + 1 == len(text) or text[i + 1] in " \t"):
            return i
        i += 1
    return -1


def _unquote(s: str, no: int) -> str:
    q = s[0]
    if len(s) < 2 or s[-1] != q:
        raise YamlError("따옴표가 닫히지 않았거나 따옴표 뒤에 다른 글자가 있습니다", no)
    if q == '"':
        try:
            return json.loads(s)
        except ValueError:
            return s[1:-1]
    return s[1:-1].replace("''", "'")


_INT = re.compile(r"-?(0|[1-9]\d*)")
_FLOAT = re.compile(r"-?(0|[1-9]\d*)\.\d+")


def _scalar(s: str, no: int):
    if s[0] in "\"'":
        return _unquote(s, no)
    if s in ("true", "True", "TRUE"):
        return True
    if s in ("false", "False", "FALSE"):
        return False
    if s in ("null", "Null", "NULL", "~"):
        return None
    if _INT.fullmatch(s):
        return int(s)
    if _FLOAT.fullmatch(s):
        return float(s)
    return s


def _is_item(text: str) -> bool:
    return text == "-" or text.startswith("- ")


def _split_kv(text: str, no: int):
    idx = _find_colon(text)
    if idx < 0:
        raise YamlError("'키: 값' 형식이 아닙니다", no)
    key = text[:idx].strip()
    rest = text[idx + 1:].strip()
    if not key:
        raise YamlError("빈 키는 지원하지 않습니다", no)
    if key[0] in "\"'":
        key = _unquote(key, no)
    return key, rest


# 전처리는 빈 줄과 주석을 제거하되 원본 줄 번호를 보관한다. 이후 문서 파싱 실패를 실제 파일 줄에 연결할 수 있다.
def _prepare(chunk: list) -> list:
    lines = []
    for no, raw in chunk:
        if raw.strip() == "":
            continue
        body = _strip_comment(raw.rstrip())
        if body.strip() == "":
            continue
        lead = len(body) - len(body.lstrip(" "))
        if body[lead:lead + 1] == "\t":
            raise YamlError("들여쓰기에 탭 문자는 지원하지 않습니다", no)
        lines.append(Line(no, lead, body.strip()))
    return lines


class _Parser:
    def __init__(self, lines: list, warns: list):
        self.lines = lines
        self.i = 0
        self.warns = warns

    def parse(self):
        value = self._block(self.lines[0].indent)
        if self.i < len(self.lines):
            raise YamlError("들여쓰기가 맞지 않거나 해석할 수 없는 구문입니다", self.lines[self.i].no)
        return value

    def _block(self, indent: int):
        ln = self.lines[self.i]
        if _is_item(ln.text):
            return self._list(indent)
        return self._map(indent)

    def _map(self, indent: int):
        result: dict = {}
        while self.i < len(self.lines):
            ln = self.lines[self.i]
            if ln.indent < indent:
                break
            if ln.indent > indent:
                raise YamlError("들여쓰기가 맞지 않습니다", ln.no)
            if _is_item(ln.text):
                raise YamlError("매핑 안에 예상치 못한 리스트 항목이 있습니다", ln.no)
            key, rest = _split_kv(ln.text, ln.no)
            if key in result:
                raise YamlError(f"중복 키: {key}", ln.no)
            self.i += 1
            result[key] = self._value(rest, indent, ln)
        return result

    def _list(self, indent: int):
        result: list = []
        while self.i < len(self.lines):
            ln = self.lines[self.i]
            if ln.indent < indent:
                break
            if ln.indent > indent:
                raise YamlError("들여쓰기가 맞지 않습니다", ln.no)
            if not _is_item(ln.text):
                break
            body = ln.text[1:]
            stripped = body.lstrip(" ")
            if stripped == "":
                self.i += 1
                nxt = self.lines[self.i] if self.i < len(self.lines) else None
                result.append(self._block(nxt.indent) if nxt and nxt.indent > indent else None)
                continue
            offset = 1 + (len(body) - len(stripped))
            if _is_item(stripped):
                self.lines[self.i] = Line(ln.no, indent + offset, stripped)
                result.append(self._list(indent + offset))
            elif _find_colon(stripped) >= 0:
                self.lines[self.i] = Line(ln.no, indent + offset, stripped)
                result.append(self._map(indent + offset))
            else:
                self.i += 1
                result.append(self._value(stripped, indent, ln))
        return result

    def _value(self, rest: str, indent: int, ln: Line):
        if rest == "":
            if self.i < len(self.lines):
                nxt = self.lines[self.i]
                if nxt.indent > indent:
                    return self._block(nxt.indent)
                if nxt.indent == indent and _is_item(nxt.text):
                    return self._list(indent)
            return None
        head = rest[0]
        if head in "|>":
            self.warns.append((ln.no, "블록 스칼라(|, >)는 줄바꿈으로 이은 문자열로만 취급합니다"))
            parts = []
            while self.i < len(self.lines) and self.lines[self.i].indent > indent:
                parts.append(self.lines[self.i].text)
                self.i += 1
            return "\n".join(parts)
        if head in "&*!":
            self.warns.append((ln.no, "앵커(&)/별칭(*)/태그(!)는 지원하지 않아 원문 문자열로 둡니다"))
            return rest
        if head in "{[":
            if rest == "[]":
                return []
            if rest == "{}":
                return {}
            self.warns.append((ln.no, "플로우 스타일({..}, [..])은 지원하지 않아 원문 문자열로 둡니다"))
            return rest
        value = _scalar(rest, ln.no)
        if self.i < len(self.lines) and self.lines[self.i].indent > indent:
            raise YamlError("여러 줄 일반 스칼라나 잘못된 들여쓰기는 지원하지 않습니다", self.lines[self.i].no)
        return value


_DOC_SEP = re.compile(r"^---\s*(#.*)?$")
_DOC_END = re.compile(r"^\.\.\.\s*(#.*)?$")


# 전체 파일 대신 문서 단위로 파싱한다. 제한된 문법 때문에 한 문서가 실패하더라도 그 뒤의 문서를 검사할 수 있다.
def parse_yaml_stream(text: str) -> ParseResult:
    text = text.lstrip("﻿")
    chunks: list = []
    cur: list = []
    for no, raw in enumerate(text.splitlines(), 1):
        if _DOC_SEP.match(raw) or _DOC_END.match(raw):
            chunks.append(cur)
            cur = []
            continue
        cur.append((no, raw))
    chunks.append(cur)

    result = ParseResult()
    index = 0
    for chunk in chunks:
        try:
            lines = _prepare(chunk)
        except YamlError as exc:
            index += 1
            result.errors.append(ParseIssue(index, exc.line, exc.message))
            continue
        if not lines:
            continue
        index += 1
        warns: list = []
        try:
            data = _Parser(lines, warns).parse()
        except YamlError as exc:
            result.errors.append(ParseIssue(index, exc.line, exc.message))
            continue
        except RecursionError:
            result.errors.append(ParseIssue(index, lines[0].no, "중첩이 너무 깊습니다"))
            continue
        result.warnings.extend(ParseIssue(index, ln, msg) for ln, msg in warns)
        result.docs.append(Doc(index, data, lines[0].no))
    return result


def parse_json_stream(text: str) -> ParseResult:
    result = ParseResult()
    try:
        data = json.loads(text.lstrip("﻿"))
    except ValueError as exc:
        line = getattr(exc, "lineno", None)
        result.errors.append(ParseIssue(1, line, f"JSON 문법 오류: {exc}"))
        return result
    if isinstance(data, dict) and data.get("kind") == "List" and isinstance(data.get("items"), list):
        items = data["items"]
    elif isinstance(data, list):
        items = data
    elif isinstance(data, dict):
        items = [data]
    else:
        result.errors.append(ParseIssue(1, None, "최상위 값이 객체 또는 객체 배열이 아닙니다"))
        return result
    for i, item in enumerate(items, 1):
        result.docs.append(Doc(i, item, 1))
    return result
