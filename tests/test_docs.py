"""The docs map (docs/index.md) stays complete and doc paths in the repo stay valid."""

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"


def _tracked(*patterns: str) -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", "-co", "--exclude-standard", "--", *patterns],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return out.splitlines()


def test_every_page_is_in_the_map():
    linked = set(re.findall(r"\]\(([\w./-]+\.md)", (DOCS / "index.md").read_text()))
    pages = {
        str(p.relative_to(DOCS))
        for p in DOCS.rglob("*.md")
        # Section pages repeat the map for one tab. IDEAS.md is not on the site.
        if p.name not in ("README.md", "index.md", "IDEAS.md")
    }

    assert pages - linked == set()


def test_doc_paths_named_in_the_repo_exist():
    missing = []
    for name in _tracked("*.py", "*.md", "*.rs", "*.ts", "*.tsx", "*.json", "*.sh", "*.yml"):
        path = ROOT / name
        # Recorded sessions keep the paths of their day.
        if name.startswith(("data/", "reports/", "research_notes/", ".agents/")):
            continue
        if not path.is_file():
            continue
        for doc in re.findall(r"[\w./-]*\bdocs/[\w./-]+\.md\b", path.read_text(errors="ignore")):
            # A path counts from the repo root, from the file, or from a folder above it
            # (hardware/dimmer has its own docs/ folder).
            bases = [path.parent, *path.parent.parents]
            if not any((base / doc).is_file() for base in bases if base.is_relative_to(ROOT)):
                missing.append(f"{name}: {doc}")

    assert missing == []
