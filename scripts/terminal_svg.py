#!/usr/bin/env python3
"""Render a scripted shell session as an animated SVG terminal.

Commands come from a session file (one per line, '#' comments) and are typed
out one character at a time; their output is read from a fake home directory.
Supported commands: whoami, pwd, echo, cat, ls [-a], column [-x].
"""

import argparse
import random
import shlex
import sys
from pathlib import Path
from xml.sax.saxutils import escape

FONT_SIZE = 14
CHAR_W = 8.4          # 0.6em: the grid every character is placed on
LINE_H = 21
PAD_X = 20
TITLE_H = 34
PAD_TOP = 14
PAD_BOTTOM = 16
MIN_COLS = 64
TERM_COLS = 80        # width ls and column lay their grids out in

BG = "#0d1117"
BORDER = "#30363d"
FG = "#c9d1d9"
DIM = "#8b949e"
GREEN = "#7ee787"
BLUE = "#79c0ff"
RED = "#ff7b72"


def grid(items, across=False, width=TERM_COLS, gap=2):
    """Lay items out in as few rows as fit, like GNU ls (-x: fill rows first)."""
    n = len(items)
    for rows in range(1, n + 1):
        cols = -(-n // rows)
        cells = [[None] * cols for _ in range(rows)]
        for i, item in enumerate(items):
            r, c = (i // cols, i % cols) if across else (i % rows, i // rows)
            if r < rows and c < cols:
                cells[r][c] = item
        widths = [max((len(cells[r][c]) for r in range(rows) if cells[r][c] is not None),
                      default=0) for c in range(cols)]
        if sum(widths) + gap * (cols - 1) <= width or rows == n:
            lines = []
            for row in cells:
                filled = [(item, widths[c]) for c, item in enumerate(row) if item is not None]
                lines.append((" " * gap).join(item.ljust(w) for item, w in filled).rstrip())
            return lines
    return []


class Shell:
    def __init__(self, home, user):
        self.home = home.resolve()
        self.user = user

    def resolve(self, arg):
        if arg in ("~", f"/home/{self.user}"):
            rel = ""
        elif arg.startswith("~/"):
            rel = arg[2:]
        elif arg.startswith(f"/home/{self.user}/"):
            rel = arg[len(f"/home/{self.user}/"):]
        elif arg.startswith("/"):
            return None
        else:
            rel = arg
        path = (self.home / rel).resolve()
        return path if path.is_relative_to(self.home) else None

    def run(self, line):
        """Return (output lines, is_error) for one command line."""
        try:
            argv = shlex.split(line)
        except ValueError as e:
            return [f"sh: {e}"], True
        cmd, args = argv[0], argv[1:]
        if cmd == "whoami":
            return [self.user], False
        if cmd == "pwd":
            return [f"/home/{self.user}"], False
        if cmd == "echo":
            return [" ".join(args)], False
        if cmd == "cat":
            out, err = [], False
            for arg in args:
                path = self.resolve(arg)
                if path is None or not path.is_file():
                    out.append(f"cat: {arg}: No such file or directory")
                    err = True
                    continue
                out += path.read_text(encoding="utf-8").splitlines()
            return out, err
        if cmd == "ls":
            show_all = "-a" in args
            targets = [a for a in args if not a.startswith("-")] or ["~"]
            out, err = [], False
            for arg in targets:
                path = self.resolve(arg)
                if path is None or not path.exists():
                    out.append(f"ls: cannot access '{arg}': No such file or directory")
                    err = True
                    continue
                if path.is_file():
                    out.append(arg)
                    continue
                names = sorted(p.name for p in path.iterdir()
                               if show_all or not p.name.startswith("."))
                if len(targets) > 1:
                    out.append(f"{arg}:")
                out += grid(names)
            return out, err
        if cmd == "column":
            across = "-x" in args
            items, err = [], False
            for arg in (a for a in args if not a.startswith("-")):
                path = self.resolve(arg)
                if path is None or not path.is_file():
                    return [f"column: {arg}: No such file or directory"], True
                items += [l for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
            return grid(items, across), err
        return [f"{cmd}: command not found"], True


def read_session(path):
    lines = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line and not line.startswith("#"):
            lines.append(line)
    return lines


def render(commands, shell, host, seed):
    rng = random.Random(seed)
    prompt = [(f"{shell.user}@{host}", GREEN), (":", FG), ("~", BLUE), ("$ ", FG)]
    prompt_len = sum(len(s) for s, _ in prompt)

    body = []         # SVG elements for the terminal contents
    cursor = []       # (time, col, row) the cursor moves to
    row, t = 0, 0.4
    widest = MIN_COLS

    def x(col):
        return PAD_X + col * CHAR_W

    def y(r):
        return TITLE_H + PAD_TOP + r * LINE_H + FONT_SIZE

    def shown(at):
        return f'<set attributeName="opacity" to="1" begin="{at:.2f}s" fill="freeze"/>'

    def line_text(r, cols, spans, at):
        tspans = "".join(f'<tspan fill="{c}">{escape(s)}</tspan>' for s, c in spans)
        return (f'<text x="{x(0):.1f}" y="{y(r)}" textLength="{cols * CHAR_W:.1f}" '
                f'lengthAdjust="spacing" opacity="0">{tspans}{shown(at)}</text>')

    def show_prompt(at):
        body.append(line_text(row, prompt_len, prompt, at))
        cursor.append((at, prompt_len, row))

    show_prompt(0.0)
    for line in commands:
        t += 0.5
        col = prompt_len
        for i, ch in enumerate(line):
            if ch != " ":
                body.append(f'<text x="{x(col):.1f}" y="{y(row)}" fill="{FG}" opacity="0">'
                            f'{escape(ch)}{shown(t)}</text>')
            col += 1
            cursor.append((t, col, row))
            t += rng.uniform(0.055, 0.14)
            if ch == " " or (i + 1 < len(line) and line[i + 1] in "/.~-"):
                t += rng.uniform(0.04, 0.16)
        widest = max(widest, col + 1)
        t += 0.35

        output, is_error = shell.run(line)
        for out in output:
            row += 1
            if out:
                body.append(line_text(row, len(out), [(out, RED if is_error else FG)], t))
                widest = max(widest, len(out) + 1)
            t += 0.03
        row += 1
        t += 0.25
        show_prompt(t)

    rows = row + 1
    width = round(PAD_X * 2 + widest * CHAR_W)
    height = TITLE_H + PAD_TOP + rows * LINE_H + PAD_BOTTOM
    end = t + 0.01

    times = ";".join(f"{ct / end:.4f}" for ct, _, _ in cursor)
    xs = ";".join(f"{x(c):.1f}" for _, c, _ in cursor)
    ys = ";".join(f"{y(r) - FONT_SIZE + 2}" for _, _, r in cursor)
    caret = (
        f'<rect x="{x(prompt_len):.1f}" y="{y(0) - FONT_SIZE + 2}" width="{CHAR_W:.1f}" '
        f'height="{FONT_SIZE + 3}" fill="{FG}">'
        f'<animate attributeName="x" calcMode="discrete" values="{xs}" keyTimes="{times}" '
        f'dur="{end:.2f}s" fill="freeze"/>'
        f'<animate attributeName="y" calcMode="discrete" values="{ys}" keyTimes="{times}" '
        f'dur="{end:.2f}s" fill="freeze"/>'
        f'<animate attributeName="opacity" calcMode="discrete" values="1;0" keyTimes="0;0.5" '
        f'dur="1.06s" repeatCount="indefinite"/>'
        f'</rect>'
    )

    transcript = []
    for line in commands:
        transcript.append(f"$ {line}")
        transcript += shell.run(line)[0]
    title = f"{shell.user}@{host}: ~"

    return "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" xml:space="preserve">',
        f"<title>{escape(chr(10).join(transcript))}</title>",
        "<style>text{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,"
        "'Liberation Mono','DejaVu Sans Mono',monospace;"
        f"font-size:{FONT_SIZE}px;white-space:pre}}</style>",
        f'<rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="8" '
        f'fill="{BG}" stroke="{BORDER}"/>',
        f'<line x1="0.5" y1="{TITLE_H}" x2="{width - 0.5}" y2="{TITLE_H}" stroke="{BORDER}"/>',
        '<circle cx="20" cy="17" r="6" fill="#ff5f56"/>',
        '<circle cx="40" cy="17" r="6" fill="#ffbd2e"/>',
        '<circle cx="60" cy="17" r="6" fill="#27c93f"/>',
        f'<text x="{width / 2:.1f}" y="22" fill="{DIM}" text-anchor="middle" '
        f'style="font-size:12px">{escape(title)}</text>',
        *body,
        caret,
        "</svg>",
        "",
    ])


def main():
    root = Path(__file__).resolve().parent.parent
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--session", type=Path, default=root / "profile/session")
    ap.add_argument("--home", type=Path, default=root / "profile/home")
    ap.add_argument("--user", default="troy")
    ap.add_argument("--host", default="github")
    ap.add_argument("--seed", type=int, default=911)
    ap.add_argument("-o", "--output", type=Path, default=root / "terminal.svg")
    args = ap.parse_args()

    commands = read_session(args.session)
    if not commands:
        sys.exit(f"{args.session}: no commands")
    svg = render(commands, Shell(args.home, args.user), args.host, args.seed)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(svg, encoding="utf-8")


if __name__ == "__main__":
    main()
