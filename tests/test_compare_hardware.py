from harness import common, compare_hardware
from mpp_sdk.runs import library


def test_recorded_samples_reproduce_recorded_duty():
    """The comparison is valid only with the same algorithm and start duty."""
    specs = {s.label: s for s in common.algorithm_specs()}
    paths = sorted(compare_hardware.DATA_DIR.glob("run_*.json"))
    assert len(paths) == 15
    for path in paths:
        run = library.load(path)
        algorithm = specs[run.algorithm].make(compare_hardware.start_duty(run))
        for sample in run.samples:
            duty = algorithm.step(sample.voltage, sample.current)
            assert abs(duty - sample.duty) < 1e-9, path.name
