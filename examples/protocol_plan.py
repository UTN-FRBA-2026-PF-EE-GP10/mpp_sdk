"""Print the plan of the two-panel-static protocol: counts, time, first items."""

from mpp_sdk.sessions import get_protocol, plan_session


def main() -> None:
    plan = plan_session(get_protocol("two-panel-static"), seed=1)
    print(f"counts: {plan.counts()}")
    print(f"estimated time: {plan.total_estimated_seconds / 3600:.1f} h")
    print(f"{'id':<18}{'kind':<10}{'name':<20}{'algorithm':<12}{'D0':<6}{'est s'}")
    for i in plan.items[:12]:
        d0 = "" if i.initial_duty is None else f"{i.initial_duty:.2f}"
        print(f"{i.id:<18}{i.kind:<10}{i.name:<20}{i.algorithm or '':<12}{d0:<6}{i.est_seconds:g}")


if __name__ == "__main__":
    main()
