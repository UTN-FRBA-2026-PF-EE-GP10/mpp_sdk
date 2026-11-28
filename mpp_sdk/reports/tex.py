"""Run the system TeX Live on a prepared report folder."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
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


def _log_excerpt(workdir: Path) -> str:
    log = workdir / "report.log"
    if not log.is_file():
        return "no log file"
    lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
    for k, line in enumerate(lines):
        if line.startswith("!"):
            return "\n".join(lines[k : k + 6])
    return "\n".join(lines[-8:])


def compile_pdf(workdir: Path) -> Path:
    """Compile `workdir/report.tex` and return the path of `report.pdf`.

    TeX runs without shell escape. The environment forbids it from opening
    files outside the folder (`openin_any`, `openout_any`). No shell is used.
    """
    commands = find_compiler()
    env = dict(os.environ, openin_any="p", openout_any="p")
    for cmd in commands:
        try:
            result = subprocess.run(
                cmd,
                cwd=workdir,
                env=env,
                shell=False,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=TIMEOUT_S,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise ReportError(f"LaTeX did not finish in {TIMEOUT_S} s") from None
        except OSError as exc:
            raise ReportError(f"could not start {cmd[0]}: {exc}") from exc
        if result.returncode != 0:
            excerpt = re.sub(r"[ \t]+", " ", _log_excerpt(workdir))
            raise ReportError(f"LaTeX failed:\n{excerpt}")
    pdf = workdir / "report.pdf"
    if not pdf.is_file():
        raise ReportError("LaTeX finished but made no PDF")
    return pdf
