"""
A talent's status from the website (vtuberhq-site feature "status", Sen 2026-12-16, its docs/GROUP_TOOLS.md):
active, on a break (hiatus) or graduated / retired. Kept here only as far as the bot needs it: which people
the watcher must STOP checking. The website keeps the history and draws the banners; this side keeps one
small dict in kv STATUS_KEY = {person id (str): "hiatus" | "graduated"} (people who are active are left out).

Written by sitelink.EditApplier._talent_status (the website's edit "talent_status", do = "state").
Read by watcher.Watcher (``paused_ids``: their channels are left out of every platform check, schedule look-up
and YouTube back-fill), so a talent on a break or graduated costs no API calls. "Resume" on the website (state
"active") takes them out of the dict and the next round checks them again.
"""

from __future__ import annotations

from typing import Any, Set

# The states the website sends; the same names as vtuberhq-site talent_status.STATES. Keep both in step.
TALENT_STATES = ("active", "hiatus", "graduated")
# kv key; "site_" in front makes it one fact for the whole bot (store.SHARED_KEYS), not per Discord server
STATUS_KEY = "site_talent_status"


def states(store: Any) -> dict:
    """The whole kv dict ({} when nothing was ever set or it is the wrong shape)."""
    got = store.get(STATUS_KEY) or {}
    return got if isinstance(got, dict) else {}


def state_of(store: Any, person_id: int) -> str:
    """One person's state: "active" unless the website said otherwise."""
    s = states(store).get(str(int(person_id)))
    return s if s in TALENT_STATES else "active"


def set_state(store: Any, person_id: int, state: str) -> None:
    """Keep ``state`` for one person (called by sitelink.EditApplier._talent_status after its checks)."""
    if state not in TALENT_STATES:
        raise ValueError(state)
    got = dict(states(store))
    if state == "active":
        got.pop(str(int(person_id)), None)
    else:
        got[str(int(person_id))] = state
    store.put(STATUS_KEY, got)


def paused_ids(store: Any) -> Set[int]:
    """People the watcher must not check (on a break or graduated). Read once per check round."""
    out = set()
    for k, v in states(store).items():
        if v in ("hiatus", "graduated") and str(k).isdigit():
            out.add(int(k))
    return out
