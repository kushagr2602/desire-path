"""A trail that keeps going, checked on made-up history, no AI calls:  python tests/test_log.py"""
import contextlib
import io
import json
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from desirepath import collect, log, trail, web  # noqa: E402
from desirepath.collectors import Event, SourceReport  # noqa: E402

NOW = datetime.now(timezone.utc).replace(second=0, microsecond=0)


def ago(**k):
    return NOW - timedelta(**k)


@contextlib.contextmanager
def laptop():
    """A made-up laptop: pages in a browser, opened files and meetings that the test can change."""
    class L:
        pages, files, meetings, broken = [], [], [], False
    names = ("OUT", "SETTINGS", "mac_file_history", "windows_file_history")
    old = {n: getattr(collect, n) for n in names}, collect.collectors.collect, log.calendar, log.platform.system
    with tempfile.TemporaryDirectory() as d:
        collect.OUT, collect.SETTINGS = Path(d) / "trail.json", Path(d) / "settings.txt"
        collect.mac_file_history = lambda days: [dict(f) for f in L.files]
        log.platform.system = lambda: "Darwin"
        collect.collectors.collect = lambda days: (
            [] if L.broken else [Event(t, "chrome", "visit", n, "https://docs.x.io/" + n) for t, n in L.pages],
            [SourceReport("chrome", "", error="no permission" if L.broken else "")])
        log.calendar = lambda days: [dict(m) for m in L.meetings] or None
        L.texts = lambda: [e["text"] for e in json.loads(collect.OUT.read_text())]
        collect.OUT.write_text(json.dumps([{"ts": collect.local(ago(days=30)), "kind": "open", "text": "old.pdf", "site": "x", "path": "/old.pdf"}]))
        yield L
    for n, v in old[0].items():
        setattr(collect, n, v)
    collect.collectors.collect, log.calendar, log.platform.system = old[1:]


def test_nothing_is_added_without_a_yes():
    with laptop() as L:
        L.pages = [(ago(hours=1), "new")]
        assert log.setting() is None and log.catch_up() == 0 and L.texts() == ["old.pdf"]
        log.switch(False)
        assert log.catch_up() == 0 and L.texts() == ["old.pdf"]


def test_older_days_stay_and_deleted_lines_do_not_come_back():
    with laptop() as L:
        log.switch(True)
        L.pages = [(ago(days=2), "a"), (ago(hours=3), "private")]
        assert log.catch_up() == 2 and L.texts() == ["old.pdf", "a", "private"]
        assert log.catch_up() == 0                                                     # nothing twice
        collect.OUT.write_text(json.dumps([e for e in json.loads(collect.OUT.read_text()) if e["text"] != "private"]))
        log.mark(["chrome"], ago(hours=1))
        L.pages.append((ago(minutes=5), "b"))
        L.files = [{"ts": collect.local(ago(minutes=4)), "kind": "open", "text": n, "site": "x", "path": "/" + n}
                   for n in ("c.pdf", "passwords.txt")]
        assert log.catch_up() == 2 and L.texts() == ["old.pdf", "a", "b", "c.pdf"]


def test_time_while_off_stays_out():
    with laptop() as L:
        log.switch(True)
        log.switch(False)
        L.pages = [(ago(hours=2), "while off")]
        log.switch(True)
        L.pages.append((NOW + timedelta(minutes=1), "after"))
        assert log.catch_up() == 1 and L.texts() == ["old.pdf", "after"]


def test_a_source_that_fails_is_read_again_later():
    with laptop() as L:
        log.switch(True)
        log.mark(["chrome"], ago(days=1))
        L.pages, L.broken = [(ago(hours=2), "a")], True
        assert log.catch_up() == 0
        L.broken = False
        assert log.catch_up() == 1


def test_a_moved_meeting_is_not_listed_twice():
    with laptop() as L:
        log.switch(True)
        log.mark(["calendar"], ago(hours=2))
        meet = lambda **k: {"ts": collect.local(ago(**k)), "end": collect.local(ago(**k)), "kind": "meeting", "text": "Sync", "site": "calendar"}  # noqa: E731
        L.meetings = [meet(minutes=60)]
        log.catch_up()
        log.mark(["calendar"], ago(minutes=90))
        L.meetings = [meet(minutes=30)]
        log.catch_up()
        assert [e["ts"] for e in json.loads(collect.OUT.read_text()) if e["text"] == "Sync"] == [collect.local(ago(minutes=30))]


def test_collect_adds_to_a_trail_that_keeps_going():
    with laptop() as L:
        L.pages = [(ago(hours=1), "a")]
        old, sys.argv = sys.argv, ["dora collect", "--calendar", "none"]
        for keep, want in ((True, ["old.pdf", "a"]), (False, ["a"])):
            log.switch(keep)
            with contextlib.redirect_stdout(io.StringIO()):
                collect.main.__globals__["OUT"], out = collect.OUT, collect.OUT
                sys.argv = ["dora collect", "--calendar", "none", "--out", str(out)]
                collect.main()
            assert L.texts() == want, (keep, L.texts())
        sys.argv = old


def test_a_year_is_still_fast():
    evs, t = [], datetime.now() - timedelta(days=365)
    for i in range(60_000):
        t += timedelta(minutes=8.7)
        kind = "search" if i % 17 == 0 else "visit"
        evs.append({"ts": t.isoformat(), "_t": t, "kind": kind, "text": f"topic{i % 900} page{i % 4000}", "site": "x", "path": f"https://x.io/{i % 4000}"})
    for fn in (lambda: trail.recall(evs, "topic5 page"), lambda: trail.recall(evs, "topic5 page", 365),
               lambda: trail.where_is(evs, "topic5"), lambda: trail.desire_paths(evs)):
        t0 = time.time()
        fn()
        print(f"  {time.time() - t0:.1f}s")
        assert time.time() - t0 < 15
    shown = web.on_map(evs, [10])
    assert 10 in shown and len({evs[i]["_t"].date() for i in shown}) <= 8


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("PASS", name[5:].replace("_", " "))
