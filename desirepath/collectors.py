"""Read shell + browser history into a flat list of Events.

Everything here is read-only. Browser DBs are locked while the browser runs,
so we copy them to a temp dir first and read the copy.
"""
from __future__ import annotations

import glob
import os
import re
import shutil
import sqlite3
import tempfile
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, unquote_plus, urlparse

UTC = timezone.utc


@dataclass
class Event:
    ts: datetime          # timezone-aware UTC
    source: str           # "zsh", "chrome:Default", "safari", ...
    kind: str             # "cmd" | "search" | "visit"
    text: str             # command / search query / page title
    url: str = ""
    internal: bool = False  # SharePoint / Teams / Confluence etc.
    site: str = ""          # e.g. SharePoint site name ("Validation-Hub")

    def to_dict(self) -> dict:
        return {"ts": self.ts.isoformat(), "source": self.source, "kind": self.kind,
                "text": self.text, "url": self.url, "internal": self.internal, "site": self.site}

    @classmethod
    def from_dict(cls, d: dict) -> "Event":
        return cls(datetime.fromisoformat(d["ts"]), d["source"], d["kind"], d["text"],
                   d.get("url", ""), d.get("internal", False), d.get("site", ""))


@dataclass
class SourceReport:
    name: str
    path: str
    events: int = 0
    error: str = ""


# --------------------------------------------------------------------------- shell

ZSH_EXT = re.compile(r"^: (\d+):\d+;(.*)$")


def _unmetafy(b: bytes) -> bytes:
    """zsh stores non-ASCII bytes as 0x83 followed by (byte ^ 0x20)."""
    out, i = bytearray(), 0
    while i < len(b):
        if b[i] == 0x83 and i + 1 < len(b):
            out.append(b[i + 1] ^ 0x20)
            i += 2
        else:
            out.append(b[i])
            i += 1
    return bytes(out)


def read_zsh(path: Path, since: datetime) -> tuple[list[Event], int]:
    """Returns (events, lines_without_timestamp)."""
    text = _unmetafy(path.read_bytes()).decode("utf-8", errors="replace")
    events: list[Event] = []
    cur: list | None = None
    untimed = 0
    for line in text.splitlines():
        m = ZSH_EXT.match(line)
        if m:
            if cur:
                events.append(Event(datetime.fromtimestamp(cur[0], UTC), "zsh", "cmd", cur[1]))
            cur = [int(m.group(1)), m.group(2)]
        elif cur is not None:          # continuation of a multi-line command
            cur[1] = cur[1].rstrip("\\") + "\n" + line
        elif line.strip():
            untimed += 1               # plain history format, no timestamps
    if cur:
        events.append(Event(datetime.fromtimestamp(cur[0], UTC), "zsh", "cmd", cur[1]))
    return [e for e in events if e.ts >= since], untimed


def read_bash(path: Path, since: datetime) -> tuple[list[Event], int]:
    events, ts, untimed = [], None, 0
    for line in path.read_text(errors="replace").splitlines():
        if re.fullmatch(r"#\d{9,11}", line):
            ts = datetime.fromtimestamp(int(line[1:]), UTC)
        elif line.strip():
            if ts is None:
                untimed += 1
            else:
                events.append(Event(ts, "bash", "cmd", line))
    return [e for e in events if e.ts >= since], untimed


def read_fish(path: Path, since: datetime) -> tuple[list[Event], int]:
    events, cmd = [], None
    for line in path.read_text(errors="replace").splitlines():
        if line.startswith("- cmd: "):
            cmd = line[7:].replace("\\n", "\n").replace("\\\\", "\\")
        elif line.strip().startswith("when:") and cmd is not None:
            ts = datetime.fromtimestamp(int(line.split(":", 1)[1]), UTC)
            events.append(Event(ts, "fish", "cmd", cmd))
            cmd = None
    return [e for e in events if e.ts >= since], 0


def shell_files() -> list[tuple[str, Path]]:
    home = Path.home()
    cands = [("zsh", Path(os.environ["HISTFILE"])) if os.environ.get("HISTFILE") else None,
             ("zsh", home / ".zsh_history"),
             ("bash", home / ".bash_history"),
             ("fish", home / ".local/share/fish/fish_history")]
    seen, out = set(), []
    for c in cands:
        if c and c[1].is_file() and c[1].resolve() not in seen:
            seen.add(c[1].resolve())
            out.append(c)
    return out


# ------------------------------------------------------------------------- browser

MAC = "~/Library/Application Support"
CHROMIUM_ROOTS = {
    "chrome": [f"{MAC}/Google/Chrome", "~/.config/google-chrome", "%LOCALAPPDATA%/Google/Chrome/User Data"],
    "arc": [f"{MAC}/Arc/User Data"],
    "brave": [f"{MAC}/BraveSoftware/Brave-Browser", "~/.config/BraveSoftware/Brave-Browser"],
    "edge": [f"{MAC}/Microsoft Edge", "~/.config/microsoft-edge", "%LOCALAPPDATA%/Microsoft/Edge/User Data"],
    "chromium": [f"{MAC}/Chromium", "~/.config/chromium"],
}
CHROME_EPOCH = datetime(1601, 1, 1, tzinfo=UTC)
SAFARI_EPOCH = datetime(2001, 1, 1, tzinfo=UTC)
UNIX_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def _copy_sqlite(path: Path, tmp: Path) -> Path:
    dst = tmp / f"{abs(hash(str(path)))}_{path.name}"
    shutil.copy2(path, dst)
    for suffix in ("-wal", "-shm", "-journal"):
        side = Path(str(path) + suffix)
        if side.exists():
            shutil.copy2(side, Path(str(dst) + suffix))
    return dst


def _query(path: Path, sql: str, args: tuple, tmp: Path) -> list[tuple]:
    con = sqlite3.connect(_copy_sqlite(path, tmp))
    try:
        return con.execute(sql, args).fetchall()
    finally:
        con.close()


def browser_dbs() -> list[tuple[str, str, Path]]:
    """(engine, source_name, path) for every history DB we can find."""
    out = []
    for name, roots in CHROMIUM_ROOTS.items():
        for root in roots:
            root = Path(os.path.expandvars(os.path.expanduser(root)))
            for db in sorted(glob.glob(str(root / "*" / "History"))):
                profile = Path(db).parent.name
                if profile == "Default" or profile.startswith("Profile"):
                    out.append(("chromium", f"{name}:{profile}", Path(db)))
    safari = Path.home() / "Library/Safari/History.db"
    if safari.exists():
        out.append(("safari", "safari", safari))
    for pattern in (f"{MAC}/Firefox/Profiles/*/places.sqlite", "~/.mozilla/firefox/*/places.sqlite"):
        for db in glob.glob(os.path.expanduser(pattern)):
            out.append(("firefox", f"firefox:{Path(db).parent.name.split('.')[-1]}", Path(db)))
    return out


def read_browser(engine: str, source: str, path: Path, since: datetime, tmp: Path) -> list[Event]:
    if engine == "chromium":
        floor = int((since - CHROME_EPOCH).total_seconds() * 1e6)
        rows = _query(path, "SELECT u.url, u.title, v.visit_time FROM visits v "
                            "JOIN urls u ON v.url = u.id WHERE v.visit_time > ?", (floor,), tmp)
        conv = lambda t: CHROME_EPOCH + timedelta(microseconds=t)
    elif engine == "safari":
        floor = (since - SAFARI_EPOCH).total_seconds()
        rows = _query(path, "SELECT i.url, v.title, v.visit_time FROM history_visits v "
                            "JOIN history_items i ON v.history_item = i.id WHERE v.visit_time > ?",
                      (floor,), tmp)
        conv = lambda t: SAFARI_EPOCH + timedelta(seconds=t)
    else:  # firefox
        floor = int((since - UNIX_EPOCH).total_seconds() * 1e6)
        rows = _query(path, "SELECT p.url, p.title, v.visit_date FROM moz_historyvisits v "
                            "JOIN moz_places p ON v.place_id = p.id WHERE v.visit_date > ?",
                      (floor,), tmp)
        conv = lambda t: UNIX_EPOCH + timedelta(microseconds=t)

    events = []
    for url, title, t in rows:
        ev = classify_url(url or "", title or "", conv(t), source)
        if ev:
            events.append(ev)
    return events


# --------------------------------------------------------------- URL classification

# (host regex, path prefix, query params to try)
SEARCH_ENGINES = [
    (r"(^|\.)google\.[a-z.]+$", "/search", ("q",)),
    (r"(^|\.)bing\.com$", "/search", ("q",)),
    (r"(^|\.)bing\.com$", "/work/search", ("q",)),
    (r"(^|\.)duckduckgo\.com$", "/", ("q",)),
    (r"(^|\.)search\.brave\.com$", "/search", ("q",)),
    (r"(^|\.)kagi\.com$", "/search", ("q",)),
    (r"(^|\.)ecosia\.org$", "/search", ("q",)),
    (r"(^|\.)perplexity\.ai$", "/search", ("q",)),
    (r"(^|\.)github\.com$", "/search", ("q",)),
    (r"(^|\.)stackoverflow\.com$", "/search", ("q",)),
]

# Internal / work search. These produce internal=True searches.
INTERNAL_SEARCH = [
    (r"\.sharepoint\.com$", "/_layouts/15/search.aspx", ("q", "k")),
    (r"\.sharepoint\.com$", "/_layouts/15/osssearchresults.aspx", ("k", "q")),
    (r"\.sharepoint\.com$", "/search", ("q",)),
    (r"(^|\.)office\.com$", "/search", ("q", "query")),
    (r"(^|\.)m365\.cloud\.microsoft$", "/search", ("q", "query")),
    (r"(^|\.)microsoft365\.com$", "/search", ("q", "query")),
    (r"(^|\.)atlassian\.net$", "/wiki/search", ("text",)),
    (r"confluence", "/dosearchsite.action", ("queryString",)),
]

INTERNAL_HOSTS = (r"\.sharepoint\.com$", r"(^|\.)teams\.microsoft\.com$", r"(^|\.)atlassian\.net$",
                  r"confluence", r"(^|\.)office\.com$", r"(^|\.)m365\.cloud\.microsoft$")

DOC_HOSTS = ("stackoverflow.com", "stackexchange.com", "superuser.com", "serverfault.com",
             "askubuntu.com", "github.com", "gitlab.com", "pypi.org", "npmjs.com", "dev.to",
             "medium.com", "readthedocs.io", "readthedocs.org", "learn.microsoft.com",
             "developer.apple.com", "developer.mozilla.org", "man7.org", "wiki.archlinux.org",
             "hub.docker.com", "realpython.com", "geeksforgeeks.org", "baeldung.com",
             "freecodecamp.org", "huggingface.co", "digitalocean.com", "brew.sh",
             "postgresql.org", "python.org", "nodejs.org", "kubernetes.io", "docker.com")
DOC_PATH_HINTS = ("/docs", "/documentation", "/guide", "/reference", "/manual", "/tutorial",
                  "/api/", "/howto", "/how-to", "/questions/", "/issues/", "/discussions/")
SKIP_PATH_HINTS = ("login", "signin", "sign-in", "oauth", "authorize", "logout", "/sso", "/sessions/",
                   "/session/", "callback", "/2fa", "two-factor", "/verify",
                   "password", "passwort", "/reset", "/invite", "/magic")
# password managers: never kept, even with DESIREPATH_KEEP_ALL
VAULT_HOSTS = ("1password.com", "1password.eu", "lastpass.com", "bitwarden.com", "bitwarden.eu", "dashlane.com",
               "keepersecurity.com", "nordpass.com", "proton.me", "passwords.google.com")

EXTRA_DOC_HOSTS: list[str] = []   # filled from config
EXCLUDE_HOSTS: list[str] = []


def _host_in(host: str, domains) -> bool:
    return any(host == d or host.endswith("." + d) for d in domains)


def sharepoint_site(url: str) -> str:
    """https://halvard.sharepoint.com/sites/Validation-Hub/Shared%20Documents/x -> Validation-Hub"""
    m = re.search(r"/(?:sites|teams)/([^/?#]+)", url)
    return unquote_plus(m.group(1)) if m else ""


def classify_url(url: str, title: str, ts: datetime, source: str) -> Event | None:
    try:
        p = urlparse(url)
    except ValueError:
        return None
    host = (p.hostname or "").lower()
    if not host or p.scheme not in ("http", "https") or _host_in(host, EXCLUDE_HOSTS) or _host_in(host, VAULT_HOSTS):
        return None
    if host in ("localhost", "127.0.0.1") or re.match(r"^(10|192\.168|172\.(1[6-9]|2\d|3[01]))\.", host):
        return None
    qs = parse_qs(p.query)

    for internal, table in ((True, INTERNAL_SEARCH), (False, SEARCH_ENGINES)):
        for host_re, path, params in table:
            if re.search(host_re, host) and p.path.lower().startswith(path.lower()):
                for param in params:
                    if qs.get(param) and qs[param][0].strip():
                        return Event(ts, source, "search", qs[param][0].strip()[:300], url,
                                     internal=internal, site=sharepoint_site(url))

    path = p.path.lower()
    if any(h in path for h in SKIP_PATH_HINTS):
        return None
    if any(re.search(h, host) for h in INTERNAL_HOSTS):
        return Event(ts, source, "visit", title.strip() or unquote_plus(p.path.rsplit("/", 1)[-1]),
                     url, internal=True, site=sharepoint_site(url))
    looks_like_docs = (_host_in(host, DOC_HOSTS) or _host_in(host, EXTRA_DOC_HOSTS)
                       or host.startswith(("docs.", "developer.", "devdocs."))
                       or any(h in path for h in DOC_PATH_HINTS))
    if (looks_like_docs or keep_all()) and title.strip():
        return Event(ts, source, "visit", title.strip(), url)
    return None   # everything else (YouTube, news, shopping...) is dropped unless DESIREPATH_KEEP_ALL=1


# ----------------------------------------------------------------------- top level

def keep_all() -> bool:
    """DESIREPATH_KEEP_ALL=1 in the settings file: keep every titled page and every search, personal browsing
    included (YouTube, news, shopping). Off by default so a shared demo never shows private browsing."""
    return os.getenv("DESIREPATH_KEEP_ALL", "").strip().lower() in ("1", "true", "yes")


def dedupe(events: list[Event], window_s: int = 120) -> list[Event]:
    """Collapse identical searches/visits a few seconds apart (reloads, pagination)."""
    events = sorted(events, key=lambda e: e.ts)
    last: dict[tuple, datetime] = {}
    out = []
    for e in events:
        key = (e.kind, e.text.lower(), e.url if e.kind == "visit" else "")
        prev = last.get(key)
        last[key] = e.ts
        if e.kind != "cmd" and prev and (e.ts - prev).total_seconds() < window_s:
            continue
        out.append(e)
    return out


def collect(days: int = 7, shell: bool = True, browser: bool = True) -> tuple[list[Event], list[SourceReport]]:
    since = datetime.now(UTC) - timedelta(days=days)
    events: list[Event] = []
    reports: list[SourceReport] = []
    readers = {"zsh": read_zsh, "bash": read_bash, "fish": read_fish}

    if shell:
        for kind, path in shell_files():
            r = SourceReport(kind, str(path))
            try:
                evs, untimed = readers[kind](path, since)
                events += evs
                r.events = len(evs)
                if untimed and not evs:
                    r.error = (f"{untimed} commands have no timestamps. Add `setopt EXTENDED_HISTORY` "
                               "to ~/.zshrc so future commands can be linked to your searches.")
            except OSError as e:
                r.error = str(e)
            reports.append(r)

    if browser:
        with tempfile.TemporaryDirectory() as tmp:
            for engine, name, path in browser_dbs():
                r = SourceReport(name, str(path))
                try:
                    evs = read_browser(engine, name, path, since, Path(tmp))
                    events += evs
                    r.events = len(evs)
                except PermissionError:
                    r.error = ("permission denied. Give your terminal Full Disk Access "
                               "(System Settings > Privacy & Security) to read Safari history.")
                except (sqlite3.Error, OSError) as e:
                    r.error = f"{type(e).__name__}: {e}"
                reports.append(r)

    return work_searches(dedupe(events)), reports


def work_searches(events: list[Event], window_min: int = 15) -> list[Event]:
    """Public web searches (Google, Bing...) are kept only when they led to a kept work/docs page
    about the same thing within `window_min` minutes, the same rule pages already follow (personal
    browsing is never kept). Intranet searches (SharePoint, Confluence) are always kept.
    DESIREPATH_KEEP_ALL_SEARCHES=1 turns this off."""
    from desirepath.trail import toks

    if keep_all() or os.getenv("DESIREPATH_KEEP_ALL_SEARCHES", "").strip() in ("1", "true", "yes"):
        return events
    visits = [(e.ts, toks(e.text + " " + unquote_plus(urlparse(e.url).path))) for e in events if e.kind == "visit"]
    out = []
    for e in events:
        if e.kind == "search" and not e.internal:
            q = toks(e.text)
            if not any(e.ts <= t <= e.ts + timedelta(minutes=window_min) and q & words for t, words in visits):
                continue
        out.append(e)
    return out
