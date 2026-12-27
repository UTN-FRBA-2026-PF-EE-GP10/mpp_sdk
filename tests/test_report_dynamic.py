"""Dynamic lamp scenario in the session report: reference staircase, metrics, build."""

import shutil
from dataclasses import replace

import numpy as np
import pytest
from dynamic_session import LEVEL_P, build

from mpp_sdk import metrics
from mpp_sdk.reports import build_session_report, load_from_directory
from mpp_sdk.reports import dynamic as dyn

needs_tex = pytest.mark.skipif(shutil.which("pdflatex") is None, reason="no LaTeX installed")


def test_staircase_efficiency_exact():
    t = np.arange(0.0, 40.0, 0.5)
    ref = np.where(t < 20, 4.0, 2.0)
    assert metrics.staircase_energy_efficiency(ref, t, [0, 20], [4.0, 2.0]) == pytest.approx(1.0)
    half = metrics.staircase_energy_efficiency(0.5 * ref, t, [0, 20], [4.0, 2.0])
    assert half == pytest.approx(0.5)
    # Uneven spacing is weighted by time, not by sample count.
    t2 = np.array([0.0, 1.0, 10.0, 20.0, 30.0])
    p2 = np.array([4.0, 4.0, 4.0, 2.0, 2.0])
    assert metrics.staircase_energy_efficiency(p2, t2, [0, 20], [4.0, 2.0]) == pytest.approx(
        (4 * 20 + 2 * 10) / (4 * 20 + 2 * 10)
    )
    with pytest.raises(ValueError):
        metrics.staircase_energy_efficiency(p2, t2, [0, 20], [4.0])
    with pytest.raises(ValueError):
        metrics.staircase_energy_efficiency(p2, t2, [20, 0], [4.0, 2.0])


def test_static_session_has_no_dynamic_part():
    session, curves, runs = load_from_directory(dyn_bench())
    assert dyn.analyse_session(session, curves, runs) == []


def dyn_bench():
    from dynamic_session import BENCH

    return BENCH


def test_groups_calibration_and_metrics():
    session, curves, runs = build()
    (g,) = dyn.analyse_session(session, curves, runs)
    assert g.block == "dyn"
    assert [pl.start_s for pl in g.plateaus] == [0.0, 20.0, 40.0, 60.0]
    assert [c.p_ref for c in g.calibration] == pytest.approx(
        [LEVEL_P["l100"], LEVEL_P["l060"], LEVEL_P["l030"], LEVEL_P["l100"]], abs=0.01
    )
    assert not any(c.differs for c in g.calibration)
    assert len(g.entries) == 15
    assert all(e.result is not None for e in g.entries)
    r = g.entries[0].result
    assert 0.9 < r.eta_dyn < 1.0
    assert r.n_evaluated == 4 and r.hit_ratio == 1.0
    assert r.plateaus[0].reacq_s is None
    assert all(p.reacq_s is not None and p.reacq_s < 15 for p in r.plateaus[1:])


def test_drifted_calibration_is_flagged_and_averaged():
    session, curves, runs = build(drift=True)
    (g,) = dyn.analyse_session(session, curves, runs)
    assert all(c.differs and c.basis == "mean" for c in g.calibration)
    assert g.calibration[0].p_ref == pytest.approx(6.0 * 1.06, abs=0.01)


def test_missing_after_sweep_uses_before_only():
    session, curves, runs = build(drop_after=True)
    (g,) = dyn.analyse_session(session, curves, runs)
    assert all(c.basis == "before" and not c.differs for c in g.calibration)


def test_short_run_is_graded_on_reached_plateaus_only():
    session, curves, runs = build(short_run=True)
    # A short run, not an aborted one: aborted runs are not graded at all.
    runs = {k: replace(r, aborted=False) for k, r in runs.items()}
    (g,) = dyn.analyse_session(session, curves, runs)
    short = [e.result for e in g.entries if e.result.plateaus[-1].status == "no data"]
    assert len(short) == 1
    assert [p.status for p in short[0].plateaus] == ["ok", "ok", "no data", "no data"]
    assert short[0].eta_dyn is not None


def test_unusable_runs_get_a_reason():
    from dataclasses import replace

    session, curves, runs = build()
    results = dict(session.results)
    first_run = next(k for k, v in results.items() if v.get("run_id"))
    del runs[results[first_run]["run_id"]]
    second = next(k for k, v in results.items() if v.get("run_id") and k != first_run)
    del runs[results[second]["run_id"]]
    results[second] = {"status": "failed"}
    session = replace(session, results=results)
    (g,) = dyn.analyse_session(session, curves, runs)
    reasons = {e.item_id: e.reason for e in g.entries if e.result is None}
    assert reasons[first_run] == "run record not found"
    assert reasons[second] == "run failed"


def test_dynamic_ids_split_runs_and_curves():
    session, curves, runs = build()
    run_ids, curve_ids = dyn.dynamic_ids(session)
    assert len(run_ids) == 15 and len(curve_ids) == 6
    assert run_ids <= set(runs) and curve_ids <= set(curves)


@needs_tex
def test_build_pdf_with_dynamic_section(tmp_path):
    session, curves, runs = build(drift=True, short_run=True)
    tex = tmp_path / "tex"
    pdf = build_session_report(session, curves, runs, tmp_path / "r.pdf", keep_tex_dir=tex)
    assert pdf.read_bytes().startswith(b"%PDF")
    assert (tex / "frag" / "dynamic.tex").is_file()
    assert (tex / "fig" / "dyn1_power1.pdf").is_file()
    assert (tex / "fig" / "dyn1_power2.pdf").is_file()


@needs_tex
def test_static_session_build_has_no_dynamic_files(tmp_path):
    pdf = build_session_report(
        *load_from_directory(dyn_bench()), tmp_path / "r.pdf", keep_tex_dir=tmp_path / "tex"
    )
    assert pdf.is_file()
    assert not (tmp_path / "tex" / "frag" / "dynamic.tex").exists()


def _run_of(power, dt=0.1, algo="P&O", source="simulated"):
    from datetime import UTC, datetime

    from mpp_sdk.runs.record import RunRecord, RunSample

    samples = tuple(
        RunSample(t=k * dt, voltage=10.0, current=p / 10.0, duty=0.5) for k, p in enumerate(power)
    )
    return RunRecord(
        captured_at=datetime(2026, 11, 1, tzinfo=UTC),
        label="x",
        algorithm=algo,
        samples=samples,
        source=source,
    )


def _stairs(refs=(4.0, 2.0), length=10.0):
    cal = tuple(dyn.Calibration(i + 1, r, r, r, False) for i, r in enumerate(refs))
    pl = tuple(dyn.Plateau(i + 1, i * length, length, 0.0, 1.0, None) for i in range(len(refs)))
    return pl, cal


def test_hardware_step_is_earlier_than_planned():
    pl, cal = _stairs()
    t = np.arange(0, 20, 0.1)
    # The light drops at 9 s, one lead time before the planned 10 s.
    p = np.where(t < 8.95, 4.0, 2.0)
    r = dyn.analyse_run("r", "i", _run_of(p, source="hardware"), pl, cal)
    assert [x.ratio for x in r.plateaus] == pytest.approx([1.0, 1.0])
    assert dyn.run_plateaus(_run_of(p), pl) == pl


def test_exact_values_on_a_known_staircase():
    pl, cal = _stairs()
    t = np.arange(0, 20, 0.1)
    # Exactly P_ref, except 3 s after the step down the power is too high (above is allowed).
    p = np.where(t < 10, 4.0, 2.0)
    p = np.where((t >= 10) & (t < 13), 3.5, p)
    r = dyn.analyse_run("r", "i", _run_of(p), pl, cal)
    assert r.plateaus[1].reacq_s == pytest.approx(0.0, abs=0.11)
    assert r.plateaus[0].hit and r.plateaus[1].hit
    assert r.plateaus[0].e_loss_j == pytest.approx(0.0, abs=1e-9)
    assert r.eta_dyn > 1.0 and r.above_reference  # not clipped
    assert r.eta_dyn == pytest.approx((4 * 10 + 2 * 7 + 3.5 * 3) / (4 * 10 + 2 * 10), rel=0.02)


def test_hit_threshold_is_five_percent_of_plateau_reference():
    pl, cal = _stairs()
    t = np.arange(0, 20, 0.1)
    inside = np.where(t < 10, 4.0 * 0.96, 2.0 * 1.04)
    outside = np.where(t < 10, 4.0 * 0.93, 2.0 * 0.93)
    a = dyn.analyse_run("r", "i", _run_of(inside), pl, cal)
    b = dyn.analyse_run("r", "i", _run_of(outside), pl, cal)
    assert [p.hit for p in a.plateaus] == [True, True]
    assert [p.hit for p in b.plateaus] == [False, False]
    # A hit uses the reference of its own plateau, not the first one.
    swapped = np.where(t < 10, 2.0, 4.0)
    c = dyn.analyse_run("r", "i", _run_of(swapped), pl, cal)
    assert [p.hit for p in c.plateaus] == [False, False]


def test_reacquisition_is_counted_per_transition():
    pl, cal = _stairs((6.0, 3.0, 1.0))
    t = np.arange(0, 30, 0.1)
    p = np.select([t < 10, t < 20], [6.0, 3.0], 1.0)
    p = np.where((t >= 10) & (t < 12), 6.0, p)  # slow to drop: still above 3 W is fine
    p = np.where((t >= 20) & (t < 25), 3.0, p)  # 30 to 10 never "reacquired": above is allowed
    p = np.where((t >= 20) & (t < 25), 0.5, p)  # below the band for 5 s
    r = dyn.analyse_run("r", "i", _run_of(p), pl, cal)
    assert r.plateaus[0].reacq_s is None
    assert r.plateaus[1].reacq_s == pytest.approx(0.0, abs=0.11)
    assert r.plateaus[2].reacq_s == pytest.approx(5.0, abs=0.11)


def test_staircase_integral_uses_each_plateau_level():
    pl, cal = _stairs((4.0, 1.0))
    t = np.arange(0, 20, 0.1)
    # Delivering the first level all the time: 40 + 40 over 40 + 10.
    r = dyn.analyse_run("r", "i", _run_of(np.full(t.size, 4.0)), pl, cal)
    assert r.eta_dyn == pytest.approx(80 / 50, rel=0.02)


def test_edge_cases_without_a_grade():
    pl, cal = _stairs()
    assert dyn.analyse_run("r", "i", _run_of([]), pl, cal) == "no samples"
    nan = _run_of([4.0, float("nan"), 4.0])
    assert dyn.analyse_run("r", "i", nan, pl, cal) == "NaN samples"
    nocal = tuple(dyn.Calibration(i + 1, None, None, None, False) for i in range(2))
    assert dyn.analyse_run("r", "i", _run_of([4.0] * 50), pl, nocal) == "no calibration sweep"


def test_plateau_without_calibration_is_not_graded():
    pl, _ = _stairs()
    cal = (dyn.Calibration(1, 4.0, 4.0, 4.0, False), dyn.Calibration(2, None, None, None, False))
    t = np.arange(0, 20, 0.1)
    r = dyn.analyse_run("r", "i", _run_of(np.where(t < 10, 4.0, 2.0)), pl, cal)
    assert [p.status for p in r.plateaus] == ["ok", "no reference"]
    assert r.eta_dyn is None and "no calibration" in r.eta_note


def test_aggregate_mean_and_spread():
    pl, cal = _stairs()
    t = np.arange(0, 20, 0.1)
    rows = [
        dyn.analyse_run("a", "i", _run_of(np.where(t < 10, 4.0, 2.0) * f), pl, cal)
        for f in (1.0, 0.9)
    ]
    agg = dyn.aggregate("P&O", rows, 2)
    assert agg.eta_dyn.mean == pytest.approx(0.95, rel=0.01)
    assert agg.eta_dyn.std == pytest.approx(0.0707, rel=0.02)
    assert agg.hits == 2 and agg.n_evaluated == 4


def test_recorded_lamp_commands_set_the_steps():
    pl, _ = _stairs()
    run = replace(
        _run_of(np.ones(5), source="hardware"),
        settings={"lamp_commands": [{"t": 10.2, "alpha_deg": 90.0}]},
    )

    assert [p.start_s for p in dyn.run_plateaus(run, pl)] == [0.0, 10.2]
    assert dyn.run_plateaus(replace(run, settings={}), pl)[1].start_s == 9.0


@pytest.mark.parametrize("change", ["aborted", "dropout"])
def test_aborted_and_faulty_runs_are_not_graded(change):
    session, curves, runs = build()
    (g,) = dyn.analyse_session(session, curves, runs)
    bad = g.entries[0]
    run = runs[bad.run_id]
    if change == "aborted":
        runs[bad.run_id] = replace(run, aborted=True, samples=run.samples[:120])
        reason = "stopped early, after 12 s"
    else:
        cut = tuple(replace(s, current=0.0) if 6 <= s.t < 8 else s for s in run.samples)
        runs[bad.run_id] = replace(run, samples=cut)
        reason = "dropout at 6 s"
    (g,) = dyn.analyse_session(session, curves, runs)
    entry = next(e for e in g.entries if e.run_id == bad.run_id)
    assert entry.result is None and reason in entry.reason
    assert bad.run_id not in g.run_records


@pytest.mark.parametrize("rising", [True, False])
def test_a_calibration_that_rises_or_drops_is_flagged(rising):
    session, curves, runs = build(drift=True)
    if not rising:
        for cid in [c for c in curves if "-after-" in c]:
            other = cid.replace("-after-", "-before-")
            curves[cid], curves[other] = curves[other], curves[cid]
    (g,) = dyn.analyse_session(session, curves, runs)
    assert all((c.p_after > c.p_before) is rising for c in g.calibration)
    assert all(c.differs for c in g.calibration)
