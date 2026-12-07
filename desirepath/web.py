"""Demo page: Maya's week as a trail map, her hunt vs one Dora answer.

    python -m desirepath.web      ->  http://127.0.0.1:8765
"""
import json
import os
import time
import uuid
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from desirepath import collect, tools, trail
from desirepath.agent import build
from desirepath.cli import last_text
from desirepath.tools import _evs

PAGE = Path(__file__).with_name("web.html")
AGENT = build(checkpointer=InMemorySaver())
CLUE_KEYS = ("searched_before", "commands_around_it", "queries")


def _walk(obj, paths: list, best: list, clues: set, under_best=False):
    """Pull file paths and clue texts out of tool results, whatever their shape."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == "path" and isinstance(v, str):
                paths.append(v)
                if under_best:
                    best.append(v)
            elif k in CLUE_KEYS and isinstance(v, list):
                clues.update(x for x in v if isinstance(x, str))
            elif k in ("meeting_at_the_time", "meeting_soon_after") and v:
                clues.add(v)
            else:
                _walk(v, paths, best, clues, under_best or k == "best_answer")
    elif isinstance(obj, list):
        for v in obj:
            _walk(v, paths, best, clues, under_best)


def _info(obj, out: dict):
    """path -> {file, url, reasons, warning} from every tool result that describes a file."""
    if isinstance(obj, dict):
        p = obj.get("path")
        if isinstance(p, str) and ("reasons" in obj or "warning" in obj or "file" in obj):
            cur = out.setdefault(p, {"file": obj.get("file") or Path(p).name, "url": obj.get("url"),
                                     "reasons": [], "warning": None})
            if len(obj.get("reasons") or []) > len(cur["reasons"]):
                cur["reasons"] = [r for r in obj["reasons"] if isinstance(r, str)][:4]
            cur["warning"] = cur["warning"] or obj.get("warning")
            cur["url"] = cur["url"] or obj.get("url")
        for v in obj.values():
            _info(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _info(v, out)


def on_map(evs: list[dict], found: list[int] = ()) -> list[int]:
    """The map shows the last 7 days of the trail, and the latest days an older answer is from."""
    if not evs:
        return []
    start = (evs[-1]["_t"] - timedelta(days=6)).date()
    older = sorted({evs[i]["_t"].date() for i in found if evs[i]["_t"].date() < start})[-3:]
    return [i for i, e in enumerate(evs) if e["_t"].date() >= start or e["_t"].date() in older]


def public(e: dict) -> dict:
    return {k: v for k, v in e.items() if k != "_t"}


def story(result: dict, question: str, thread: str, t0: float) -> dict:
    msgs = result["messages"]
    start = max(i for i, m in enumerate(msgs) if m.type == "human")
    steps, paths, best, clues, info = [], [], [], set(), {}
    for m in msgs[start:]:
        for tc in getattr(m, "tool_calls", None) or []:
            steps.append({"tool": tc["name"], "args": tc["args"]})
        if m.type == "tool":
            try:
                data = json.loads(m.content)
                _walk(data, paths, best, clues)
                _info(data, info)
            except (ValueError, TypeError):
                pass  # open_document etc. return plain text
    answer = last_text(result)
    paths = list(dict.fromkeys(paths))
    named = sorted((p for p in paths if Path(p).name in answer), key=lambda p: answer.find(Path(p).name))
    read = [s["args"].get("path") for s in steps if s["tool"] == "open_document"]
    # no answer text yet while a write waits for approval: the document Dora read is the answer
    found = set(best) or set(named[:1]) or set(read[:1])

    q, marks, evs = trail.toks(question), {}, _evs()
    for i, e in enumerate(evs):
        if e["kind"] in ("open", "visit") and e.get("path") in paths:
            name = Path(e["path"]).name
            # wrong turn = the file says it's stale, or Dora named it as a look-alike (3+ shared words)
            if e["path"] in found:
                marks[i] = "found"
            elif trail.status(e["path"])[0] == "stale" or (
                    name in answer and len(q & trail.toks(name + " " + trail.snippet(e["path"]))) >= 3):
                marks[i] = "dead"
            elif name in answer:
                marks[i] = "clue"
        elif e["text"] in clues or (e["kind"] == "search" and len(trail.toks(e["text"]) & q) >= 2):
            marks[i] = "clue"

    if any(s["tool"] == "recent_activity" for s in steps):
        # answered from the raw trail: light up exactly what Dora talks about, nothing else
        marks = {i: "clue" for i, e in enumerate(evs) if e["text"] in answer}
        found = set()  # a timeline answer has no single "the file"; don't promote the first file it mentions

    # the trail can grow while the page is open, so each answer brings the events its marks point at
    shown = on_map(evs, [i for i, m in marks.items() if m == "found"])
    marks = {n: marks[i] for n, i in enumerate(shown) if i in marks}

    interrupt = None
    if result.get("__interrupt__"):
        interrupt = [{"name": a["name"], "args": a["args"]}
                     for a in result["__interrupt__"][0].value["action_requests"]]
    # "Why this file" panel: reasons for the answer, and look-alikes the tools warned about
    why = {"found": [{"path": p, **info.get(p, {"file": Path(p).name, "url": None, "reasons": [], "warning": None})}
                     for p in found],
           "avoid": [{"path": p, **v} for p, v in info.items() if v["warning"] and p not in found][:4]}
    return {"thread": thread, "answer": "" if interrupt else answer, "steps": steps, "marks": marks,
            "events": [public(evs[i]) for i in shown],
            "interrupt": interrupt, "seconds": round(time.time() - t0, 1), "why": why}


def explain(e: Exception) -> str:
    """The usual key problems in words people can act on. The AI services' own text is long and technical."""
    text, code = str(e).lower(), getattr(e, "status_code", None) or getattr(e, "code", None)
    if "credit balance" in text:
        return "Your Claude account has no credit left. Add some at platform.claude.com/settings/billing, then ask again"
    if code in (401, 403) or "unauthenticated" in text or "api key not valid" in text or "authentication" in text:
        return "The AI service refused your key. Stop Dora with Ctrl+C, start it again and paste the whole key"
    if code == 429 or "resource_exhausted" in text or "rate_limit" in text:
        return "You reached your key's limit. Wait a minute and ask again. Free keys also have a daily limit"
    return f"{type(e).__name__}: {e}"


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _ours(self) -> bool:
        """Only this page may talk to the server. The Host check stops DNS rebinding (another site
        reading the trail); the Origin check stops other sites from posting questions."""
        port = self.server.server_port
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        origin = self.headers.get("Origin")
        return self.headers.get("Host") in hosts and (origin is None or origin in {f"http://{h}" for h in hosts})

    def do_GET(self):
        if not self._ours():
            return self._send(403, {"error": "forbidden"})
        if self.path.split("?")[0] == "/":
            return self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
        if self.path == "/logo.png":
            return self._send(200, PAGE.with_name("logo.png").read_bytes(), "image/png")
        if self.path == "/api/trail":
            all_evs = _evs()
            evs = [public(all_evs[i]) for i in on_map(all_evs)]
            return self._send(200, {"events": evs, "demo": not os.getenv("DESIREPATH_TRAIL"),
                                    "calendar": bool(os.getenv("DESIREPATH_ICS_URLS"))})
        self._send(404, {"error": "not found"})

    def do_POST(self):
        if not self._ours():
            return self._send(403, {"error": "forbidden"})
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        t0 = time.time()
        if self.path == "/api/calendar":
            return self._calendar(str(body.get("url", "")))
        try:
            if self.path == "/api/ask":
                thread = str(uuid.uuid4())
                cfg = {"configurable": {"thread_id": thread}}
                result = AGENT.invoke({"messages": [{"role": "user", "content": body["q"]}]}, cfg)
            elif self.path == "/api/resume":
                thread = body["thread"]
                cfg = {"configurable": {"thread_id": thread}}
                decisions = [{"type": "approve"} if body["approve"] else
                             {"type": "reject", "message": "User rejected"}] * body["count"]
                result = AGENT.invoke(Command(resume={"decisions": decisions}), cfg)
            else:
                return self._send(404, {"error": "not found"})
            self._send(200, story(result, body.get("q", ""), thread, t0))
        except Exception as e:  # show the agent's error in the page instead of a dead spinner
            self._send(500, {"error": explain(e)})

    def _calendar(self, url: str):
        own = os.getenv("DESIREPATH_TRAIL")
        if not own:
            return self._send(400, {"error": "The demo has its own made-up calendar."})
        try:
            n = collect.connect_calendar(url, own)
        except ValueError as e:
            return self._send(400, {"error": str(e)})
        except Exception as e:   # no details: they could contain the private link
            return self._send(500, {"error": f"Could not save the calendar ({type(e).__name__})."})
        tools._EVS = None   # read the trail again, now with the meetings
        self._send(200, {"meetings": n})


def serve(port: int = 8765) -> ThreadingHTTPServer:
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


if __name__ == "__main__":
    print("Dora demo: http://127.0.0.1:8765")
    serve().serve_forever()
