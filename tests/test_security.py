"""Security rules, checked without API keys or AI calls:  python tests/test_security.py"""
import http.client
import json
import os
import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.update(ANTHROPIC_API_KEY="dummy", LANGSMITH_API_KEY="", LANGCHAIN_API_KEY="", LANGSMITH_TRACING="true",
                  DESIREPATH_TRAIL=str(Path(__file__).resolve().parent.parent / "data" / "trail.json"))

from desirepath import trail, web  # noqa: E402
from desirepath.agent import PERMISSIONS, WORKSPACE  # noqa: E402
from desirepath.redact import redact_document, redact_text, redact_url  # noqa: E402


def test_no_tracing_without_a_key():
    assert os.environ["LANGSMITH_TRACING"] == "false"


def test_api_key_is_never_stored():
    import getpass
    import tempfile
    from desirepath import app, home
    old = home.SETTINGS, getpass.getpass, os.environ.pop("ANTHROPIC_API_KEY")
    os.environ.pop("GOOGLE_API_KEY", None), os.environ.pop("GEMINI_API_KEY", None)
    with tempfile.TemporaryDirectory() as d:
        home.SETTINGS = Path(d) / "settings.txt"
        home.SETTINGS.write_text("ANTHROPIC_API_KEY=from-file\nDESIREPATH_PROBE=1\n")
        home.load_settings()
        assert "ANTHROPIC_API_KEY" not in os.environ and os.environ.pop("DESIREPATH_PROBE") == "1"
        getpass.getpass = lambda *a: "sk-ant-typed-key"
        before = {p: p.stat().st_mtime_ns for p in home.ROOT.glob("*")}
        app.ensure_key()
        assert os.environ["ANTHROPIC_API_KEY"] == "sk-ant-typed-key"
        assert before == {p: p.stat().st_mtime_ns for p in home.ROOT.glob("*")}
    home.SETTINGS, getpass.getpass, os.environ["ANTHROPIC_API_KEY"] = old


def test_nothing_is_collected_without_a_yes():
    import builtins
    import tempfile
    from desirepath import app
    old, built = (app.OWN, app.build_trail, builtins.input), []

    def closed(*a):
        raise EOFError
    with tempfile.TemporaryDirectory() as d:
        app.OWN, app.build_trail = Path(d) / "none.json", lambda: built.append(1)
        for reply, n in ((lambda *a: "n", 0), (closed, 0), (lambda *a: "y", 1)):
            builtins.input = reply
            app.ensure_trail("Claude")
            assert len(built) == n
    app.OWN, app.build_trail, builtins.input = old


def test_other_websites_cannot_use_the_server():
    class Fake:
        def invoke(self, *a, **k):
            raise RuntimeError("agent reached")
    web.AGENT = Fake()
    web.Handler.log_message = lambda *a: None
    srv = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    me = f"127.0.0.1:{srv.server_port}"

    def call(method, path, body=None, **headers):
        c = http.client.HTTPConnection("127.0.0.1", srv.server_port)
        c.request(method, path, body, headers)
        return c.getresponse().status
    q = json.dumps({"q": "hi"})
    assert call("GET", "/api/trail", Host=me) == 200
    assert call("POST", "/api/ask", q, Host=me, Origin=f"http://{me}") == 500          # reaches the fake agent
    assert call("GET", "/api/trail", Host="evil.example") == 403                       # DNS rebinding
    assert call("POST", "/api/ask", q, Host=me, Origin="https://evil.example") == 403  # cross-site post
    assert call("POST", "/api/ask", q, Host=me, Origin="null") == 403                  # sandboxed iframe
    srv.shutdown()


def test_only_trail_files_can_be_opened():
    evs = trail.load()
    for p in ("/etc/passwd", "../../.env", str(WORKSPACE.parent / ".env")):
        assert trail.open_document(evs, p).startswith("Not in the trail"), p
    for p in ("/x/.env", "/x/id_rsa", "/x/server.pem", "C:\\x\\passwords.xlsx", "/x/.netrc",
              "/x/.npmrc", "/x/.git-credentials", "/x/.aws/config", "/x/.kube/config", "C:\\x\\.ssh\\known"):  # in the trail, still refused
        assert trail.open_document([{"path": p}], p).startswith("Not readable"), p


def test_normal_files_are_not_blocked():
    for p in ("/x/Documents/plan v1.2.docx", "C:\\x\\report.pdf", "../notes.md", "https://acme.sharepoint.com/sites/a.b/x.docx"):
        assert not trail.is_secret(p), p


def test_writes_need_approval_or_are_denied():
    from deepagents.middleware.filesystem import _check_fs_permission as check
    assert check(PERMISSIONS, "write", "/tests/a.md") == "interrupt"
    assert check(PERMISSIONS, "write", "/pages/a.md") == "interrupt"
    assert check(PERMISSIONS, "write", "/intranet/a.txt") == "deny"


def test_redaction():
    for s in ("curl -u admin:hunter2 https://x.io", "export DB_PASSWORD='hunter2 and more'", "mysql -u root -phunter2",
              "docker login -u bob -p hunter2", "sshpass -p hunter2 ssh a@b", "tool --api-key hunter2",
              "aws configure set aws_secret_access_key hunter2", "git clone https://me:hunter2@host/x"):
        assert "hunter2" not in redact_text(s), redact_text(s)
    assert "and more" not in redact_text("export DB_PASSWORD='hunter2 and more'")
    for s in ("glpat-abcdefghij1234567890", "lsv2_pt_abcdef1234567890abcdef", "sk-ant-abcdefghijklmnop1234"):
        assert redact_text(s) == "[REDACTED]", s
    assert "abc" not in redact_url("https://a.sharepoint.com/x?access_token=abc#id_token=abc")
    for s in ("mkdir -p build/out", "ssh -p 2222 host", "python run_bench.py --clock 48MHz"):  # normal commands survive
        assert redact_text(s) == s, redact_text(s)


def test_passwords_in_documents_never_reach_the_model():
    import tempfile
    samples = ("Wifi password: hunter2", "The password is hunter2", "Password: correct horse hunter2", "Passwort: hunter2",
               '{"user": "a", "password": "hunter2"}', "recovery passphrase: hunter2", "echo hunter2 | sudo -S ls",
               "-----BEGIN RSA PRIVATE KEY-----\nhunter2\n-----END RSA PRIVATE KEY-----", "Card PIN: hunter2",
               "site,username,password\nbank.com,me,hunter2", "| Site | Password |\n|---|---|\n| bank | hunter2 |")
    with tempfile.TemporaryDirectory() as d:
        f = Path(d).resolve() / "notes.txt"
        for s in samples:
            f.write_text("Trip notes\n" + s)
            assert "hunter2" not in trail.open_document([{"path": str(f)}], str(f)) + trail.snippet(str(f)), s
    assert "1111" not in redact_document("Visa 4111 1111 1111 1111") and "3704" not in redact_document("IBAN DE89 3704 0044 0532 0130 00")
    for s in ("Author: Maya", "Keywords: adc, test", "Order 1234 5678 9012 3456", "Spinning: 40 rpm", "Password rules changed in May"):
        assert redact_document(s) == s, redact_document(s)
    for p in ("/x/Passwörter/Passwort Liste.xlsx", "/x/github-recovery-codes.txt", "/x/Chrome Passwords.csv"):
        assert trail.is_secret(p), p


def test_sign_in_and_password_pages_are_never_collected():
    from datetime import datetime
    from desirepath.collectors import classify_url
    os.environ["DESIREPATH_KEEP_ALL"] = "1"
    for u in ("https://my.1password.com/vaults/x", "https://github.com/login", "https://github.com/password_reset/abc123",
              "https://passwords.google.com/x", "https://acme.atlassian.net/invite/abc"):
        assert classify_url(u, "Title", datetime.now(), "t") is None, u
    assert classify_url("https://github.com/acme/x/pull/4", "Fix", datetime.now(), "t")
    del os.environ["DESIREPATH_KEEP_ALL"]


def test_calendar_link_stays_private():
    import tempfile
    from desirepath import collect
    from datetime import datetime
    day = datetime.now().strftime("%Y%m%d")
    old = collect.SETTINGS, collect.read_feed, os.environ.pop("DESIREPATH_ICS_URLS", None)
    with tempfile.TemporaryDirectory() as d:
        collect.SETTINGS, f = Path(d) / "settings.txt", Path(d) / "trail.json"
        collect.SETTINGS.write_text("DESIREPATH_KEEP_ALL=0\n")
        f.write_text(json.dumps([{"ts": datetime.now().isoformat(), "kind": "open", "text": "a.pdf", "site": "x"}]))
        for bad in ("http://x.io/a.ics", "file:///etc/passwd", "hello", "https://x.io/a.ics' X=1"):
            try:
                collect.connect_calendar(bad, str(f))
                raise AssertionError(bad)
            except ValueError as e:
                assert "x.io" not in str(e)
        collect.read_feed = lambda u: ("BEGIN:VCALENDAR\nBEGIN:VEVENT\nDTSTART:" + day + "T000100\nDTEND:" + day
                                       + "T003000\nSUMMARY:Sync password: hunter2\nEND:VEVENT\n")
        assert collect.connect_calendar("https://x.io/secret-link.ics", str(f)) == 1
        assert "secret-link" not in f.read_text() and "hunter2" not in f.read_text()
        saved = collect.SETTINGS.read_text()
        assert "secret-link" in saved and "KEEP_ALL=0" in saved
        if os.name == "posix":
            assert collect.SETTINGS.stat().st_mode & 0o77 == 0 and f.stat().st_mode & 0o77 == 0
        assert collect.connect_calendar("", str(f)) == 0
        assert "secret-link" not in collect.SETTINGS.read_text() and "meeting" not in f.read_text()
    collect.SETTINGS, collect.read_feed = old[:2]
    os.environ.pop("DESIREPATH_ICS_URLS", None)
    if old[2] is not None:
        os.environ["DESIREPATH_ICS_URLS"] = old[2]


def test_gemini_key_needs_a_yes():
    import builtins
    import getpass
    from desirepath import app
    names = ("ANTHROPIC_API_KEY", "GOOGLE_API_KEY", "GEMINI_API_KEY", "DESIREPATH_MODEL")
    old, ask, say = {n: os.environ.pop(n, None) for n in names}, getpass.getpass, builtins.input
    for key, reply, want in (("AQ.abc", "y", "Gemini"), ("AIzaabc", "n", None), ("hello", "y", None), ("sk-ant-abc", "n", "Claude")):
        getpass.getpass, builtins.input = lambda *a: key, lambda *a: reply
        try:
            got = app.ensure_key()
        except SystemExit:
            got = None
        assert got == want, (key, got)
        assert bool(os.getenv("GOOGLE_API_KEY")) == (want == "Gemini")
        assert want is None or os.environ["DESIREPATH_MODEL"].startswith("google" if want == "Gemini" else "anthropic")
        for n in names:
            os.environ.pop(n, None)
    getpass.getpass, builtins.input = ask, say
    os.environ.update({n: v for n, v in old.items() if v is not None})


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("PASS", name[5:].replace("_", " "))
