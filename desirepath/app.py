"""The `dora` command.

    dora            open Dora on your own trail, or on the demo if you have none yet
    dora demo       open the demo: Maya's made-up week
    dora collect    build or refresh your trail (dora collect --help for options)
    dora chat       chat in the terminal
"""
import argparse
import getpass
import os
import sys
import webbrowser
from datetime import datetime, timedelta

from desirepath.home import ROOT, load_settings

OWN = ROOT / "data" / "trail.real.json"


def ensure_key() -> None:
    """The key lives in this process only. Dora never writes it to disk."""
    if os.getenv("ANTHROPIC_API_KEY"):
        return
    print("Dora needs an Anthropic API key: https://console.anthropic.com/\n"
          "It is not saved. To skip this question, set ANTHROPIC_API_KEY before you start Dora.")
    key = getpass.getpass("Paste it here (it stays hidden): ").strip()
    if not key:
        sys.exit("No key entered. Run dora again when you have one.")
    os.environ["ANTHROPIC_API_KEY"] = key


def ensure_demo() -> None:
    """The demo questions say "last week", so a demo trail older than that is rebuilt."""
    from desirepath import seed, trail
    demo = ROOT / "data" / "trail.json"
    if not demo.exists() or trail.load(str(demo))[-1]["_t"] < datetime.now() - timedelta(days=9):
        seed.main()


def main() -> None:
    if sys.argv[1:2] == ["collect"]:
        from desirepath import collect
        sys.argv[:2] = ["dora collect"]
        return collect.main()
    ap = argparse.ArgumentParser(prog="dora", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", nargs="?", choices=["demo", "collect", "chat"])
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true", help="don't open the page")
    a = ap.parse_args()
    load_settings()
    if a.command == "demo":
        os.environ["DESIREPATH_TRAIL"] = ""
    elif not os.getenv("DESIREPATH_TRAIL") and OWN.exists():
        os.environ["DESIREPATH_TRAIL"] = str(OWN)
    ensure_key()
    if os.getenv("DESIREPATH_TRAIL"):
        print("Using your own trail. Run dora demo for the demo.")
    else:
        ensure_demo()
        print("Showing the demo. Run dora collect to build your own trail.")
    if a.command == "chat":
        from desirepath import cli
        return cli.main()
    from desirepath import web
    try:
        server = web.serve(a.port)
    except OSError:
        sys.exit(f"Port {a.port} is in use. Dora may already be running: http://127.0.0.1:{a.port}\n"
                 f"To use another port: dora --port {a.port + 1}")
    url = f"http://127.0.0.1:{a.port}"
    print(f"Dora is at {url}  (Ctrl+C to stop)")
    if not a.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nDora stopped.")


if __name__ == "__main__":
    main()
