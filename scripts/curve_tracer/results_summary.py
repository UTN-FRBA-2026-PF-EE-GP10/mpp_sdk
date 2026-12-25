"""Results of a session for the screen.

The numbers and the sentences come from `mpp_sdk.reports.plain`, which also
writes the first page of the PDF, so the screen and the report cannot disagree.
"""

from __future__ import annotations

from collections.abc import Mapping

from mpp_sdk.curves.record import CurveRecord
from mpp_sdk.reports.plain import summarise
from mpp_sdk.runs.record import RunRecord
from mpp_sdk.sessions.record import SessionRecord


def results_summary(
    session: SessionRecord,
    curves: Mapping[str, CurveRecord],
    runs: Mapping[str, RunRecord],
) -> dict:
    """Empty `scenarios` if the session has no planned passes and no dynamic run."""
    return summarise(session, curves, runs)
