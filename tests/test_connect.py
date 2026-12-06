"""Dora inside another AI app, checked without API keys or AI calls:  python tests/test_connect.py"""
import asyncio
import json
import os
import sys
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
from mcp import Client, StdioServerParameters  # noqa: E402

from desirepath import connect  # noqa: E402


async def talk(home: Path, mode: str):
    """Start `dora mcp` the way an AI app does: its own process, almost no environment, no API key."""
    secret, notes, trail = home / "passwords.txt", home / "notes.txt", home / "trail.json"
    secret.write_text("hunter2"), notes.write_text("Budget is 40k\npassword: hunter2\n")
    (home / "other.txt").write_text("not in the trail")
    env = {"PATH": "/usr/bin:/bin", "DESIREPATH_HOME": str(home), "DESIREPATH_TRAIL": str(trail), "PYTHONPATH": str(REPO),
           **({"SYSTEMROOT": os.environ["SYSTEMROOT"]} if "SYSTEMROOT" in os.environ else {})}
    params = StdioServerParameters(command=sys.executable, args=["-m", "desirepath.app", "mcp"], env=env)
    async with Client(params, mode=mode) as c:
        async def call(name, **args):
            r = await c.call_tool(name, args)
            return r.content[0].text
        listed = (await c.list_tools()).tools
        assert {t.name for t in listed} == {"where_is", "recall", "desire_paths", "open_document", "recent_activity"}
        assert all(t.annotations.read_only_hint for t in listed)
        assert "dora connect" in await call("recent_activity")                     # no trail yet
        now = datetime.now().isoformat(timespec="seconds")
        trail.write_text(json.dumps([{"ts": now, "kind": "open", "text": p.name, "site": "local", "path": str(p)}
                                     for p in (secret, notes)]))
        assert "notes.txt" in await call("recent_activity")                        # a new trail needs no restart
        text = await call("open_document", path=str(notes))
        assert "40k" in text and "hunter2" not in text
        assert "hunter2" not in await call("open_document", path=str(secret))
        assert "Not in the trail" in await call("open_document", path=str(home / "other.txt"))
        os.utime(trail, (0, 0))
        assert "dora collect" in await call("where_is", query="notes")             # says when the trail is old


def test_old_and_new_ai_apps():
    for mode in ("legacy", "auto"):
        with tempfile.TemporaryDirectory() as d:
            asyncio.run(talk(Path(d), mode))


def test_claude_file():
    with tempfile.TemporaryDirectory() as d:
        z = zipfile.ZipFile(connect.claude_file("/some where/dora", Path(d)))
        m = json.loads(z.read("manifest.json"))
        assert m["server"]["mcp_config"] == {"command": "/some where/dora", "args": ["mcp"]}
        assert {m["icon"], m["server"]["entry_point"]} <= set(z.namelist())


def test_calendar_questions():
    import builtins
    import contextlib
    import getpass
    import io
    from desirepath import collect
    link, f, said = "https://x.io/secret-link.ics", "trail.json", []
    old = builtins.input, getpass.getpass, collect.connect_calendar, collect.ics_urls

    def fake(url, trail_file):
        said.append(url)
        if url == "bad":
            raise ValueError("That is not a calendar link.")
        if url == "broken":
            raise OSError(link)
        return 3

    def closed(*a):
        raise EOFError

    def run(connected, answer, *links, reply=True):
        said.clear()
        pasted = iter([*links, ""])
        builtins.input, getpass.getpass = answer, lambda *a: next(pasted)
        collect.connect_calendar, collect.ics_urls = fake, lambda cli: [link] if connected else []
        with contextlib.redirect_stdout(io.StringIO()) as out:
            connect.calendar(lambda q: reply, f)
        assert "secret-link" not in out.getvalue()
        return list(said)
    assert run(False, closed, "bad", "broken", link) == ["bad", "broken", link]    # a wrong link can be tried again
    assert run(False, closed) == [] and run(False, closed, link, reply=False) == []
    assert run(True, lambda q: "") == [] and run(True, closed) == []               # kept unless they type remove
    assert run(True, lambda q: "remove") == [""]
    builtins.input, getpass.getpass, collect.connect_calendar, collect.ics_urls = old


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("PASS", name[5:].replace("_", " "))
