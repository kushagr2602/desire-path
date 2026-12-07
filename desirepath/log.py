"""Keeps the trail going: adds what is new since last time, and never removes older days.

Runs only after the user said yes (dora log on), and only while Dora or the AI app it is connected to is open.
What happened in between is picked up from the browser's and the system's own history at the next start.
Never prints: inside an AI app, stdout carries the conversation with that app.
"""
import json
import os
import platform
import sys
import threading
import time
from datetime import datetime, timedelta, timezone

from dotenv import dotenv_values

from desirepath import collect

EVERY = 15 * 60          # seconds between updates
CALENDAR_EVERY = timedelta(hours=1)
LONGEST_GAP = 90         # days. Browsers forget around then too


def setting() -> str | None:
    """'1', '0', or None if the user was never asked. Read from the file each time, so `dora log off` works at once."""
    return dotenv_values(collect.SETTINGS).get("DESIREPATH_LOG")


def on() -> bool:
    return setting() == "1"


def state_file():
    return collect.OUT.with_name("logged.json")


def state() -> dict[str, str]:
    """source -> up to when it was read. "*" stands for every source that is not listed."""
    try:
        return json.loads(state_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def mark(sources, now: datetime | None = None) -> None:
    """Remember up to when each source was read. A source that could not be read keeps its old time."""
    stamp = (now or datetime.now(timezone.utc)).replace(second=0, microsecond=0).isoformat()
    collect.save_private(state_file(), json.dumps(state() | {s: stamp for s in sources}, indent=1))


def switch(keep: bool) -> None:
    """What happened while logging was off stays out of the trail."""
    if keep and setting() == "0":
        mark([*state(), "*"])
    collect.save_setting("DESIREPATH_LOG", "1" if keep else "0")


def _key(e: dict) -> tuple:
    return e["ts"], e["kind"], e["text"], e.get("path")


def merge(old: list[dict], new: list[dict], meetings_from: str | None = None) -> list[dict]:
    """Everything in old plus what is new. From meetings_from on, the calendar is right and the old meetings go:
    they may have moved or been cancelled."""
    kept = [e for e in old if not (meetings_from and e["kind"] == "meeting" and e["ts"] >= meetings_from)]
    seen = {_key(e) for e in kept}
    for e in new:
        if _key(e) not in seen:
            seen.add(_key(e))
            kept.append(e)
    return sorted(kept, key=lambda e: e["ts"])


def catch_up() -> int:
    """Add what happened since each source was last read. Returns how many lines were added. Only newer things are
    added, so a line the user deleted stays deleted."""
    if not on() or not collect.OUT.exists():
        return 0
    now = datetime.now(timezone.utc)
    trail = json.loads(collect.OUT.read_text(encoding="utf-8"))
    feeds = dotenv_values(collect.SETTINGS).get("DESIREPATH_ICS_URLS")
    times = {k: datetime.fromisoformat(v) for k, v in state().items()}
    newest = max((e["ts"] for e in trail if e["kind"] != "meeting"), default=None)   # a trail from before logging
    start = datetime.fromisoformat(newest).astimezone(timezone.utc) if newest else now - timedelta(days=7)
    read = [t for s, t in times.items() if s != "calendar"] or [start]
    days = min(LONGEST_GAP, max(0, (now - min(read)).days) + 2)

    def since(source: str) -> datetime:
        return times.get(source, times.get("*", start))

    def is_new(e) -> bool:   # a search is kept once it led to a page, which can be after the last update
        return e.ts >= since(e.source) - timedelta(minutes=20 if e.kind == "search" else 0)

    def local_since(source: str) -> str:
        return collect.local(since(source))
    new, reports = collect.browser_and_shell(days, is_new)
    done = [r.name for r in reports if not r.error]
    files = {"Darwin": collect.mac_file_history, "Windows": collect.windows_file_history}.get(platform.system(), lambda d: [])(days)
    if files:
        done.append("files")
    new += [e for e in files if e["ts"] >= local_since("files")]

    meetings_from = None
    if now - since("calendar") >= CALENDAR_EVERY or "calendar" not in times:
        cal = calendar(min(LONGEST_GAP, max(0, (now - since("calendar")).days) + 2))
        if cal is not None:
            meetings_from = local_since("calendar")
            new += [e for e in cal if e["ts"] >= meetings_from]
            done.append("calendar")
    new = [e for e in new if not collect.is_secret(e.get("path"))]

    with collect.LOCK:   # read again: the file may have changed while we were collecting
        if not on() or not collect.OUT.exists() or feeds != dotenv_values(collect.SETTINGS).get("DESIREPATH_ICS_URLS"):
            return 0   # switched off, deleted, or the calendar was disconnected in the meantime
        trail = json.loads(collect.OUT.read_text(encoding="utf-8"))
        merged = merge(trail, new, meetings_from)
        if merged != trail:
            collect.save_private(collect.OUT, json.dumps(merged, indent=1, ensure_ascii=False))
        mark(done, now)
    return len(merged) - len(trail)


def calendar(days: int) -> list[dict] | None:
    """Meetings from the connected calendar, or None if there is none or it can't be reached right now."""
    settings = dotenv_values(collect.SETTINGS)
    mode = (settings.get("DESIREPATH_CALENDAR") or "auto").strip().lower()
    urls = [u for u in (settings.get("DESIREPATH_ICS_URLS") or "").split(",") if u.strip()]
    if mode == "none":
        return None
    try:
        if urls and mode != "local":
            found = [m for u in urls for m in collect.parse_ics_text(collect.read_feed(u), days)]
        elif platform.system() == "Darwin" and mode != "feed":
            found = collect.mac_calendar(days)
        else:   # Outlook on Windows would have to be started for this, so only dora collect reads it
            return None
    except Exception:
        return None
    for m in found:
        m["text"] = collect.redact_text(m["text"])
    return found or None


def start() -> None:
    """Update now and then every 15 minutes, for as long as this process runs."""
    if os.getenv("DESIREPATH_TRAIL") != str(collect.OUT):
        return   # the demo, or a trail of someone's own making

    def run():
        from desirepath import tools
        while True:
            try:
                if catch_up():
                    tools._EVS = None   # read the trail again at the next question
            except Exception as e:      # the file may be open in an editor. Try again next time
                print(f"Dora could not update the trail ({type(e).__name__}).", file=sys.stderr)
            time.sleep(EVERY)
    threading.Thread(target=run, daemon=True).start()
