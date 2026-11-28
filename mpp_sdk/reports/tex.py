"""Run the system TeX Live on a prepared report folder."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from pathlib import Path

TIMEOUT_S = 90

INSTALL_HINT = (
    "Install TeX Live, for example: sudo apt install latexmk texlive-latex-base "
    "texlive-latex-recommended texlive-fonts-recommended texlive-latex-extra"
)


class ReportError(RuntimeError):
    """The report could not be built. The message is safe to show to a user."""


class TexNotFoundError(ReportError):
    """No LaTeX compiler was found on this machine."""


_FLAGS = ["-no-shell-escape", "-interaction=nonstopmode", "-halt-on-error"]


def find_compiler() -> list[list[str]]:
    """The command list to run, in order: `latexmk`, else `pdflatex` twice."""
    if shutil.which("latexmk") and shutil.which("pdflatex"):
        pdflatex = " ".join(["pdflatex", *_FLAGS, "%O", "%S"])
        return [["latexmk", "-norc", "-pdf", f"-pdflatex={pdflatex}", "report.tex"]]
    if shutil.which("pdflatex"):
        cmd = ["pdflatex", *_FLAGS, "report.tex"]
        return [cmd, cmd]  # second pass settles page references
    raise TexNotFoundError(f"No LaTeX compiler found (latexmk or pdflatex). {INSTALL_HINT}")


_PATH_RE = re.compile(r"(?:[A-Za-z]:)?(?:[\\/][^\s'\":,;()\[\]]+)+")


def scrub_paths(text: str) -> str:
    """Replace absolute paths in a message by their file name, so no local path leaks."""
    return _PATH_RE.sub(lambda m: re.split(r"[\\/]", m.group(0))[-1] or "<path>", text)


def _log_excerpt(workdir: Path) -> str:
    log = workdir / "report.log"
    if not log.is_file():
        return "no log file"
    lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
    for k, line in enumerate(lines):
        if line.startswith("!"):
            return "\n".join(lines[k : k + 6])
    return "\n".join(lines[-8:])


def check_log(log_text: str) -> None:
    """Fail on a log that shows content lost from the page, so it is never silent."""
    if "Overfull \\vbox" in log_text:
        raise ReportError("LaTeX cut content at the bottom of a page (Overfull \\vbox)")
    if "Float(s) lost" in log_text:
        raise ReportError("LaTeX lost a figure or table (Float(s) lost)")


def compile_pdf(workdir: Path) -> Path:
    """Compile `workdir/report.tex` and return the path of `report.pdf`.

    TeX runs without shell escape. The environment forbids it from opening
    files outside the folder (`openin_any`, `openout_any`). No shell is used.
    One deadline of `TIMEOUT_S` covers all passes.
    """
    commands = find_compiler()
    env = dict(os.environ, openin_any="p", openout_any="p")
    deadline = time.monotonic() + TIMEOUT_S
    for cmd in commands:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ReportError(f"LaTeX did not finish in {TIMEOUT_S} s")
        try:
            result = subprocess.run(
                cmd,
                cwd=workdir,
                env=env,
                shell=False,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=remaining,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise ReportError(f"LaTeX did not finish in {TIMEOUT_S} s") from None
        except OSError as exc:
            raise ReportError(f"could not start {cmd[0]}: {scrub_paths(str(exc))}") from exc
        if result.returncode != 0:
            excerpt = scrub_paths(re.sub(r"[ \t]+", " ", _log_excerpt(workdir)))
            raise ReportError(f"LaTeX failed:\n{excerpt}")
    log = workdir / "report.log"
    if log.is_file():
        check_log(log.read_text(encoding="utf-8", errors="replace"))
    pdf = workdir / "report.pdf"
    if not pdf.is_file():
        raise ReportError("LaTeX finished but made no PDF")
    return pdf
