"""Общие вспомогательные функции Мини-Лаунчера."""
from __future__ import annotations

import html
import json
import os
import re
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any


@contextmanager
def file_lock(path: str | os.PathLike, timeout: float = 15.0, poll: float = 0.05):
    """Межпроцессная блокировка через отдельный lock-файл (Windows: msvcrt)."""
    lock_path = Path(path)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR)
    locked = False
    try:
        if os.name == "nt":
            import msvcrt

            if os.fstat(fd).st_size == 0:
                os.write(fd, b"\0")
            deadline = time.monotonic() + max(0.0, float(timeout))
            while True:
                try:
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                    locked = True
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError("Файл занят другим окном лаунчера")
                    time.sleep(poll)
        else:
            import fcntl

            deadline = time.monotonic() + max(0.0, float(timeout))
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    locked = True
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError("Файл занят другим окном лаунчера")
                    time.sleep(poll)
        yield
    finally:
        if locked:
            try:
                if os.name == "nt":
                    import msvcrt

                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
        try:
            os.close(fd)
        except OSError:
            pass


def now_ts() -> float:
    return time.time()


def fmt_size(num: float | int | None) -> str:
    if not num:
        return "0 Б"
    num = float(num)
    units = ["Б", "КБ", "МБ", "ГБ", "ТБ"]
    i = 0
    while num >= 1024 and i < len(units) - 1:
        num /= 1024.0
        i += 1
    if i == 0:
        return f"{int(num)} {units[i]}"
    return f"{num:.1f}".replace(".", ",") + f" {units[i]}"


def dir_size(path: str | os.PathLike) -> int:
    total = 0
    try:
        for root, _dirs, files in os.walk(path):
            for name in files:
                try:
                    total += os.path.getsize(os.path.join(root, name))
                except OSError:
                    pass
    except OSError:
        pass
    return total


def load_json(path: str | os.PathLike, default: Any = None) -> Any:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save_json(path: str | os.PathLike, data: Any) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        for attempt in range(5):
            try:
                os.replace(tmp_name, path)
                break
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(0.05 * (attempt + 1))
    finally:
        try:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
        except OSError:
            pass


def safe_filename(name: str) -> str:
    """Возвращает безопасное имя файла без каталогов и запрещённых символов."""
    name = (name or "").replace("\\", "/").split("/")[-1].strip()
    name = re.sub(r'[<>:"|?*\x00-\x1f]', "_", name)
    name = name.strip(" .")
    if not name or name in {".", ".."}:
        raise ValueError("Некорректное имя файла")
    return name


def safe_join(base: str | os.PathLike, filename: str) -> Path:
    base_path = Path(base).resolve()
    target = (base_path / safe_filename(filename)).resolve()
    if base_path != target.parent and base_path not in target.parents:
        raise ValueError("Путь выходит за пределы папки инстанса")
    return target


def clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def fmt_num(num: float | int | None) -> str:
    try:
        return f"{int(num):,}".replace(",", " ")
    except (TypeError, ValueError):
        return "0"


_URL_RE = re.compile(r"^(https?://|mailto:)", re.I)


def _safe_url(url: str, allow_mailto: bool = True) -> str | None:
    url = (url or "").strip()
    if _URL_RE.match(url):
        if url.lower().startswith("mailto:") and not allow_mailto:
            return None
        return url
    return None


def _escape_text(text: str) -> str:
    return html.escape(text, quote=True)


def _inline_md(text: str) -> str:
    """Инлайн-разметка Markdown. Входные данные — обычный текст (не HTML)."""
    out = _escape_text(text)
    # Изображения
    def img_repl(m: re.Match) -> str:
        alt, url = m.group(1), m.group(2)
        safe = _safe_url(url)
        if not safe or safe.lower().startswith("mailto:"):
            return alt
        return f'<img src="{_escape_text(safe)}" alt="{alt}" loading="lazy">'

    out = re.sub(r"!\[([^\]]*)\]\(([^)\s]+)(?:\s+&quot;[^&]*&quot;)?\)", img_repl, out)

    def link_repl(m: re.Match) -> str:
        label, url = m.group(1), m.group(2)
        safe = _safe_url(url)
        if not safe:
            return label
        return f'<a href="{_escape_text(safe)}" target="_blank" rel="noopener noreferrer">{label}</a>'

    out = re.sub(r"\[([^\]]+)\]\(([^)\s]+)(?:\s+&quot;[^&]*&quot;)?\)", link_repl, out)
    out = re.sub(r"`([^`\n]+)`", r"<code>\1</code>", out)
    out = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", out)
    out = re.sub(r"__([^_]+)__", r"<strong>\1</strong>", out)
    out = re.sub(r"(?<![\w*])\*([^*\n]+)\*(?![\w*])", r"<em>\1</em>", out)
    out = re.sub(r"(?<![\w_])_([^_\n]+)_(?![\w_])", r"<em>\1</em>", out)
    out = re.sub(r"~~([^~]+)~~", r"<del>\1</del>", out)
    return out


def markdown_to_html(md: str) -> str:
    """Небольшой безопасный конвертер Markdown в HTML (без raw HTML)."""
    if not md:
        return ""
    text = md.replace("\r\n", "\n").replace("\r", "\n")
    code_blocks: list[str] = []

    def stash_code(m: re.Match) -> str:
        lang = re.sub(r"[^a-zA-Z0-9_+-]", "", m.group(1) or "")
        code_blocks.append(f'<pre><code class="lang-{lang}">{_escape_text(m.group(2).strip(chr(10)))}</code></pre>')
        return f"\n\n@@CODEBLOCK{len(code_blocks) - 1}@@\n\n"

    text = re.sub(r"```([^\n`]*)\n(.*?)```", stash_code, text, flags=re.S)

    html_parts: list[str] = []
    lines = text.split("\n")
    i = 0
    para: list[str] = []
    list_tag: str | None = None

    def flush_para() -> None:
        nonlocal para
        if para:
            html_parts.append("<p>" + "<br>".join(_inline_md(l) for l in para) + "</p>")
            para = []

    def close_list() -> None:
        nonlocal list_tag
        if list_tag:
            html_parts.append(f"</{list_tag}>")
            list_tag = None

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        m_code = re.fullmatch(r"@@CODEBLOCK(\d+)@@", stripped)
        if m_code:
            flush_para()
            close_list()
            html_parts.append(code_blocks[int(m_code.group(1))])
            i += 1
            continue
        if not stripped:
            flush_para()
            close_list()
            i += 1
            continue
        m_head = re.match(r"^(#{1,4})\s+(.+?)\s*#*$", stripped)
        if m_head:
            flush_para()
            close_list()
            level = len(m_head.group(1))
            html_parts.append(f"<h{level}>{_inline_md(m_head.group(2))}</h{level}>")
            i += 1
            continue
        if re.fullmatch(r"([-*_])\s*\1\s*\1[\s\-*_]*", stripped):
            flush_para()
            close_list()
            html_parts.append("<hr>")
            i += 1
            continue
        m_quote = re.match(r"^>\s?(.*)$", stripped)
        if m_quote:
            flush_para()
            close_list()
            quote_lines = []
            while i < len(lines) and re.match(r"^\s*>\s?", lines[i]):
                quote_lines.append(re.sub(r"^\s*>\s?", "", lines[i]))
                i += 1
            html_parts.append("<blockquote><p>" + "<br>".join(_inline_md(x) for x in quote_lines) + "</p></blockquote>")
            continue
        m_ul = re.match(r"^[-*+]\s+(.*)$", stripped)
        m_ol = re.match(r"^\d+[.)]\s+(.*)$", stripped)
        if m_ul or m_ol:
            flush_para()
            tag = "ul" if m_ul else "ol"
            if list_tag != tag:
                close_list()
                html_parts.append(f"<{tag}>")
                list_tag = tag
            content = (m_ul or m_ol).group(1)
            html_parts.append(f"<li>{_inline_md(content)}</li>")
            i += 1
            continue
        if stripped.startswith("|") and i + 1 < len(lines) and re.match(r"^\s*\|[\s:|-]+\|\s*$", lines[i + 1]):
            flush_para()
            close_list()
            header_cells = [c.strip() for c in stripped.strip("|").split("|")]
            i += 2
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            table = ["<table><thead><tr>"]
            table += [f"<th>{_inline_md(c)}</th>" for c in header_cells]
            table.append("</tr></thead><tbody>")
            for row in rows:
                table.append("<tr>" + "".join(f"<td>{_inline_md(c)}</td>" for c in row) + "</tr>")
            table.append("</tbody></table>")
            html_parts.append("".join(table))
            continue
        para.append(stripped)
        i += 1

    flush_para()
    close_list()
    return "\n".join(html_parts)


_TAG_SCRIPT_RE = re.compile(r"<(script|style|iframe|object|embed|form)\b[^>]*>.*?</\1\s*>", re.I | re.S)
_TAG_SELF_RE = re.compile(r"<(script|style|iframe|object|embed|form)\b[^>]*/?>", re.I)
_EVENT_ATTR_RE = re.compile(r"\s+on[a-zA-Z]+\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+)", re.I)
_JS_URL_RE = re.compile(r"(?i)(href|src)\s*=\s*(\"|')\s*javascript:[^\"']*(\"|')")


def clean_html(raw: str | None) -> str:
    """Базовая серверная чистка HTML; окончательная — на фронтенде через whitelist."""
    if not raw:
        return ""
    out = _TAG_SCRIPT_RE.sub("", raw)
    out = _TAG_SELF_RE.sub("", out)
    out = _EVENT_ATTR_RE.sub("", out)
    out = _JS_URL_RE.sub(r'\1=\2#\3', out)
    return out


def split_args(arg_string: str | None) -> list[str]:
    """Разбивает строку аргументов как в командной строке Windows."""
    import shlex

    if not arg_string or not arg_string.strip():
        return []
    try:
        return shlex.split(arg_string, posix=False)
    except ValueError:
        return arg_string.split()
