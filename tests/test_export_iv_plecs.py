import pytest

pytest.importorskip("pvlib")

from scripts.export_iv_plecs import write_readme  # noqa: E402


def test_readme_changes_only_when_the_content_does(tmp_path):
    write_readme(tmp_path, "2026-01-01", changed=True)
    first = (tmp_path / "README.md").read_text()
    assert "MPPT_SERIE_PyO.plecs" in first

    write_readme(tmp_path, "2026-02-02", changed=False)
    assert (tmp_path / "README.md").read_text() == first

    write_readme(tmp_path, "2026-02-02", changed=True)
    assert "2026-02-02" in (tmp_path / "README.md").read_text()
