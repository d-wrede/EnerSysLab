"""Bounded native PathSim events for known input discontinuities."""

from pathsim.events import ScheduleList


def input_events(epochs, action=None):
    """Use one native indexed list, or no event for an empty schedule.

    In PathSim 0.32.1 an exhausted list still estimates its last timestamp
    until the next detect call. Deactivate on final resolution to avoid an
    artificial minimum-sized step; native reset reactivates the list.
    No cursor, clock, localization or rollback is implemented here.
    """
    times = sorted(set(float(t) for t in epochs))
    if not times:
        return []

    def resolve(time):
        if action is not None:
            action(time)
        if len(event) == len(times):
            event.off()

    event = ScheduleList(times_evt=times, func_act=resolve)
    return [event]
