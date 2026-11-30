"""Print a plan: counts, time, first items and the profile of one dynamic run.

Usage: python examples/protocol_plan.py [preset-id]   (default two-panel-full)
"""

import sys

from mpp_sdk.sessions import get_protocol, plan_session


def main() -> None:
    protocol = get_protocol(sys.argv[1] if len(sys.argv) > 1 else "two-panel-full")
    # The lamp is needed only by the dynamic scenario.
    lamp = {"alpha_deg": 60} if protocol.needs_lamp else None
    plan = plan_session(protocol, seed=1, lamp=lamp)
    print(f"counts: {plan.counts()}")
    print(f"estimated time: {plan.total_estimated_seconds / 3600:.1f} h")
    print(f"{'id':<22}{'kind':<10}{'name':<22}{'algorithm':<12}{'D0':<6}{'pass':<6}{'est s'}")
    for i in plan.items[:12]:
        d0 = "" if i.initial_duty is None else f"{i.initial_duty:.2f}"
        # Only a plan by passes has a pass number.
        pass_no = "" if i.pass_no is None else str(i.pass_no)
        print(
            f"{i.id:<22}{i.kind:<10}{i.name:<22}{i.algorithm or '':<12}{d0:<6}{pass_no:<6}"
            f"{i.est_seconds:g}"
        )
    dynamic = next((i for i in plan.items if i.lamp_profile), None)
    if dynamic is not None:
        print(f"\nlamp profile of {dynamic.id}:")
        for p in dynamic.lamp_profile:
            print(
                f"  t={p['start_s']:>4g} s  {p['duration_s']:g} s  "
                f"angle {p['alpha_deg']:6.1f} deg  power {p['power']:.2f}  {p['curve_ref']}"
            )


if __name__ == "__main__":
    main()
