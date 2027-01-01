#!/usr/bin/env python3

from __future__ import annotations

import ast
import importlib.util
import json
import re
import subprocess
import sys
import types
from collections import Counter
from collections.abc import Collection, Iterator
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from named_files import named

ROOT = Path("frontend/src")
SERVER = Path("src/sift")
DESKTOP = Path("desktop/src")
BASELINE = Path(__file__).resolve().parent / "display_dashes_baseline.json"
OWN_FILES = (
    "scripts/check_display_dashes.py",
    "scripts/display_dashes_baseline.json",
    "tests/gates/server_copy.py",
)


def _under(folder: Path, pattern: str, only: Collection[str] | None) -> Iterator[Path]:
    for path in sorted(folder.rglob(pattern)):
        if only is None or path.as_posix() in only:
            yield path


def _server_copy_module() -> types.ModuleType:
    path = Path(__file__).resolve().parents[1] / "tests" / "gates" / "server_copy.py"
    spec = importlib.util.spec_from_file_location("_server_copy", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load the server copy reader from {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules["_server_copy"] = module
    spec.loader.exec_module(module)
    return module


_SERVER_COPY = _server_copy_module()
DISPLAY_ARGUMENTS: frozenset[str] = _SERVER_COPY.DISPLAY_ARGUMENTS


STRING = re.compile(r"""(['"])((?:\\.|(?!\1)[^\\\n])*)\1""")
TEMPLATE = re.compile(r"`((?:\\.|[^`\\])*)`", re.S)


def _blank(match: re.Match[str]) -> str:
    return "\n" * match.group().count("\n")


def _without_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", _blank, text, flags=re.S)
    text = re.sub(r"<!--.*?-->", _blank, text, flags=re.S)
    return re.sub(r"^(\s*)//.*$", r"\1", text, flags=re.M)


_ERROR_ARGUMENT = re.compile(r"\bError\(\s*$")


def client_template_dashes(code: str) -> list[tuple[int, str]]:
    return [
        (code[: match.start()].count("\n") + 1, match.group(1))
        for match in TEMPLATE.finditer(code)
        if " -- " in match.group(1)
        and not _ERROR_ARGUMENT.search(code[max(0, match.start() - 40) : match.start()])
    ]


def _markup_only(text: str) -> str:
    text = re.sub(r"<script[\s\S]*?</script>", _blank, text)
    text = re.sub(r"<style[\s\S]*?</style>", _blank, text)
    text = re.sub(r"<!--[\s\S]*?-->", _blank, text)
    return re.sub(r"/\*[\s\S]*?\*/", _blank, text)


EXEMPTIONS: dict[str, str] = {
    "sql-comment": (
        "Inside a SQL statement two hyphens open a comment, and SQLite keeps a statement's text as"
        " written: a schema's comments and a trigger's body are stored data."
    ),
    "seam-marker": (
        "A string holding one SQL comment line, used to cut a statement at that line, has to equal"
        " the statement's own text."
    ),
    "the-dash-itself": "A dash quoted on its own is code looking for the dash, as this file is.",
    "end-of-options": (
        "Two hyphens alone end a command's options: unquoted in shell, and before an address in a"
        " command line kept as a string."
    ),
    "section-banner": "Hyphens drawn either side of a comment's title are a rule, not a dash.",
    "stored-sentence": (
        "Words older versions stored in rows, matched whole so a row can be said in today's words."
    ),
    "lockfile": "A lockfile is the package manager's output, word for word.",
}

_LOCKFILE = re.compile(r"(?:^|/)(?:[^/]+\.lock|package-lock\.json)$")
_THE_DASH_ITSELF = re.compile(r"""(['"`]) -{2} \1""")
_BEFORE_AN_ADDRESS = re.compile(r" -{2} (?=[a-z][a-z0-9+.-]*://)")
_BANNER = re.compile(r"^\s*(?:#|//|;)\s*-{2,}\s+\S.*?\s-{2,}\s*$")
_STORED_SENTENCE = re.compile(
    r"(?<=often temporary) -{2} (?=try it again)| -{2} (?=it is not a site any of its downloaders)"
)
_WRAPPED = re.compile(r"^\s*(?:#:?|///?|/\*+|\*|;|<!--)?\s*--(?:\s|$)")
_SQL_STATEMENT = re.compile(
    r"\b(?:SELECT|INSERT|UPDATE|DELETE|CREATE|DROP|ALTER|PRAGMA|WHERE|JOIN|VALUES|ORDER BY"
    r"|GROUP BY)\b"
)
_SQL_COMMENT_LINE = re.compile(r"(?m)^[ \t]*--(?:[ \t]|$)")
_SQL_FRAGMENT = re.compile(r"\b(?:AND|OR|NOT|EXISTS|CASE|WHEN|THEN|ELSE|END|IS|NULL|IN|ON|AS)\b")
_SEAM_MARKER = re.compile(r"^\n[ \t]*--[ \t][^\n]*\n?$")
_HEREDOC = re.compile(r"<<-?\s*['\"]?([A-Za-z_]\w*)['\"]?")
_YAML_RUN = re.compile(r"^(\s*)(?:-\s+)?run:\s*(.*)$")
_FENCE = re.compile(r"^\s*(?:```|~~~)")


def _neutral(match: re.Match[str]) -> str:
    return match.group().replace("-", "x")


def refused(line: str) -> bool:
    return (
        " -- " in line
        or line.rstrip().endswith(" --")
        or " --\\n" in line
        or bool(_WRAPPED.match(line))
    )


def _shell_masked(lines: list[str]) -> list[str]:
    out: list[str] = []
    quote = ""
    heredoc: str | None = None
    for line in lines:
        if heredoc is not None:
            out.append(line)
            if line.strip() == heredoc:
                heredoc = None
            continue
        masked, quote, heredoc = _shell_masked_line(line, quote, heredoc)
        out.append(masked)
    return out


def _shell_masked_line(line: str, quote: str, heredoc: str | None) -> tuple[str, str, str | None]:
    chars = list(line)
    i = 0
    while i < len(line):
        c = line[i]
        if quote:
            i, quote = _in_quotes(c, i, quote)
        elif c == "\\":
            i += 1
        elif c in "'\"":
            quote = c
        elif c == "#" and (i == 0 or line[i - 1].isspace()):
            break
        elif (
            line.startswith("--", i)
            and (i == 0 or line[i - 1].isspace())
            and (i + 2 == len(line) or line[i + 2].isspace())
        ):
            chars[i] = chars[i + 1] = "x"
            i += 1
        elif line.startswith("<<", i) and not line.startswith("<<<", i):
            found = _HEREDOC.match(line, i)
            heredoc = found.group(1) if found else heredoc
        i += 1
    return "".join(chars), quote, heredoc


def _in_quotes(c: str, i: int, quote: str) -> tuple[int, str]:
    if quote == "'":
        return i, "" if c == "'" else quote
    if c == "\\":
        return i + 1, quote
    if c == '"':
        return i, ""
    return i, quote


def _yaml_masked(lines: list[str]) -> list[str]:
    out = list(lines)
    i = 0
    while i < len(lines):
        found = _YAML_RUN.match(lines[i])
        if found is None:
            i += 1
            continue
        indent, rest = len(found.group(1)), found.group(2)
        if rest[:1] in {"|", ">"}:
            end = i + 1
            while end < len(lines) and (
                not lines[end].strip() or len(lines[end]) - len(lines[end].lstrip()) > indent
            ):
                end += 1
            out[i + 1 : end] = _shell_masked(lines[i + 1 : end])
            i = end
            continue
        out[i] = lines[i][: found.start(2)] + _shell_masked([rest])[0]
        i += 1
    return out


def _markdown_masked(lines: list[str]) -> list[str]:
    out = list(lines)
    start: int | None = None
    for number, line in enumerate(lines):
        if not _FENCE.match(line):
            continue
        if start is None:
            start = number + 1
            continue
        out[start:number] = _shell_masked(lines[start:number])
        start = None
    return out


def _is_sql(value: str) -> bool:
    if _SQL_STATEMENT.search(value):
        return True
    return bool(_SQL_COMMENT_LINE.search(value) and _SQL_FRAGMENT.search(value))


def _python_sql_masked(text: str, lines: list[str]) -> list[str]:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return lines
    prose = {
        id(node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
    }
    out = list(lines)
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            value = node.value
        elif isinstance(node, ast.JoinedStr):
            value = "".join(
                part.value
                for part in node.values
                if isinstance(part, ast.Constant) and isinstance(part.value, str)
            )
        else:
            continue
        if id(node) in prose or node.end_lineno is None or node.end_col_offset is None:
            continue
        if "--" not in value:
            continue
        seam = bool(_SEAM_MARKER.match(value))
        if not seam and not _is_sql(value):
            continue
        for number in range(node.lineno, node.end_lineno + 1):
            raw = out[number - 1].encode("utf-8")
            begin = node.col_offset if number == node.lineno else 0
            end = node.end_col_offset if number == node.end_lineno else len(raw)
            segment = raw[begin:end]
            at = segment.find(b"--")
            if at < 0:
                continue
            cut = begin + at
            masked = raw[:cut] + b"x" * (end - cut) + raw[end:]
            out[number - 1] = masked.decode("utf-8", "replace")
    return out


def file_dashes(path: str, text: str) -> list[tuple[int, str]]:
    if _LOCKFILE.search(path):
        return []
    original = text.split("\n")
    lines = list(original)
    if not any(refused(line) for line in lines):
        return []
    lines = _masked(path, text, lines)
    found: list[tuple[int, str]] = []
    for number, line in enumerate(lines, 1):
        if _BANNER.match(line):
            continue
        for rule in (_THE_DASH_ITSELF, _BEFORE_AN_ADDRESS, _STORED_SENTENCE):
            line = rule.sub(_neutral, line)
        if refused(line):
            found.append((number, original[number - 1]))
    return found


def _masked(path: str, text: str, lines: list[str]) -> list[str]:
    if path.endswith(".py"):
        lines = _python_sql_masked(text, lines)
    elif path.endswith(".sh"):
        lines = _shell_masked(lines)
    elif path.endswith((".yml", ".yaml")):
        lines = _yaml_masked(lines)
    elif path.endswith(".md"):
        lines = _markdown_masked(lines)
    return lines


def listed(root: Path) -> list[str]:
    result = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=root,
        capture_output=True,
        check=True,
    )
    return sorted({one for one in result.stdout.decode("utf-8", "replace").split("\0") if one})


def tree_dashes(root: Path, only: Collection[str] | None = None) -> list[tuple[str, int, str]]:
    paths = listed(root)
    if not paths:
        raise SystemExit("git listed no files here, so this check would pass any tree")
    found: list[tuple[str, int, str]] = []
    for path in paths:
        file = root / path
        if only is not None and path not in only:
            continue
        if not file.is_file():
            continue
        data = file.read_bytes()
        if b"\0" in data:
            continue
        text = data.decode("utf-8", "replace")
        found += [(path, number, line) for number, line in file_dashes(path, text)]
    return found


def _tree_side(only: Collection[str] | None) -> int:
    found = tree_dashes(Path.cwd(), only)
    if not found:
        return 0
    print("A dash made of two hyphens, which this repository does not write:\n")
    for path, number, line in found:
        said = line.strip()[:100].encode("ascii", "backslashreplace").decode("ascii")
        print(f"  {path}:{number}\n      {said}")
    print(
        f"\n{len(found)} lines in {len({path for path, _, _ in found})} files. Rewrite the sentence"
        " with a comma, a colon, a full stop or parentheses."
    )
    return 1


def main() -> int:
    only = named(sys.argv[1:], OWN_FILES, Path.cwd())
    tree = _tree_side(only)
    return _display_side(only) or tree


def _display_side(only: Collection[str] | None) -> int:
    found: list[str] = []
    for path in _under(ROOT, "*", only):
        if path.suffix not in {".svelte", ".ts"} or ".test." in path.name:
            continue
        text = path.read_text(encoding="utf-8")
        code = _without_comments(text)
        for match in STRING.finditer(code):
            if " -- " not in match.group(2):
                continue
            line = code[: match.start()].count("\n") + 1
            found.append(f"  {path}:{line}\n      {match.group(2).strip()[:100]}")
        for line, said in client_template_dashes(code):
            found.append(f"  {path}:{line}\n      {said.strip()[:100]}")

        if path.suffix == ".svelte":
            for number, line_text in enumerate(_markup_only(text).splitlines(), 1):
                if " -- " in line_text:
                    found.append(f"  {path}:{number}\n      {line_text.strip()[:100]}")
    found += _server_side(only)

    if found:
        print("Text on screen must use an em dash:\n")
        print("\n".join(found))
        print(f"\n{len(found)} to fix. Use an em dash in anything the app renders.")
        return 1
    return _ratchet(only, record="--record" in sys.argv)


_LOG_CALL = re.compile(
    r"\b(?:log|logger|console)\.\w+\((?:[^()]|\((?:[^()]|\([^()]*\))*\))*\)", re.S
)


def desktop_strings(text: str) -> list[tuple[int, str]]:
    code = _LOG_CALL.sub(_blank, _without_comments(text))
    return [
        (code[: match.start()].count("\n") + 1, match.group(match.lastindex or 0))
        for match in (*STRING.finditer(code), *TEMPLATE.finditer(code))
    ]


def desktop_dashes(text: str) -> list[tuple[int, str]]:
    return [(line, said) for line, said in desktop_strings(text) if " -- " in said]


def widened_server(copy: list[Any]) -> list[tuple[str, int, str]]:
    return [
        (one.path, one.line, one.text)
        for one in copy
        if one.via not in DISPLAY_ARGUMENTS and " -- " in one.text
    ]


def _widened(only: Collection[str] | None) -> list[tuple[str, int, str]]:
    found = widened_server(_SERVER_COPY.server_copy(only))
    for path in _under(DESKTOP, "*.ts", only):
        if ".test." in path.name:
            continue
        for line, said in desktop_dashes(path.read_text(encoding="utf-8")):
            found.append((path.as_posix(), line, said))
    return found


def _ratchet(only: Collection[str] | None, *, record: bool) -> int:
    found = _widened(only)
    now = Counter(path for path, _line, _text in found)
    if not BASELINE.exists():
        if record:
            _write(now)
            return 0
        print(f"{BASELINE.name} is missing: python scripts/check_display_dashes.py --record")
        return 1
    recorded: dict[str, int] = {
        key: value
        for key, value in json.loads(BASELINE.read_text(encoding="utf-8")).items()
        if not key.startswith("_")
    }
    if only is not None:
        now.update(
            {path: n for path, n in recorded.items() if path not in only and Path(path).is_file()}
        )
    rose = [path for path in sorted(now) if now[path] > recorded.get(path, 0)]
    fell = [path for path in sorted(recorded) if now.get(path, 0) < recorded[path]]
    if rose:
        print("Text on screen must use an em dash. These files say ' -- ' more than recorded:\n")
        for path, line, text in found:
            if path in rose:
                print(f"  {path}:{line}\n      {text.strip()[:100]}")
        return 1
    if fell and not record:
        print(
            "RATCHET FELL: fewer ' -- ' on screen than recorded. Record it so it cannot come back:"
        )
        print("    python scripts/check_display_dashes.py --record\n  " + "\n  ".join(fell))
        return 1
    if fell:
        _write(now)
    return 0


def _write(now: Counter[str]) -> None:
    note = (
        "Server copy outside the ten argument names, and the desktop shell: ' -- ' on screen, "
        "per file. May only fall; see scripts/check_display_dashes.py."
    )
    BASELINE.write_text(
        json.dumps({"_note": note, **dict(sorted(now.items()))}, indent="\t") + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(f"display dashes: recorded {sum(now.values())} in {len(now)} files")


def _server_side(only: Collection[str] | None) -> list[str]:
    found: list[str] = []
    for path in _under(SERVER, "*.py", only):
        if "/tests/" in path.as_posix() or path.name.startswith("test_"):
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError:  # pragma: no cover
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            for keyword in node.keywords:
                if keyword.arg not in DISPLAY_ARGUMENTS:
                    continue
                for text in _literal_text(keyword.value):
                    if " -- " in text:
                        found.append(f"  {path}:{keyword.value.lineno}\n      {text.strip()[:100]}")
    return found


def _literal_text(node: ast.expr) -> list[str]:
    out: list[str] = []
    for inner in ast.walk(node):
        if isinstance(inner, ast.Constant) and isinstance(inner.value, str):
            out.append(inner.value)
    return out


if __name__ == "__main__":
    sys.exit(main())
