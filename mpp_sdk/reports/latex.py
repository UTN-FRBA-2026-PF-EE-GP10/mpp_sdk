"""LaTeX text helpers for the session report.

Every string that comes from a record (titles, notes, field values, labels)
is user input. It must pass through `latex_escape` before it reaches a
`.tex` file, and it must never be used as a path or a command name.
"""

from __future__ import annotations

import math
import unicodedata

_ASCII_MAP = {
    "\\": r"\textbackslash{}",
    "{": r"\{",
    "}": r"\}",
    "$": r"\$",
    "&": r"\&",
    "#": r"\#",
    "_": r"\_",
    "%": r"\%",
    "^": r"\textasciicircum{}",
    "~": r"\textasciitilde{}",
}

# Characters this project uses. Everything else outside ASCII and the Latin-1
# letters becomes "?" so an odd character cannot stop the build.
_UNICODE_MAP = {
    "°": r"\textdegree{}",
    "℃": r"\textdegree{}C",
    "Ω": r"\ensuremath{\Omega}",
    "Ω": r"\ensuremath{\Omega}",
    "µ": r"\textmu{}",
    "μ": r"\textmu{}",
    "±": r"\textpm{}",
    "–": "--",
    "—": "---",
    "−": r"\textminus{}",
    "‐": "-",
    "‑": "-",
    "×": r"\texttimes{}",
    "÷": r"\textdiv{}",
    "·": r"\textperiodcentered{}",
    "•": r"\textbullet{}",
    "‘": "`",
    "’": "'",
    "“": "``",
    "”": "''",
    "…": r"\ldots{}",
    " ": "~",
    " ": r"\,",
    " ": r"\,",
    "≈": r"\ensuremath{\approx}",
    "≤": r"\ensuremath{\leq}",
    "≥": r"\ensuremath{\geq}",
    "→": r"\ensuremath{\rightarrow}",
    "²": r"\textsuperscript{2}",
    "³": r"\textsuperscript{3}",
    "½": r"\textonehalf{}",
    "€": r"\texteuro{}",
    "α": r"\ensuremath{\alpha}",
    "β": r"\ensuremath{\beta}",
    "η": r"\ensuremath{\eta}",
    "Δ": r"\ensuremath{\Delta}",
    "π": r"\ensuremath{\pi}",
}

# U+00C0-U+00FF letters (without the multiplication and division signs) are
# in the T1 font encoding and load through inputenc.
_LATIN1_LETTERS = {chr(c) for c in range(0xC0, 0x100)} - {"×", "÷"}


def latex_escape(text: object, *, multiline: bool = False) -> str:
    """Return `text` as plain LaTeX text that cannot run a command.

    Special characters are escaped. Non-ASCII characters are mapped or become
    `?`. Line breaks become spaces, or `\\newline{}` with `multiline=True`.
    """
    s = unicodedata.normalize("NFC", str(text))
    out: list[str] = []
    for ch in s:
        if ch in _ASCII_MAP:
            out.append(_ASCII_MAP[ch])
        elif ch in "\n\r\t\x0b\x0c\u2028\u2029":
            out.append(r"\newline{}" if multiline and ch == "\n" else " ")
        elif ch in _UNICODE_MAP:
            out.append(_UNICODE_MAP[ch])
        elif ch in _LATIN1_LETTERS or " " <= ch <= "~":
            out.append(ch)
        elif ord(ch) < 0x20 or ord(ch) == 0x7F:
            continue  # control characters
        else:
            out.append("?")
    return "".join(out)


def macro(name: str, value: object, *, multiline: bool = False) -> str:
    """One `\\newcommand` line. `name` is a fixed identifier, never user text."""
    if not name.isalpha():
        raise ValueError(f"macro name must be letters only: {name!r}")
    return f"\\newcommand{{\\{name}}}{{{latex_escape(value, multiline=multiline)}}}\n"


def num(x: float | None, digits: int = 2, none: str = "--") -> str:
    """A number as text, or `none` for a missing value."""
    return none if x is None or not math.isfinite(x) else f"{x:.{digits}f}"
