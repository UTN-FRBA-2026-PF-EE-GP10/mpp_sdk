"""The duties of the on-board AEE run match the Python class on the same readings."""

import json
from pathlib import Path

from mpp_sdk.algorithms import AntExploreExploit

RUN = next((Path(__file__).parent.parent / "data/bench/aee_on_pico_20261227").glob("*.json"))


def test_board_duties_match_python():
    run = json.loads(RUN.read_text())
    settings = run["settings"]
    tracker = AntExploreExploit(
        initial_duty=settings["initial_duty"], **settings["algorithm_params"]
    )
    assert len(run["samples"]) == 200
    for sample in run["samples"]:
        # The board sends the duty as a 16 bit count.
        assert abs(tracker.step(sample["v"], sample["i"]) - sample["d"]) < 1 / 65535
