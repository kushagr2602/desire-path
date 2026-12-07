"""Build a trail from YOUR machine: browser history, file history, shell history, calendar.

    dora collect                                  # last 7 days, macOS or Windows
    dora collect --days 14 --ics ~/Downloads/calendar.ics

Writes one file on this machine and sends nothing. Look it over, then run dora.
Secrets in commands and URLs are redacted before writing.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from desirepath import collectors
from desirepath.home import ROOT, SETTINGS, load_settings
from desirepath.trail import is_secret
from desirepath.redact import redact_text, redact_url

OUT = ROOT / "data" / "trail.real.json"
LOCK = threading.RLock()   # one change to the trail at a time
SKIP_EXT = {".app", ".dmg", ".pkg", ".ds_store", ".tmp", ".part", ".crdownload", ".lnk"}


def local(dt: datetime) -> str:
    """Aware -> local naive ISO (the trail uses local wall-clock time)."""
    if dt.tzinfo is not None:
        dt = dt.astimezone().replace(tzinfo=None)
    return dt.isoformat(timespec="minutes")


# ------------------------------------------------------------------ file history: Mac
def mac_file_history(days: int, limit: int = 600) -> list[dict]:
    home = Path.home()
    roots = [home / "Documents", home / "Desktop", home / "Downloads"]
    roots += [Path(p) for p in glob.glob(str(home / "Library/CloudStorage/*"))]   # OneDrive, SharePoint, iCloud, GDrive
    roots = [r for r in roots if r.exists()]
    query = f"kMDItemLastUsedDate >= $time.today(-{days})"
    pat = re.compile(r"^(.*?)\s+kMDItemLastUsedDate = (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d [+-]\d{4})")
    events, seen = [], set()
    for root in roots:
        try:
            out = subprocess.run(["/usr/bin/mdfind", "-onlyin", str(root), "-attr", "kMDItemLastUsedDate", query],
                                 stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60).stdout
        except (OSError, subprocess.TimeoutExpired):
            continue
        for line in out.splitlines():
            m = pat.match(line)
            if not m or m.group(1) in seen:
                continue
            path = m.group(1)
            p = Path(path)
            if not p.is_file() or p.suffix.lower() in SKIP_EXT or any(part.startswith(".") for part in p.parts):
                continue
            seen.add(path)
            ts = datetime.strptime(m.group(2), "%Y-%m-%d %H:%M:%S %z")
            site = sharepoint_site_from_path(path) or root.name
            events.append({"ts": local(ts), "kind": "open", "text": p.name, "site": site, "path": path})
    return sorted(events, key=lambda e: e["ts"], reverse=True)[:limit]


def sharepoint_site_from_path(path: str) -> str:
    """~/Library/CloudStorage/OneDrive-SharedLibraries-Acme/Site - Library/... -> 'Site - Library'"""
    m = re.search(r"CloudStorage/OneDrive-SharedLibraries-[^/]+/([^/]+)", path)
    return m.group(1) if m else ""


# ------------------------------------------------------------- file history: Windows
def windows_file_history(days: int) -> list[dict]:
    events = []
    since = datetime.now() - timedelta(days=days)
    try:
        import winreg  # noqa: only on Windows
        for app in ("Word", "Excel", "PowerPoint"):
            base = rf"Software\Microsoft\Office\16.0\{app}\User MRU"
            try:
                mru = winreg.OpenKey(winreg.HKEY_CURRENT_USER, base)
            except OSError:
                continue
            for i in range(winreg.QueryInfoKey(mru)[0]):
                try:
                    files = winreg.OpenKey(mru, winreg.EnumKey(mru, i) + r"\File MRU")
                except OSError:
                    continue
                for j in range(winreg.QueryInfoKey(files)[1]):
                    _, val, _ = winreg.EnumValue(files, j)
                    m = re.search(r"\[T([0-9A-F]+)\].*\*(.+)$", str(val))
                    if not m:
                        continue
                    ts = datetime(1601, 1, 1, tzinfo=timezone.utc) + timedelta(microseconds=int(m.group(1), 16) // 10)
                    target = m.group(2)
                    if ts.astimezone().replace(tzinfo=None) < since:
                        continue
                    name = target.replace("\\", "/").rsplit("/", 1)[-1]
                    ev = {"ts": local(ts), "kind": "open", "text": name, "site": f"Office {app}", "path": target}
                    if target.startswith("http"):
                        ev["url"] = target
                        ev["site"] = collectors.sharepoint_site(target) or urlparse(target).hostname
                    events.append(ev)
    except ImportError:
        pass
    recent = Path(os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Recent"))
    if recent.exists():
        seen = {e["path"].lower() for e in events}
        for lnk in recent.glob("*.lnk"):
            ts = datetime.fromtimestamp(lnk.stat().st_mtime)
            if ts < since:
                continue
            # Windows names the shortcut "report.lnk"; the real path (with extension) is inside it
            target = lnk_target(lnk)
            if target is None:
                continue  # folders, Control Panel items, apps: not documents, only noise for ranking
            if target.suffix.lower() in SKIP_EXT or str(target).lower() in seen:
                continue  # already in the Office list, which has better timestamps
            seen.add(str(target).lower())
            events.append({"ts": local(ts), "kind": "open", "text": target.name,
                           "site": target.parent.name or "Recent", "path": str(target)})
    return events


_LNK_PATH = re.compile(r"(?i)(?:[a-z]:\\|\\\\)[^\x00-\x1f<>\"|?*]*\.[a-z0-9]{1,5}(?![a-z0-9])")


def lnk_target(lnk: Path) -> Path | None:
    """Target of a Windows .lnk shortcut: the first absolute path stored in it (UTF-16 or ANSI).
    Folders (no extension) are skipped, so only files come back."""
    try:
        raw = lnk.read_bytes()
    except OSError:
        return None
    for text in (raw.decode("utf-16-le", errors="ignore"), raw[1:].decode("utf-16-le", errors="ignore"),
                 raw.decode("latin-1")):
        if m := _LNK_PATH.search(text):
            return Path(m.group(0))
    return None


# ---------------------------------------------------------------------- calendar
def parse_ics(path: str, days: int) -> list[dict]:
    return parse_ics_text(Path(path).expanduser().read_text(encoding="utf-8", errors="replace"), days)


def read_feed(url: str) -> str:
    """The text of a private iCal feed. Errors are written for the person who pasted the link and never
    contain it: the link is a secret."""
    import urllib.error
    import urllib.request

    url = re.sub(r"^webcal://", "https://", url.strip(), flags=re.I)
    if urlparse(url).scheme != "https" or not urlparse(url).hostname:
        raise ValueError("That is not a calendar link. It should start with https:// or webcal://")
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "desirepath-collect"})
        with urllib.request.urlopen(req, timeout=30) as r:
            text = r.read(20_000_000).decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        raise ValueError(f"The calendar refused this link (error {e.code}). Copy it again, and check that you "
                         "took the secret or ICS link.") from None
    except Exception:
        raise ValueError("Could not reach the calendar. Check your internet connection and the link.") from None
    if "BEGIN:VCALENDAR" not in text[:2000]:
        raise ValueError("That link opens a web page, not a calendar. Copy the secret or ICS link instead.")
    return text


def fetch_ics(url: str, days: int) -> list[dict]:
    """A calendar's private iCal feed: Google Calendar ("Secret address in iCal format"),
    Outlook.com / Microsoft 365 ("Publish a calendar" -> ICS link), iCloud (public calendar link),
    or any CalDAV server that publishes .ics. Read-only, no OAuth app needed."""
    try:
        events = parse_ics_text(read_feed(url), days)
    except ValueError as e:
        print(f"  calendar: skipped. {e}")
        return []
    print(f"  calendar {urlparse(url.strip()).hostname}: {len(events)} meetings")
    return events


def save_private(path: Path, text: str) -> None:
    """Only this account can read it (no effect on Windows). Replaced in one step, so a crash can't empty it."""
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")   # Dora and an AI app can both be open
    tmp.unlink(missing_ok=True)
    tmp.touch(mode=0o600)
    tmp.write_text(text, encoding="utf-8")  # Windows defaults to cp1252 and crashes on emoji / CJK titles
    tmp.replace(path)


def save_setting(name: str, value: str) -> None:
    """Set one line in the settings file, or remove it if value is empty. The rest stays as it is."""
    lines = SETTINGS.read_text(encoding="utf-8").splitlines() if SETTINGS.exists() else []
    lines = [x for x in lines if x.split("=")[0].strip() != name]
    if value:
        lines.append(f"{name}='{value}'")
    save_private(SETTINGS, "\n".join(lines) + "\n")


def connect_calendar(url: str, trail_file: str) -> int:
    """Add a feed (or, with an empty url, remove all of them), remember it, and put its meetings in the trail
    right away. Returns the number of meetings in the trail."""
    url = url.strip().replace(",", "%2C")
    if re.search(r"[\s'\"]", url):
        raise ValueError("That is not a calendar link. It should be one line with no spaces.")
    path = Path(trail_file)
    events = json.loads(path.read_text(encoding="utf-8"))
    first = min((datetime.fromisoformat(e["ts"]) for e in events), default=datetime.now())
    days = max(7, (datetime.now() - first).days + 1)
    old = [u.strip() for u in ics_urls([])]
    urls = list(dict.fromkeys(old + [url])) if url else []
    meetings = [m for u in urls for m in parse_ics_text(read_feed(u), days)]
    for m in meetings:
        m["text"] = redact_text(m["text"])
    with LOCK:   # read again: the trail may have grown while the calendar was loading
        events = [e for e in json.loads(path.read_text(encoding="utf-8")) if e["kind"] != "meeting"] + meetings
        save_private(path, json.dumps(sorted(events, key=lambda e: e["ts"]), indent=1, ensure_ascii=False))
        save_setting("DESIREPATH_ICS_URLS", ",".join(urls))
    os.environ["DESIREPATH_ICS_URLS"] = ",".join(urls)
    return len(meetings)


def ics_urls(cli: list[str]) -> list[str]:
    """--ics-url flags plus DESIREPATH_ICS_URLS from the settings file (comma separated), so the secret
    link doesn't land in shell history."""
    env = [u for u in os.getenv("DESIREPATH_ICS_URLS", "").split(",") if u.strip()]
    return cli + env


def zone_of(key: str) -> ZoneInfo | None:
    """DTSTART;TZID=America/Los_Angeles -> that zone. None (this laptop's time) if there is none or it is unknown."""
    m = re.search(r'TZID="?([^";:]+)', key)
    try:
        return ZoneInfo(m.group(1)) if m else None
    except (ValueError, OSError, ZoneInfoNotFoundError):
        return None


def parse_ics_text(raw: str, days: int) -> list[dict]:
    raw = re.sub(r"\r?\n[ \t]", "", raw)  # unfold lines
    now = datetime.now().astimezone()
    here = lambda dt, zone: dt.replace(tzinfo=zone).astimezone().replace(tzinfo=None) if zone else dt
    found, replaced, events, seen = [], set(), [], set()
    for block in raw.split("BEGIN:VEVENT")[1:]:
        f, keys = {}, {}
        exdates: list[str] = []
        for line in block.split("END:VEVENT")[0].splitlines():
            k, _, v = line.partition(":")
            name = k.split(";")[0]
            if name == "EXDATE":
                exdates += v.split(",")
            f[name], keys[name] = v.strip(), k
        zone = zone_of(keys.get("DTSTART", ""))
        if "RECURRENCE-ID" in f:  # one meeting of a series was moved or cancelled: drop it at its old time
            z = zone_of(keys["RECURRENCE-ID"])
            if was := to_dt(f["RECURRENCE-ID"], z):
                replaced.add((f.get("UID"), here(was, z)))
        if f.get("STATUS", "").upper() != "CANCELLED":
            found.append((f, keys, zone, {to_dt(x, zone) for x in exdates}))
    for f, keys, zone, exdates in found:
        start, end = to_dt(f.get("DTSTART", ""), zone), to_dt(f.get("DTEND", ""), zone_of(keys.get("DTEND", "")))
        if not start:
            continue
        begin = here(start, zone)
        length = here(end, zone_of(keys["DTEND"])) - begin if end else timedelta(minutes=30)
        title = f.get("SUMMARY", "").replace("\\,", ",").replace("\\n", " ")
        wall = now.astimezone(zone).replace(tzinfo=None)   # repeats follow the clock where the meeting was set up
        for x in occurrences(start, f.get("RRULE", ""), wall - timedelta(days=days), wall + timedelta(days=1), zone):
            s = here(x, zone)
            if x in exdates or (s, title) in seen or ("RECURRENCE-ID" not in f and (f.get("UID"), s) in replaced):
                continue
            seen.add((s, title))
            events.append({"ts": local(s), "end": local(s + length),
                           "kind": "meeting", "text": title, "site": "calendar"})
    return events


def occurrences(start: datetime, rrule: str, since: datetime, until: datetime,
                zone: ZoneInfo | None = None) -> list[datetime]:
    """Start times inside [since, until]. Expands the common repeats (DAILY / WEEKLY with
    INTERVAL, BYDAY, UNTIL, COUNT) so a weekly sync set up months ago still shows up."""
    if not rrule:
        return [start] if since <= start <= until else []
    r = dict(p.split("=", 1) for p in rrule.split(";") if "=" in p)
    freq = r.get("FREQ", "").upper()
    if freq not in ("DAILY", "WEEKLY"):
        return [start] if since <= start <= until else []
    step = max(1, int(r.get("INTERVAL", "1") or 1))
    end = min(until, to_dt(r["UNTIL"], zone) or until) if "UNTIL" in r else until
    count = int(r["COUNT"]) if r.get("COUNT", "").isdigit() else None
    wd = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]
    bydays = {wd.index(d[-2:]) for d in r.get("BYDAY", "").split(",") if d[-2:] in wd} or {start.weekday()}
    out, n, day = [], 0, start
    while day <= end and (count is None or n < count):
        if freq == "DAILY":
            hit, nxt = True, day + timedelta(days=step)
        else:  # WEEKLY: walk day by day, only in every <step>-th week
            week = (day.date() - (start.date() - timedelta(days=start.weekday()))).days // 7
            hit = day.weekday() in bydays and week % step == 0
            nxt = day + timedelta(days=1)
        if hit:
            n += 1
            if day >= since:
                out.append(day)
        day = nxt
    return out


def to_dt(v: str, zone: ZoneInfo | None = None) -> datetime | None:
    """Clock time in `zone`, or on this laptop if there is none."""
    m = re.match(r"(\d{8})T(\d{6})(Z?)", v)
    if not m:
        return None  # all-day events are skipped
    dt = datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")
    return dt.replace(tzinfo=timezone.utc).astimezone(zone).replace(tzinfo=None) if m.group(3) else dt


def windows_calendar(days: int) -> list[dict]:
    """Outlook desktop calendar via COM. Needs: pip install pywin32 (Windows only). Owner: Hemant."""
    try:
        import win32com.client  # type: ignore
    except ImportError:
        return []
    start, end = datetime.now() - timedelta(days=days), datetime.now() + timedelta(days=1)
    try:
        ns = win32com.client.Dispatch("Outlook.Application").GetNamespace("MAPI")
        items = ns.GetDefaultFolder(9).Items          # 9 = olFolderCalendar
        items.IncludeRecurrences = True
        items.Sort("[Start]")
        fmt = "%m/%d/%Y %H:%M"
        items = items.Restrict(f"[Start] >= '{start.strftime(fmt)}' AND [Start] <= '{end.strftime(fmt)}'")
    except Exception as e:  # Outlook not installed / not running / blocked by policy
        print(f"  outlook calendar: skipped ({e})", file=sys.stderr)
        return []
    events = []
    for it in items:
        try:
            s_, e_ = it.Start, it.End
            events.append({"ts": f"{s_.year:04d}-{s_.month:02d}-{s_.day:02d}T{s_.hour:02d}:{s_.minute:02d}",
                           "end": f"{e_.year:04d}-{e_.month:02d}-{e_.day:02d}T{e_.hour:02d}:{e_.minute:02d}",
                           "kind": "meeting", "text": str(it.Subject), "site": "calendar"})
        except Exception:
            continue
    return events


def mac_calendar(days: int) -> list[dict]:
    """Best effort via icalBuddy (brew install ical-buddy)."""
    if not shutil.which("icalBuddy"):
        return []
    out = subprocess.run(["icalBuddy", "-nc", "-nrd", "-b", "", "-df", "%Y-%m-%d", "-tf", "%H:%M",
                          "-iep", "title,datetime", "-po", "datetime,title", "-ps", "| | |",
                          f"eventsFrom:today-{days}", "to:today+1"],
                         stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60).stdout
    events = []
    for line in out.splitlines():
        m = re.search(r"(\d{4}-\d\d-\d\d) at (\d\d:\d\d) - (\d\d:\d\d)\s*\|\s*(.+)", line)
        if m:
            d, a, b, title = m.groups()
            events.append({"ts": f"{d}T{a}", "end": f"{d}T{b}", "kind": "meeting", "text": title.strip(),
                           "site": "calendar"})
    return events


# ------------------------------------------------------------ browser + shell
def browser_and_shell(days: int, wanted=lambda e: True) -> tuple[list[dict], list]:
    evs, reports = collectors.collect(days=days)
    out = []
    for e in filter(wanted, evs):
        text = redact_text(e.text)
        ev = {"ts": local(e.ts), "kind": e.kind, "text": text,
              "site": e.site or (urlparse(e.url).hostname or "" if e.url else "")}
        if e.kind == "visit":
            ev["url"] = redact_url(e.url)
            ev["path"] = ev["url"]
        if e.kind == "search":
            ev["site"] = e.site or (urlparse(e.url).hostname or "")
        out.append(ev)
    return out, reports


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--ics", action="append", default=[], help="calendar export (.ics); repeatable")
    ap.add_argument("--ics-url", action="append", default=[],
                    help="private iCal feed URL (Google Calendar secret address, Outlook.com, iCloud); "
                         "repeatable. Prefer DESIREPATH_ICS_URLS in the settings file to keep it out of shell history")
    ap.add_argument("--calendar", choices=["auto", "feed", "local", "none"], default=None,
                    help="feed = only iCal feeds (Google Calendar etc.), local = Outlook / macOS Calendar, "
                         "none = no calendar. Default (auto, or DESIREPATH_CALENDAR in the settings file): feeds if any "
                         "are configured, otherwise the local calendar app")
    ap.add_argument("--out", default=str(OUT))
    a = ap.parse_args()
    load_settings()

    system = platform.system()
    urls = ics_urls(a.ics_url)
    mode = a.calendar or os.getenv("DESIREPATH_CALENDAR", "auto").strip().lower() or "auto"
    if mode == "auto":
        mode = "feed" if (urls or a.ics) else "local"
    events, reports = browser_and_shell(a.days)
    counts = {"browser+shell": len(events)}
    cal: list[dict] = []
    if system == "Darwin":
        files = mac_file_history(a.days)
        if mode == "local":
            cal = mac_calendar(a.days)
    elif system == "Windows":
        files = windows_file_history(a.days)
        if mode == "local":
            cal = windows_calendar(a.days)
    else:
        files = []
    if mode == "feed":
        if not (urls or a.ics):
            print("  calendar: not connected. Open Dora and choose Connect your calendar.")
        for ics in a.ics:
            cal += parse_ics(ics, a.days)
        for url in urls:
            cal += fetch_ics(url, a.days)
    print(f"  calendar source: {'Google/iCal feed' if mode == 'feed' else 'local app' if mode == 'local' else 'none'}")
    for e in cal:
        e["text"] = redact_text(e["text"])
    events += files + cal
    secret = [e for e in events if is_secret(e.get("path"))]
    events = [e for e in events if not is_secret(e.get("path"))]
    files = [e for e in files if not is_secret(e.get("path"))]
    counts.update({"files opened": len(files), "meetings": len(cal)})
    if secret:
        print(f"  left out {len(secret)} secrets file(s) (.env, keys, credentials)")

    if not events:
        raise SystemExit("Found nothing to collect, so no trail was written. Try more days: dora collect --days 30")
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    from desirepath import log
    with LOCK:
        if Path(a.out) == OUT and log.on() and OUT.exists():   # a trail that keeps going is added to, not replaced
            first = local(datetime.now() - timedelta(days=a.days))
            events = log.merge(json.loads(OUT.read_text(encoding="utf-8")), events, first if cal else None)
        save_private(Path(a.out), json.dumps(sorted(events, key=lambda e: e["ts"]), indent=1, ensure_ascii=False))
        if Path(a.out) == OUT:
            log.mark([r.name for r in reports if not r.error] + ["files"] * bool(files) + ["calendar"] * bool(cal))
    print(f"{system}: " + ", ".join(f"{v} {k}" for k, v in counts.items()))
    for r in reports:
        print(f"  {r.name}: {r.events} events" + (f"  ({r.error})" if r.error else ""))
    print(f"Your trail: {a.out}\nYou can open that file and delete any line.")


if __name__ == "__main__":
    main()
