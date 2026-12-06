"""Calendar times, checked without a network:  python tests/test_calendar.py"""
import os
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from desirepath.collect import parse_ics_text  # noqa: E402

if hasattr(time, "tzset"):
    os.environ["TZ"] = "Europe/Berlin"
    time.tzset()
    d = datetime.now() - timedelta(days=3)
    day, old = d.strftime("%Y%m%d"), (d - timedelta(days=28)).strftime("%Y%m%d")
    iso = d.strftime("%Y-%m-%d")

    def times(*events):
        ics = "BEGIN:VCALENDAR\n" + "".join("BEGIN:VEVENT\n" + e + "\nEND:VEVENT\n" for e in events)
        return [(e["ts"], e["end"][11:]) for e in parse_ics_text(ics, 7)]

    # Tokyo has no summer time and Berlin is 7 or 8 hours behind it
    behind = 9 - datetime.now().astimezone().utcoffset().seconds // 3600
    tokyo = "DTSTART;TZID=Asia/Tokyo:{}T180000\nDTEND;TZID=Asia/Tokyo:{}T190000\nSUMMARY:Sync\nUID:a"
    here = [(f"{iso}T{18 - behind:02d}:00", f"{19 - behind:02d}:00")]
    assert times(tokyo.format(day, day)) == here
    assert times(tokyo.format(old, old) + "\nRRULE:FREQ=WEEKLY") == here
    series = f"DTSTART:{old}T100000\nDTEND:{old}T110000\nRRULE:FREQ=WEEKLY\nSUMMARY:Sync\nUID:b"
    assert times(series) == [(f"{iso}T10:00", "11:00")]
    moved = f"DTSTART:{day}T150000\nDTEND:{day}T160000\nRECURRENCE-ID:{day}T100000\nSUMMARY:Sync\nUID:b"
    assert times(series, moved) == [(f"{iso}T15:00", "16:00")]
    assert times(series, moved + "\nSTATUS:CANCELLED") == []
    assert times(series + f"\nEXDATE:{day}T100000") == []
    assert times(f"DTSTART;TZID=Made Up Time:{day}T100000\nSUMMARY:x\nUID:c") == [(f"{iso}T10:00", "10:30")]
    print("PASS calendar times")
