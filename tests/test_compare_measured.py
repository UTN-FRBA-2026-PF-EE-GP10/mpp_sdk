from pathlib import Path

from harness.compare_measured import EXAMPLE_CURVES, load_curves

ROOT = Path(__file__).resolve().parent.parent


def test_the_named_folder_loads_without_its_runs():
    records = load_curves(ROOT / EXAMPLE_CURVES)
    assert records
    assert all(record.points for record in records)
