"""The `dora` command.

    dora            open Dora on your own trail (the first start offers to build it)
    dora demo       open the demo: Maya's made-up week
    dora collect    rebuild your trail with options (dora collect --help)
    dora chat       chat in the terminal
    dora log on     keep adding to your trail (dora log off stops it)
    dora connect    use Dora inside Claude, ChatGPT or another AI app, with no API key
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


def yes(question: str) -> bool:
    try:
        return input(f"{question} [Y/n] ").strip().lower() in ("", "y", "yes")
    except EOFError:   # no one at the keyboard: never collect without an answer
        return False


# provider: name people know, environment variable, default model, how its keys start
PROVIDERS = {
    "anthropic": ("Claude", "ANTHROPIC_API_KEY", "anthropic:claude-sonnet-4-6", ("sk-ant-",)),
    "google_genai": ("Gemini", "GOOGLE_API_KEY", "google_genai:gemini-4-hydrogen", ("AIza", "AQ.")),
}
GEMINI_NOTE = ("\nAbout free Gemini keys: Google may use your questions, and the parts of your trail and files that go\n"
               "with them, to improve its products, and people may review them. In the EEA, the UK and Switzerland,\n"
               "Google allows only paid keys for apps like this one. https://ai.google.dev/gemini-api/terms")


def provider_of(key: str) -> str | None:
    return next((p for p, (*_, starts) in PROVIDERS.items() if key.startswith(starts)), None)


def ensure_key() -> str:
    """Returns the name of the AI in use. The key lives in this process only. Dora never writes it to disk."""
    if os.getenv("GEMINI_API_KEY"):
        os.environ.setdefault("GOOGLE_API_KEY", os.environ["GEMINI_API_KEY"])
    chosen = os.getenv("DESIREPATH_MODEL", "").split(":")[0]
    if chosen and chosen not in PROVIDERS:
        return chosen   # someone set up another model, with its own key
    ready = [p for p in PROVIDERS if os.getenv(PROVIDERS[p][1]) and chosen in ("", p)]
    if ready:
        provider = ready[0]
        if provider == "google_genai":
            print(GEMINI_NOTE)
    else:
        print("Dora needs a key for the AI that answers you. Either of these works:\n"
              "  Claude   https://platform.claude.com/settings/keys   about 1 to 3 cents a question\n"
              "  Gemini   https://aistudio.google.com/apikey          has a free tier, with limits on use and privacy\n"
              "Step by step: https://kushagr2602.github.io/desire-path/#key\n"
              "The key is not saved. To skip this question, set ANTHROPIC_API_KEY or GOOGLE_API_KEY before you start Dora.")
        key = getpass.getpass("Paste your key here (it stays hidden): ").strip()
        if not key:
            sys.exit("No key entered. Run dora again when you have one.")
        provider = provider_of(key)
        if not provider:
            sys.exit("That doesn't look like a Claude key (starts with sk-ant-) or a Gemini key (starts with AIza or AQ.).\n"
                     "Copy the whole key and run dora again.")
        if provider == "google_genai":
            print(GEMINI_NOTE)
            if not yes("Use this Gemini key?"):
                sys.exit("Nothing was sent. Run dora again with another key.")
        os.environ[PROVIDERS[provider][1]] = key
    if chosen != provider:
        os.environ["DESIREPATH_MODEL"] = PROVIDERS[provider][2]
    return PROVIDERS[provider][0]


def build_trail() -> None:
    from desirepath import collect
    sys.argv = ["dora collect"]
    try:
        collect.main()
    except SystemExit as e:
        print(e)


def ensure_trail(ai: str) -> None:
    """Dora works on the user's own trail. Nothing is read from the laptop before they say yes."""
    if not OWN.exists():
        print("\nDora finds your files from your last 7 days on this laptop: work pages and searches in your\n"
              "browser, files you opened, terminal commands and meetings. The trail stays in a file here.\n"
              f"When you ask something, the matching parts go to {ai}.")
        if yes("Build your trail now?"):
            build_trail()
    elif not log_on():
        days = (datetime.now() - datetime.fromtimestamp(OWN.stat().st_mtime)).days
        if days and yes(f"Your trail is {days} day{'s' if days > 1 else ''} old. Replace it with your last 7 days?"):
            build_trail()
    ensure_log()


def log_on() -> bool:
    from desirepath import log
    return log.on()


def set_log(keep: bool) -> None:
    from desirepath import log
    log.switch(keep)
    print("Your trail keeps going. To stop: dora log off" if keep else
          "Dora adds nothing new to your trail on its own. What is in it stays. To keep it going: dora log on")


def ensure_log() -> None:
    """Going on beyond the first 7 days is a question of its own, asked once."""
    from desirepath import log
    if not OWN.exists():
        return
    if log.setting() is None:
        print("\nYour trail can keep going. Dora then adds what you do next, every 15 minutes while Dora or your AI app is\n"
              "open, and catches up when you open it again. Older days stay in the file on this laptop until you delete them.")
        set_log(yes("Keep your trail going?"))
    if log.on():
        try:
            n = log.catch_up()
            print(f"Your trail is up to date ({n} new)." if n > 0 else "Your trail is up to date.")
        except Exception as e:
            print(f"Could not update your trail ({type(e).__name__}). Check the file: {OWN}")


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
    if sys.argv[1:2] == ["log"]:
        if sys.argv[2:] not in (["on"], ["off"]):
            sys.exit(f"Your trail {'keeps going' if log_on() else 'is not being added to'}. To change it: dora log on, or dora log off")
        return set_log(sys.argv[2] == "on")
    if sys.argv[1:] in (["connect"], ["mcp"]):   # the AI app brings its own AI, so no key
        from desirepath import connect
        load_settings()
        if sys.argv[1] == "mcp":
            os.environ["DESIREPATH_TRAIL"] = os.getenv("DESIREPATH_TRAIL") or str(OWN)
            from desirepath import log
            server = connect.server()
            log.start()
            return server.run()
        ensure_trail("the AI app you connect")
        if not OWN.exists():
            sys.exit("Dora needs a trail to search. Run dora connect again when you want to build one.")
        return connect.main(yes, os.getenv("DESIREPATH_TRAIL") or str(OWN))
    ap = argparse.ArgumentParser(prog="dora", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", nargs="?", choices=["demo", "collect", "chat", "connect", "log"])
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
    ai = ensure_key()
    if a.command != "demo" and not os.getenv("DESIREPATH_TRAIL"):
        ensure_trail(ai)
        if OWN.exists():
            os.environ["DESIREPATH_TRAIL"] = str(OWN)
    if os.getenv("DESIREPATH_TRAIL"):
        print("Using your own trail. Run dora demo for the demo.")
        from desirepath import log
        log.start()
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
