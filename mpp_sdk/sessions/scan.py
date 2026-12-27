"""Scanner for private-looking text in an export bundle.

A net, not a guarantee. It finds patterns, not meaning: a name or a place
written as plain words passes. Every pattern is bounded so that a 200 KB
token cannot make it slow (see `tests/test_session_export.py`).

Plain stdlib only.
"""

from __future__ import annotations

import ipaddress
import re
import unicodedata
from bisect import bisect_left
from dataclasses import dataclass

from .naming import algorithm_tokens

_Q = r"[^\s\"']*"
_SEP = r"(?:\\{1,4}|/)"

_KNOWN_HOSTS = (
    r"github\.com|githubusercontent\.com|gitlab\.com|bitbucket\.org|claude\.ai|anthropic\.com"
    r"|slack\.com|discord(?:app)?\.com|notion\.so|google\.com|dropbox\.com|ngrok\.(?:io|app)"
    r"|trycloudflare\.com|amazonaws\.com|herokuapp\.com|vercel\.app|netlify\.app|pastebin\.com"
    r"|teams\.microsoft\.com|zoom\.us|whatsapp\.com|t\.me|telegram\.org"
)
_TLDS = r"com|org|net|io|dev|ai|edu|gov|ar|app|me|us|uk|de|es|br|cl"

_UNIX_ROOTS = (
    "home|Users|root|tmp|var|mnt|media|opt|etc|srv|run|usr|dev|proc|sys|boot|lib|bin|sbin"
    "|private|Volumes|snap|nix"
)

# (name, pattern, needs a check in code)
_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "email",
        re.compile(
            r"[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9][A-Za-z0-9-]{0,62}(?:\.[A-Za-z0-9-]{1,63}){0,8}"
        ),
    ),
    ("url", re.compile(r"\b(?:[A-Za-z][A-Za-z0-9+.-]{1,12})://[^\s\"'<>)]+")),
    (
        "url",
        re.compile(
            r"(?<![\w@.-])(?:[A-Za-z0-9-]{1,63}\.){0,5}(?:" + _KNOWN_HOSTS + r")\b" + _Q,
            re.IGNORECASE,
        ),
    ),
    (
        "url",
        re.compile(
            r"(?<![\w@.-])(?:www\.|(?:[A-Za-z0-9-]{1,63}\.){1,4}(?:" + _TLDS + r")\b)" + _Q,
            re.IGNORECASE,
        ),
    ),
    ("ipv4", re.compile(r"(?<![\d.])\d{1,3}(?:\.\d{1,3}){3}(?![\d.]*\d)")),
    ("ipv6", re.compile(r"(?<![\w:.])[0-9A-Fa-f:]{2,45}(?![\w:])")),  # checked in code
    ("mac", re.compile(r"(?<![\w:-])(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}(?![\w:-])")),
    ("mac", re.compile(r"(?<![\w.])[0-9A-Fa-f]{4}\.[0-9A-Fa-f]{4}\.[0-9A-Fa-f]{4}(?![\w.])")),
    (
        "local-hostname",
        re.compile(
            r"\b[A-Za-z0-9-]{1,63}(?:\.[A-Za-z0-9-]{1,63}){0,3}\.(?:local|lan|home|internal)\b",
            re.IGNORECASE,
        ),
    ),
    ("abs-path", re.compile(r"(?<![\w.:/<-])/(?:" + _UNIX_ROOTS + r")(?:/|\b)" + _Q)),
    ("abs-path", re.compile(r"(?<![\w])[A-Za-z]:" + _SEP + _Q)),
    ("abs-path", re.compile(r"(?<![\w:])(?://|\\{2,4})[A-Za-z0-9_.$-]{1,63}" + _SEP + _Q)),
    ("abs-path", re.compile(r"(?<![\w])~(?:[A-Za-z_][\w.-]{0,31})?" + _SEP + _Q)),
    ("abs-path", re.compile(r"\.\.(?:/|\\{1,4})")),
    ("token", re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]{8,}", re.IGNORECASE)),
    (
        "token",
        re.compile(
            r"\b(?:sk-[A-Za-z0-9_-]{8,}|gh[pousr]_[A-Za-z0-9]{8,}|github_pat_[A-Za-z0-9_]{8,}"
            r"|xox[baprs]-[A-Za-z0-9-]{8,}|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{20,})"
        ),
    ),
    (
        "token",
        re.compile(
            r"\b(?:password|passwd|pwd|token|secret|api[_-]?key|apikey|auth)\b[\"']?\s*[:=]\s*\S+",
            re.IGNORECASE,
        ),
    ),
    ("long-run", re.compile(r"[A-Za-z0-9+/_-]{32,}")),  # checked in code
    ("token", re.compile(r"(?<![\w.-])[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}")),
    (
        "serial",
        re.compile(
            r"\bserial\b(?:\s*(?:no\.?|number|nr|#))?\s*[:=#-]?\s*[A-Za-z0-9-]*\d[A-Za-z0-9-]*"
            r"|\bs/n\b\s*[:=#-]?\s*[A-Za-z0-9-]*\d[A-Za-z0-9-]*"
            r"|\bSN\s*[:=#]\s*[A-Za-z0-9-]*\d[A-Za-z0-9-]*"
            r"|\bSN[-\s]?\d{3,}",
            re.IGNORECASE,
        ),
    ),
    (
        "gps",
        re.compile(
            r"(?<![\d.])-?[1-9]\d?\.\d{4,}\s*[,;]\s*-?[1-9]\d{0,2}\.\d{4,}(?!\d)"
            r"|\b(?:lat(?:itude)?|lon(?:gitude)?|lng|gps)\b[\"']?\s*[:=]\s*-?\d"
            r"|(?<![\d.])\d{1,3}(?:\.\d{2,})?\s*°?\s*[NS]\b[\s,;]*\d{1,3}(?:\.\d{2,})?\s*°?\s*[EW]\b"
            r"|\d{1,3}\s*°\s*\d{1,2}\s*['′]"
            r"|(?<![\d.])-?\d{1,3}\.\d{2,}\s*°\s*[,;]?\s*-?\d{1,3}\.\d{2,}\s*°",
            re.IGNORECASE,
        ),
    ),
    ("gps", re.compile(r"(?<![\w.])-?\d{1,3}\.\d+\s*[,;\s]\s*-?\d{1,3}\.\d+(?![\w.])")),  # in code
    (
        "hostname",
        re.compile(
            r"\b(?:host(?:name)?|machine|node)\b[\"']?\s*[:=]\s*[\"']?[A-Za-z0-9][\w.-]*",
            re.IGNORECASE,
        ),
    ),
)

PATTERN_NAMES = tuple(dict.fromkeys(name for name, _ in _PATTERNS)) + ("lookalike",)

_LOOKALIKE_TOKEN = re.compile(r"[^\s\"',;()<>\[\]{}]+")


@dataclass(frozen=True)
class Finding:
    """One private-looking span. Holds the pattern name and place, never the text."""

    pattern: str
    line: int
    start: int
    end: int


def _normalise(text: str) -> str:
    """NFKC, without zero-width and other format characters."""
    if text.isascii():
        return text
    folded = unicodedata.normalize("NFKC", text)
    return "".join(c for c in folded if unicodedata.category(c) != "Cf")


def _ok_ipv6(s: str) -> bool:
    if s.count(":") < 2:
        return False
    try:
        ipaddress.IPv6Address(s)
    except ValueError:
        return False
    return True


# The label of a record of an automatic session. The tokens are the ones that
# `mpp_sdk.sessions.naming` and `protocol.run_label` write, nothing else: a
# free digit group would let `192-168-1-5` pass as a label.
_AUTO_TOKEN = (
    r"(?:sweep|operator|single|dyn\d{0,2}|rec\d{0,2}|new\d{0,2}|before|after"
    rf"|{'|'.join(algorithm_tokens())}"
    r"|b\d{1,3}|d\d{3}|r\d{1,3}|l\d{3})"
)
# The library adds "-2" and so on when a retried or redone measurement reuses a name.
AUTO_LABEL = re.compile(rf"\d{{8}}-\d{{4}}-[12]p(?:-{_AUTO_TOKEN}){{1,8}}(?:-\d{{1,2}})?")


_AUTO_PREFIX = re.compile(r"\d{8}-\d{4}-[12]p-")
_NAME_EXTRA = (
    (re.compile(r"(?<!\d)\d{1,3}(?:[-_. ]\d{1,3}){3}(?!\d)"), "ipv4"),
    (re.compile(r"(?i)(?<![a-z])s[-_. /]?n[-_. :]?\d{3,}"), "serial"),
)


def is_auto_label(text: str) -> bool:
    """True for a label that the automatic session naming can produce."""
    return AUTO_LABEL.fullmatch(text) is not None


def _is_label_like(frag: str) -> bool:
    """An automatic label, also as a file stem: `run_PSO_<label>.json`."""
    text = re.sub(r"\.json$", "", frag.replace("_", "-"))
    m = re.search(r"\d{8}-\d{4}-[12]p-", text)
    if not m:
        return False
    head = text[: m.start()]
    if head and not re.fullmatch(r"(?:(?:curve|run|[A-Za-z]{1,12}|v\d)-){1,4}", head):
        return False
    tail = re.sub(r"-\d{1,3}$", "", text[m.start() :].split(".")[0]) if head else text[m.start() :]
    return is_auto_label(tail) or is_auto_label(text[m.start() :].split(".")[0])


def find_private_text(text: str) -> list[Finding]:
    """Scan a short name-like text (label, algorithm, title) harder.

    Besides the text itself, scan it with `-` and `_` read as `.` and as a
    space, so `192-168-1-5` and `S-N-12345` are seen. An automatic label
    is scanned as it is.
    """
    found = find_private(text)
    if found or is_auto_label(text):
        return found
    # Digits next to letters hide an address from the plain patterns.
    for pat, name in _NAME_EXTRA:
        m = pat.search(text)
        if m:
            return [Finding(name, 1, m.start(), m.end())]
    if _AUTO_PREFIX.match(text):
        # Looks like an automatic label but is not one: an unknown tail.
        return [Finding("label", 1, 0, len(text))]
    for sep in (".", " "):
        found = find_private(re.sub(r"[-_]", sep, text))
        if found:
            return found
    return []


def _ok_pair(frag: str) -> bool:
    """A pair of decimals is a position when it fits latitude and longitude.

    A pair with a minus sign or a comma or a semicolon counts. Two positive
    numbers split by a space only (a table row) do not.
    """
    a, b = (float(x) for x in re.findall(r"-?\d+\.\d+", frag))
    if abs(a) > 90 or abs(b) > 180:
        return False
    return "-" in frag or "," in frag or ";" in frag


def _scan(text: str) -> list[Finding]:
    out: list[Finding] = []
    # One pass over the newlines: a count per match is quadratic.
    newlines = [m.start() for m in re.finditer("\n", text)]
    for name, rx in _PATTERNS:
        for m in rx.finditer(text):
            frag = m.group(0)
            if name == "ipv6" and not _ok_ipv6(frag):
                continue
            name_ = name
            pair = r"-?\d{1,3}\.\d+\s*[,;\s]\s*-?\d{1,3}\.\d+"
            if name == "gps" and re.fullmatch(pair, frag) and not _ok_pair(frag):
                continue
            if name == "long-run":
                # A word or a plain number is fine; letters mixed with digits are not.
                if not (any(c.isdigit() for c in frag) and any(c.isalpha() for c in frag)):
                    continue
                if _is_label_like(frag):
                    continue
                name_ = "token"
            line = bisect_left(newlines, m.start()) + 1
            out.append(Finding(name_, line, m.start(), m.end()))
    for m in _LOOKALIKE_TOKEN.finditer(text):
        tok = m.group(0)
        if tok.isascii() or not any(c in tok for c in "/\\@.:"):
            continue
        has_ascii = any(c.isascii() and c.isalpha() for c in tok)
        has_other = any(not c.isascii() and c.isalpha() for c in tok)
        if has_ascii and has_other:
            out.append(
                Finding("lookalike", bisect_left(newlines, m.start()) + 1, m.start(), m.end())
            )
    return out


def find_private(text: str) -> list[Finding]:
    """Find spans in `text` that look like private data.

    The text is scanned as it is and again after NFKC folding and removal of
    zero-width characters. A path-like or host-like token that mixes ASCII
    letters with other letters is reported as `lookalike`. The result has no
    matched text, so it is safe to print.
    """
    found = _scan(text)
    norm = _normalise(text)
    if norm != text:
        found += _scan(norm)
    out = sorted(set(found), key=lambda f: (f.start, f.pattern))
    return out
