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
from desirepath.redact import redact_text, redact_url  # noqa: E402


def test_no_tracing_without_a_key():
    assert os.environ["LANGSMITH_TRACING"] == "false"


def test_api_key_is_never_stored():
    import getpass
    import tempfile
    from desirepath import app, home
    old = home.SETTINGS, getpass.getpass, os.environ.pop("ANTHROPIC_API_KEY")
    with tempfile.TemporaryDirectory() as d:
        home.SETTINGS = Path(d) / "settings.txt"
        home.SETTINGS.write_text("ANTHROPIC_API_KEY=from-file\nDESIREPATH_PROBE=1\n")
        home.load_settings()
        assert "ANTHROPIC_API_KEY" not in os.environ and os.environ.pop("DESIREPATH_PROBE") == "1"
        getpass.getpass = lambda *a: "typed-key"
        before = {p: p.stat().st_mtime_ns for p in home.ROOT.glob("*")}
        app.ensure_key()
        assert os.environ["ANTHROPIC_API_KEY"] == "typed-key"
        assert before == {p: p.stat().st_mtime_ns for p in home.ROOT.glob("*")}
    home.SETTINGS, getpass.getpass, os.environ["ANTHROPIC_API_KEY"] = old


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


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("PASS", name[5:].replace("_", " "))
