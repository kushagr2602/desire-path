"""The brain: turn a trail of events into desire paths, where-is answers and context cards.

Events (data/trail.json): {ts, kind: search|visit|open|cmd|meeting, text, site, path?, url?, end?}
Pure Python, no LLM. The agent calls these through tools.py.
"""
from __future__ import annotations

import functools
import json
import os
import re
from bisect import bisect_left, bisect_right
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

from desirepath.home import ROOT
from desirepath.redact import redact_document

INTRANET = ROOT / "workspace" / "intranet"
WINDOW = timedelta(minutes=20)

STOP = set("""a an the to of in on for with and or is are was be do does did how what why when where which
who i me my we our you your it this that last week used using use from into not find file files the
""".split())
# words people use vs words in file names
SYNONYMS = {"spreadsheet": "xlsx", "sheet": "xlsx", "excel": "xlsx", "doc": "docx", "word": "docx",
            "debugging": "debug", "ids": "id", "spreadsheets": "xlsx", "docs": "docx", "plan": "plan", "jitter": "jitter", "clock": "clock",
            "deck": "pptx", "slides": "pptx", "presentation": "pptx", "powerpoint": "pptx", "csv": "csv", "log": "log"}


def stem(t: str) -> str:
    t = SYNONYMS.get(t, t)
    for suf in ("ing", "es", "s"):
        if len(t) > len(suf) + 3 and t.endswith(suf) and not t.endswith("ss"):
            return t[: -len(suf)]
    return t


@functools.lru_cache(maxsize=50_000)
def toks(s: str) -> frozenset[str]:
    s = re.sub(r"([a-z])([A-Z])", r"\1 \2", s)  # TestPlan -> Test Plan
    return frozenset(stem(w) for w in re.findall(r"[a-z0-9]+", s.lower().replace("_", " ")) if w not in STOP and len(w) > 1)


def load(path: str | None = None) -> list[dict]:
    p = Path(path or os.getenv("DESIREPATH_TRAIL") or ROOT / "data" / "trail.json")
    evs = json.loads(p.read_text(encoding="utf-8"))
    for e in evs:
        e["_t"] = datetime.fromisoformat(e["ts"])
    return sorted(evs, key=lambda e: e["_t"])


TEXT_EXT = {".txt", ".md", ".csv", ".json", ".py", ".yaml", ".yml", ".log", ".tsv", ".html"}

# files whose contents must never reach the model, even if they are in the trail:
# every hidden file, anything in a hidden folder, and names that sound like keys or passwords
SECRET_FILE = re.compile(
    r"(?i)(^|[\\/])(\.[^\\/]+|id_(rsa|dsa|ecdsa|ed25519)[^\\/]*"
    r"|[^\\/]*(credential|secret|password|passwd|passwort|kennwort|zugangsdaten|passphrase|recovery[ _-]?(code|key|phrase)"
    r"|backup[ _-]?codes?|seed[ _-]?phrase|token|apikey|api_key)[^\\/]*"
    r"|[^\\/]*\.(pem|key|p12|pfx|kdbx|keystore|jks|ovpn))$")
HIDDEN_FOLDER = re.compile(r"(^|[\\/])\.[^\\/.][^\\/]*[\\/]")


def is_secret(path: str | None) -> bool:
    if not path:
        return False
    path = path.split("?")[0].rstrip("/\\")
    return bool(SECRET_FILE.search(path) or ("://" not in path and HIDDEN_FOLDER.search(path)))


def snippet(path: str | None, n: int = 240) -> str:
    """Cheap preview used for ranking. Demo intranet extracts, or plain-text local files."""
    if not path or is_secret(path):
        return ""
    p = INTRANET / (path + ".txt")
    if p.exists():
        return p.read_text(encoding="utf-8")[:n].strip()
    lp = Path(path)
    if lp.is_absolute() and lp.suffix.lower() in TEXT_EXT and lp.is_file():
        try:
            return redact_document(lp.read_text(encoding="utf-8", errors="replace")[:4000])[:n].strip()
        except OSError:
            return ""
    return ""


def extract_text(path: str, limit: int = 4000) -> str:
    """Full text for open_document: plain text, or Word/RTF/Pages via macOS textutil."""
    lp = Path(path)
    if lp.suffix.lower() in TEXT_EXT:
        return lp.read_text(encoding="utf-8", errors="replace")[:limit]
    if lp.suffix.lower() in {".docx", ".doc", ".rtf", ".odt", ".html", ".webarchive"}:
        import subprocess
        if Path("/usr/bin/textutil").exists():   # full path: never a look-alike earlier on PATH
            out = subprocess.run(["/usr/bin/textutil", "-convert", "txt", "-noload", "-stdout", str(lp)],
                                 capture_output=True, text=True, timeout=30).stdout
            return out[:limit]
    if lp.suffix.lower() == ".pdf":
        try:
            from pypdf import PdfReader
            return "\n".join((pg.extract_text() or "") for pg in PdfReader(str(lp)).pages[:5])[:limit]
        except Exception:
            return "(PDF text extraction needs: pip install pypdf)"
    return f"(no text extractor for {lp.suffix} files; here is the path: {path})"


# words that describe *which version* you want, not *what* you want. "final" is a trap word:
# ADC_TestPlan_v3_final.docx is the superseded draft.
QUALIFIERS = {"current", "latest", "newest", "final", "recent", "up", "date", "approved", "right", "correct", "real"}
STALE = re.compile(r"(?i)\b(superseded|outdated|obsolete|deprecated|do not use|don't use|draft|old format|archived?)\b")
FRESH = re.compile(r"(?i)\b(current|approved|latest|in use)\b")
FILETYPES = {"xlsx": (".xlsx", ".xls", ".csv"), "docx": (".docx", ".doc"), "pptx": (".pptx", ".ppt"),
             "pdf": (".pdf",), "page": (".aspx",)}


def status(path: str | None) -> tuple[str, str | None]:
    """('stale', reason) | ('current', reason) | ('unknown', None), read from the file's own text."""
    text = snippet(path or "", 400)
    if m := STALE.search(text):
        line = next((l for l in text.splitlines() if m.group(0).lower() in l.lower()), m.group(0))
        return "stale", line.strip()
    if m := FRESH.search(text.splitlines()[0] if text else ""):
        return "current", text.splitlines()[0].strip()
    return "unknown", None


def version(name: str) -> int | None:
    m = re.search(r"(?i)(?:^|[_\s\-])v(\d+)(?=[_\s\-.]|$)", name)
    return int(m.group(1)) if m else None


def wanted_type(q: set[str]) -> tuple[str, ...] | None:
    return next((exts for k, exts in FILETYPES.items() if k in q), None)


def time_window(text: str, now: datetime | None = None) -> list[tuple[datetime, datetime]] | None:
    """'last week', 'yesterday', 'on tuesday', 'this week' -> [(start, end), ...]."""
    now = now or datetime.now()
    day0 = datetime.combine(now.date(), datetime.min.time())
    t = text.lower()
    if "yesterday" in t:
        return [(day0 - timedelta(days=1), day0)]
    if "last week" in t:
        mon = day0 - timedelta(days=now.weekday() + 7)
        return [(mon, mon + timedelta(days=7))]
    if "this week" in t:
        mon = day0 - timedelta(days=now.weekday())
        return [(mon, now)]
    days = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    for i, d in enumerate(days):
        if re.search(rf"\b{d}\b", t):
            back = (now.weekday() - i) % 7 or 7  # "tuesday" = this or last week's tuesday
            starts = [day0 - timedelta(days=back + w) for w in (0, 7)]
            return [(st, st + timedelta(days=1)) for st in starts]
    return None


# ---------------------------------------------------------------- context cards
def context_cards(evs: list[dict], since: datetime = datetime.min) -> list[dict]:
    """One card per time a file/page was opened, with what happened around it. evs is sorted by time, so each card
    looks only at its own minutes: a trail can be years long."""
    cards, trail = [], evs
    times = [e["_t"] for e in trail]
    opened = Counter(e.get("path") for e in trail if e["kind"] in ("open", "visit"))
    meetings = [e for e in trail if e["kind"] == "meeting"]
    starts = [m["_t"] for m in meetings]
    for e in trail[bisect_left(times, since):]:
        if e["kind"] not in ("open", "visit"):
            continue
        t = e["_t"]
        evs = trail[bisect_left(times, t - WINDOW):bisect_right(times, t + WINDOW)]
        around = meetings[bisect_left(starts, t - timedelta(days=1)):bisect_right(starts, t + timedelta(hours=1))]
        near = lambda x, before=WINDOW, after=WINDOW: t - before <= x["_t"] <= t + after and x is not e
        cards.append({
            "file": e["text"], "path": e.get("path"), "site": e["site"], "url": e.get("url"),
            "opened": t.strftime("%a %d %b %H:%M"), "_t": t,
            "times_opened": opened[e.get("path")],
            "searched_before": [x["text"] for x in evs if x["kind"] == "search" and near(x, after=timedelta(0))],
            "open_around_it": [x["text"] for x in evs if x["kind"] in ("open", "visit") and near(x)],
            "commands_around_it": [x["text"] for x in evs if x["kind"] == "cmd" and near(x, before=timedelta(0))],
            "meeting_at_the_time": next((x["text"] for x in around
                                         if x["_t"] <= t <= datetime.fromisoformat(x["end"])), None),
            "meeting_soon_after": next((x["text"] for x in around if t < x["_t"]), None),
            "content_snippet": snippet(e.get("path", ""), 160),
        })
    return cards


def _reasons(c: dict, hits: dict) -> list[str]:
    """Plain-English reasons, strongest first, for why a card matches."""
    out = []
    q = set().union(*hits.values()) if hits else set()
    if "searches" in hits:
        s = next(x for x in c["searched_before"] if toks(x) & q)
        out.append(f'you searched "{s}" right before opening it')
    if "meeting" in hits:
        out.append(f'it was open during the "{c["meeting_at_the_time"]}" meeting')
    if "next_meeting" in hits:
        out.append(f'you opened it less than an hour before the "{c["meeting_soon_after"]}" meeting')
    cmd = next((x for x in c["commands_around_it"] if toks(x) & q), None)
    if cmd:
        out.append(f"you ran `{cmd}` right after")
    near = next((x for x in c["open_around_it"] if toks(x) & q), None)
    if near and "nearby" in hits:
        out.append(f"you had {near} open at the same time")
    if "content" in hits:
        out.append("its content mentions " + ", ".join(hits["content"][:4]))
    if c.get("times_opened", 1) > 1:
        out.append(f"you opened it {c['times_opened']} times")
    if "name" in hits and not out:
        out.append("its name matches " + ", ".join(hits["name"]))
    return out


def recall(evs: list[dict], description: str, days_back: int = 14, limit: int = 5) -> list[dict]:
    """Find a file from how the user describes the moment they used it. Searches and meetings
    around the open count double; a matching file type and time ("last week") are bonuses."""
    q_all = toks(description) - QUALIFIERS
    exts = wanted_type(q_all)
    q = q_all - set(FILETYPES)  # "spreadsheet" picks the type; it is not a topic word
    since = datetime.now() - timedelta(days=days_back)
    window = time_window(description)
    scored = []
    for c in context_cards(evs, since):
        fields = {
            "name": toks(c["file"] + " " + (c["path"] or "")),
            "searches": toks(" ".join(c["searched_before"])),
            "nearby": toks(" ".join(c["open_around_it"] + c["commands_around_it"])),
            "meeting": toks(c["meeting_at_the_time"] or ""),
            "next_meeting": toks(c["meeting_soon_after"] or ""),
            "content": toks(c["content_snippet"]),
        }
        hits = {k: sorted(q & v) for k, v in fields.items() if q & v}
        # the file's own name and what you searched for it count most; files merely open next to it least
        weight = {"name": 2, "searches": 2, "meeting": 1.5, "next_meeting": 1, "content": 1, "nearby": 0.5}
        score = sum(len(v) * weight[k] for k, v in hits.items())
        if not score:
            continue
        if exts:
            score += 3 if (c["path"] or "").lower().endswith(exts) else -3
        if window:
            score += 2 if any(a <= c["_t"] < b for a, b in window) else -2
        st, why = status(c["path"])
        if st == "stale":
            score -= 1
        scored.append((score, c["_t"], {**{k: v for k, v in c.items() if k != "_t"},
                                         "matched_on": hits, "reasons": _reasons(c, hits),
                                         "status": st, **({"warning": why} if st == "stale" else {}),
                                         "score": score}))
    best: dict[str, tuple] = {}
    for s, t, c in scored:  # keep the best card per file (latest one on ties)
        if c["path"] not in best or (s, t) > best[c["path"]][:2]:
            best[c["path"]] = (s, t, c)
    ranked = [c for s, _, c in sorted(best.values(), key=lambda x: (-x[0], -x[1].timestamp())) if s > 0]
    return ranked[:limit]


# ---------------------------------------------------------------- where is
def where_is(evs: list[dict], query: str, limit: int = 5) -> list[dict]:
    """Rank files/pages you actually opened. A file that ended a hunt (no more related searches
    afterwards) beats one you opened and then kept searching past. Files whose own text says they
    are superseded / drafts are pushed down and carry a warning; the newest version wins ties."""
    q_all = toks(query) - QUALIFIERS
    exts = wanted_type(q_all)
    q = (q_all - set(FILETYPES)) or q_all
    if not q:
        return []
    topic = {w for w in q if not w.isdigit()} or q   # sharing only "2026" does not make two things related
    files: dict[str, dict] = {}
    for e in evs:
        if e["kind"] in ("open", "visit"):
            f = files.setdefault(e["path"], {"file": e["text"], "site": e["site"], "path": e["path"],
                                             "url": e.get("url"), "opens": []})
            f["opens"].append(e["_t"])
    out = []
    for f in files.values():
        name_toks = toks(f["file"] + " " + (f["path"] or ""))
        ftoks = name_toks | toks((f["site"] or "") + " " + snippet(f["path"]))
        overlap = q & ftoks
        # need most of the query, or at least every word if it is short
        if not overlap & topic or len(overlap) < min(len(q), max(1, (len(q) + 1) // 2)):
            continue
        last = max(f["opens"])
        before = [e for e in evs if e["kind"] == "search" and last - WINDOW <= e["_t"] <= last and toks(e["text"]) & topic]
        after = [e for e in evs if e["kind"] == "search" and last < e["_t"] <= last + timedelta(days=7)
                 and toks(e["text"]) & topic and len(toks(e["text"]) & q) >= max(1, len(q) - 1)]
        ended_hunt = bool(before) and not after
        days = len({t.date() for t in f["opens"]})
        st, why = status(f["path"])
        score = (len(overlap) * 2 + len(q & name_toks) + (4 if ended_hunt else 0)
                 - min(3, len(after)) + days + {"stale": -5, "current": 2}.get(st, 0))
        if exts:
            score += 2 if (f["path"] or "").lower().endswith(exts) else -2
        if score <= 0:
            continue
        reasons = []
        if ended_hunt:
            reasons.append(f'it ended your search: you looked for "{before[-1]["text"]}" and stopped after opening it')
        if st == "current":
            reasons.append(f'the file says: "{why}"')
        if after:
            reasons.append(f"you kept searching {len(after)} more time{'s' * (len(after) > 1)} after opening it")
        if st == "stale":
            reasons.append(f'the file says: "{why}"')
        out.append({"file": f["file"], "site": f["site"], "path": f["path"], "url": f["url"],
                    "version": version(f["file"]), "status": st,
                    "opened_on_days": days, "last_opened": last.strftime("%a %d %b %H:%M"),
                    "ended_the_search": ended_hunt, "kept_searching_after": len(after),
                    "reasons": reasons, "score": score, "_name": name_toks})
    # same document family, newer version wins ties (ADC_TestPlan_v3 vs v4)
    out.sort(key=lambda x: (-x["score"], -(x["version"] or 0)))
    if out:
        top = out[0]
        for o in out[1:]:  # look-alikes the user should NOT use
            similar = len(o["_name"] & top["_name"] & q) >= max(1, len(q) - 1)
            if similar and (o["status"] == "stale" or o["kept_searching_after"]):
                o["warning"] = ("look-alike of " + top["file"] + ": "
                                + (o["reasons"][-1] if o["reasons"] else "you kept searching after it"))
    for o in out:
        o.pop("_name")
    return out[:limit]


# ---------------------------------------------------------------- desire paths
def desire_paths(evs: list[dict], min_searches: int = 3) -> list[dict]:
    """Group similar searches; keep what you looked for repeatedly. The answer for each path is the
    file you opened right after those searches and then stopped searching (not a stale look-alike)."""
    clusters: list[list[dict]] = []
    for s in (e for e in evs if e["kind"] == "search"):
        t = toks(s["text"])
        home = next((c for c in clusters if any(len(t & toks(x["text"])) >= 2 or
                                                 (t and t <= toks(x["text"])) or (toks(x["text"]) <= t)
                                                 for x in c)), None)
        (home.append(s) if home else clusters.append([s]))
    opens = [e for e in evs if e["kind"] in ("open", "visit")]
    out = []
    for c in clusters:
        if len(c) < min_searches:
            continue
        common = Counter(w for x in c for w in toks(x["text"])).most_common(3)
        topic = " ".join(w for w, _ in common)
        words = {w for w, _ in common}
        # what did you open after searching for this?
        tally: Counter = Counter()
        last_search = c[-1]["_t"]
        meta = {}
        for s in c:
            for o in opens:
                if s["_t"] <= o["_t"] <= s["_t"] + WINDOW:
                    tally[o["path"]] += 1
                    meta[o["path"]] = o
        cands = []
        for path, n in tally.items():
            st, why = status(path)
            o = meta[path]
            related = bool(words & toks(o["text"] + " " + (path or "") + " " + snippet(path)))
            if not related:  # opened around the same time, but about something else
                continue
            ended = any(o2["path"] == path and o2["_t"] >= last_search for o2 in opens)
            score = n + (3 if ended else 0) + 2 + {"stale": -6, "current": 2}.get(st, 0)
            cands.append((score, {"file": o["text"], "site": o["site"], "path": path, "url": o.get("url"),
                                  "status": st, "ended_the_search": ended,
                                  **({"warning": why} if why and st == "stale" else {})}))
        cands.sort(key=lambda x: -x[0])
        best = cands[0][1] if cands and cands[0][0] > 0 else None
        if best is None:
            w = where_is(evs, topic, limit=1)
            best = w[0] if w else None
        dont = [c2 for s2, c2 in cands if best and c2["path"] != best["path"]
                and len(words & toks(c2["file"] + " " + (c2["path"] or ""))) >= min(2, len(words))]
        out.append({"topic": topic, "searches": len(c), "days": len({x["_t"].date() for x in c}),
                    "sites": sorted({x["site"] for x in c}),
                    "queries": [x["text"] for x in c],
                    "best_answer": best, "dont_use": dont})
    if not out and min_searches > 2:  # a light real trail: twice is already a pattern
        return desire_paths(evs, min_searches=2)
    return sorted(out, key=lambda d: (-d["days"], -d["searches"]))


def open_document(evs: list[dict], path: str) -> str:
    """Only files that are in the trail can be read: the agent can't browse the disk."""
    known = {e.get("path") for e in evs if e.get("path")}
    if path not in known:
        return f"Not in the trail, so not readable: {path}"
    if is_secret(path):
        return f"Not readable: {path} looks like a secrets file (keys, passwords). Its contents are never shown."
    demo = (INTRANET / (path.lstrip("/") + ".txt")).resolve()
    if demo.is_relative_to(INTRANET.resolve()) and demo.exists():
        return demo.read_text(encoding="utf-8")[:4000]
    if Path(path).is_file():
        return redact_document(extract_text(path))
    return f"Can't open this one from here (web page or cloud-only file). Link: {path}"


def activity(evs: list[dict], days_back: int = 14, kind: str | None = None, limit: int = 120,
             day: str | None = None) -> dict:
    """What the user did recently, newest first: files opened, searches, pages, meetings, commands.
    day narrows to one date ('2026-11-29') or weekday ('Sun'), so a busy real trail isn't cut off at limit."""
    since = datetime.now() - timedelta(days=days_back)
    out = [{k: v for k, v in e.items() if k not in ("_t", "url")} | {"when": e["_t"].strftime("%a %d %b %H:%M")}
           for e in evs if e["_t"] >= since and (kind is None or e["kind"] == kind)
           and (not day or e["ts"].startswith(day) or e["_t"].strftime("%a").lower() == day[:3].lower())]
    first = out[0]["when"] if out else None
    return {"today": datetime.now().strftime("%a %d %b %Y"), "items": out[::-1][:limit], "total": len(out), "oldest": first,
            "note": f"showing newest {limit} of {len(out)}: pass day= or kind= to see the rest" if len(out) > limit else ""}
