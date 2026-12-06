"""The `dora` command.

    dora            open Dora on your own trail (the first start offers to build it)
    dora demo       open the demo: Maya's made-up week
    dora collect    rebuild your trail with options (dora collect --help)
    dora chat       chat in the terminal
"""
import argparse
import getpass
import os
import socket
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


def yes(question: str) -> bool:
    try:
        return input(f"{question} [Y/n] ").strip().lower() in ("", "y", "yes")
    except EOFError:   # no one at the keyboard: never collect without an answer
        return False


def build_trail() -> None:
    from desirepath import collect
    sys.argv = ["dora collect"]
    try:
        collect.main()
    except SystemExit as e:
        print(e)


def ensure_trail() -> None:
    """Dora works on the user's own trail. Nothing is read from the laptop before they say yes."""
    if not OWN.exists():
        print("\nDora finds your files from your last 7 days on this laptop: work pages and searches in your\n"
              "browser, files you opened, terminal commands and meetings. The trail stays in a file here.\n"
              "When you ask something, the matching parts go to Claude.")
        if yes("Build your trail now?"):
            build_trail()
    else:
        days = (datetime.now() - datetime.fromtimestamp(OWN.stat().st_mtime)).days
        if days and yes(f"Your trail is {days} day{'s' if days > 1 else ''} old. Replace it with your last 7 days?"):
            build_trail()


def ensure_demo() -> None:
    """The demo questions say "last week", so a demo trail older than that is rebuilt."""
    from desirepath import seed, trail
    demo = ROOT / "data" / "trail.json"
    if not demo.exists() or trail.load(str(demo))[-1]["_t"] < datetime.now() - timedelta(days=9):
        seed.main()


def port_in_use(port: int) -> None:
    sys.exit(f"Port {port} is in use. Dora may already be running: http://127.0.0.1:{port}\n"
             f"To restart it, press Ctrl+C in its terminal first. To use another port: dora --port {port + 1}")


def main() -> None:
    if sys.argv[1:2] == ["collect"]:
        from desirepath import collect
        sys.argv[:2] = ["dora collect"]
        collect.main()
        return print("To open Dora on it: dora")
    ap = argparse.ArgumentParser(prog="dora", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", nargs="?", choices=["demo", "collect", "chat"])
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true", help="don't open the page")
    a = ap.parse_args()
    if a.command != "chat":   # before any question, so no one answers them for nothing
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", a.port)) == 0:
                port_in_use(a.port)
    load_settings()
    if a.command == "demo":
        os.environ["DESIREPATH_TRAIL"] = ""
    ensure_key()
    if a.command != "demo" and not os.getenv("DESIREPATH_TRAIL"):
        ensure_trail()
        if OWN.exists():
            os.environ["DESIREPATH_TRAIL"] = str(OWN)
    if os.getenv("DESIREPATH_TRAIL"):
        print("Using your own trail. Run dora demo for the demo.")
    else:
        ensure_demo()
        print("Showing the demo: a made-up week. To use Dora on your own files, run dora and answer yes.")
    if a.command == "chat":
        from desirepath import cli
        return cli.main()
    from desirepath import web
    try:
        server = web.serve(a.port)
    except OSError:
        port_in_use(a.port)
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
