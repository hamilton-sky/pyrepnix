"""Terminal drill-down over saved summaries. No project code or network access."""

from __future__ import annotations

import shutil
import sys

from pyrepnix.history import Row, render, safe, trend
from pyrepnix.reporting.terminal import Painter

_COLORS = {"healthy": "green", "pass": "green", "fail": "red", "error": "red", "warn": "yellow", "findings": "yellow"}


def _chart(values: list[int]) -> str:
    chars = "._-+=*#@"
    peak = max(values, default=0) or 1
    return "".join(chars[v * (len(chars) - 1) // peak] for v in reversed(values))


def frame(
    runs: list[Row],
    paint: Painter,
    *,
    index: int = 0,
    page: int = 0,
    issues: bool = False,
    slow: bool = False,
    width: int = 88,
    height: int | None = 24,
) -> tuple[str, int, int]:
    if not runs:
        return render(runs), 0, 1
    row = runs[index]
    lines: list[str] = []

    def add(text: str, *styles: str) -> None:
        lines.append(paint(safe(text)[: max(width - 1, 1)], *styles))

    revision = (row["revision"] or "no revision")[:12] + ("*" if row["dirty"] else "")
    status = row["status"]
    add(
        f"PYREPNIX   /   CHECK {index + 1} of {len(runs)}    {row['recordedAt'][:19]} UTC    {revision}", "bold", "cyan"
    )
    add("=" * width, "dim")
    add(
        f"{status.upper()}    {row['findings']} findings   {row['new']} new   {row['errors']} errors   "
        f"{row['durationMs'] / 1000:.2f}s",
        "bold",
        _COLORS.get(status, "dim"),
    )
    counts = row["testCounts"]
    info = f"    {counts['executed']} executed   {counts['skipped']} skipped" if counts else ""
    hits = sum(r["cached"] for r in row["results"])
    add(f"Tests {row['testEvidence']}{info}   {hits} cache hit{'s' if hits != 1 else ''}")
    if row["missingRequired"]:
        add("Missing   " + ", ".join(row["missingRequired"]), "red")
    window = runs[index : index + min(30, max(1, width // 3))]
    if len(window) > 1:
        delta = trend(window)["delta"]
        change = f"{delta['findings']:+} vs previous" if delta else "not comparable"
        add(f"Findings   {_chart([r['findings'] for r in window])}   {change}   oldest -> selected", "cyan")
        durations = [r["durationMs"] for r in window]
        add(f"Time       {_chart(durations)}   peak {max(durations) / 1000:.2f}s")
    results = [r for r in row["results"] if not issues or r["status"] != "pass"]
    if slow:
        results.sort(key=lambda r: r["durationMs"], reverse=True)
    page_size = max(1, height - len(lines) - 6 if height else len(results))
    pages = max(1, (len(results) + page_size - 1) // page_size)
    page = min(page, pages - 1)
    mode = ("issues only" if issues else "all checks") + (" / slowest first" if slow else " / category order")
    add(f"{mode}   page {page + 1}/{pages}", "dim")
    compact = width < 62
    add("STATUS   NEW   PROVIDER" if compact else "STATUS     NEW   TOTAL    TIME   PROVIDER / SCOPE", "bold")
    for item in results[page * page_size : (page + 1) * page_size]:
        scope = f" / {item['scope']}" if item["scope"] != "." else ""
        duration = "cache" if item["cached"] else f"{item['durationMs'] / 1000:.2f}s"
        if compact:
            add(f"{item['status']:<8} {item['new']:>3}   {item['provider']}{scope}", _COLORS.get(item["status"], "dim"))
            continue
        add(
            f"{item['status']:<9} {item['new']:>4} {item['findings']:>7} {duration:>8}   "
            f"{item['provider']}{scope}   {item['category']}",
            _COLORS.get(item["status"], "dim"),
        )
    if not results:
        add("No matching checks." if issues else "No checks ran.")
    add("-" * width, "dim")
    if height:
        add("o older  n newer  j/k pages  f filter  s sort  q quit", "cyan")
    return "\n".join(lines), page, pages


def _read_key() -> str:
    if sys.platform == "win32":
        import msvcrt

        return msvcrt.getwch().lower()
    import termios
    import tty

    fd = sys.stdin.fileno()
    settings = termios.tcgetattr(fd)
    try:
        tty.setcbreak(fd)
        return sys.stdin.read(1).lower()
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, settings)


def display(runs: list[Row], paint: Painter, *, once: bool = False) -> None:
    interactive = bool(runs and not once and sys.stdin.isatty() and sys.stdout.isatty())
    index = page = 0
    issues = slow = False
    if interactive:
        sys.stdout.write("\033[?1049h")
    try:
        while True:
            size = shutil.get_terminal_size()
            text, page, pages = frame(
                runs,
                paint,
                index=index,
                page=page,
                issues=issues,
                slow=slow,
                width=size.columns,
                height=size.lines if interactive else None,
            )
            if interactive:
                sys.stdout.write("\033[2J\033[H")
            encoding = sys.stdout.encoding or "utf-8"
            print(text.encode(encoding, "replace").decode(encoding), flush=True)
            if not interactive:
                return
            key = _read_key()
            if key in ("q", "", "\x03", "\x04"):
                return
            if key == "j":
                page = min(page + 1, pages - 1)
            elif key == "k":
                page = max(0, page - 1)
            else:
                page = 0
                if key == "o":
                    index = min(index + 1, len(runs) - 1)
                elif key == "n":
                    index = max(index - 1, 0)
                elif key == "f":
                    issues = not issues
                elif key == "s":
                    slow = not slow
    except (EOFError, KeyboardInterrupt):
        pass
    finally:
        if interactive:
            sys.stdout.write("\033[?1049l")
            sys.stdout.flush()
