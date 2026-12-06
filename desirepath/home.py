"""Where Dora keeps settings, trails and the files it writes."""
import os
from pathlib import Path

from dotenv import dotenv_values

_CHECKOUT = Path(__file__).resolve().parent.parent
if os.getenv("DESIREPATH_HOME"):
    ROOT = Path(os.environ["DESIREPATH_HOME"]).expanduser().resolve()
elif (_CHECKOUT / "pyproject.toml").exists():   # running from a git checkout
    ROOT = _CHECKOUT
else:                                           # installed app: never write next to the code
    ROOT = Path.home() / ".desirepath"
ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
SETTINGS = ROOT / "settings.txt"   # optional, one NAME=value per line


def load_settings() -> None:
    """Only Dora's own options come from the file. API keys come from the environment and are never stored."""
    for name, value in dotenv_values(SETTINGS).items():
        if name.startswith("DESIREPATH_") and value is not None:
            os.environ.setdefault(name, value)
