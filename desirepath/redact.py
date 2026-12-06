"""Strip secrets out of commands and URLs before anything is stored in a doc or sent to an LLM."""
from __future__ import annotations

import getpass
import re
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

R = "[REDACTED]"
_PASSWORD = r"(?:password|passwd|passcode|passphrase|passwort|kennwort|pwd|pin|cvv|cvc)"

_PATTERNS = [
    # well-known token formats
    (re.compile(r"sk-(?:ant-|proj-)?[A-Za-z0-9_\-]{16,}"), R),
    (re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}"), R),
    (re.compile(r"xox[abprs]-[A-Za-z0-9\-]{10,}"), R),
    (re.compile(r"AKIA[0-9A-Z]{16}"), R),
    (re.compile(r"AIza[0-9A-Za-z_\-]{35}"), R),
    (re.compile(r"hf_[A-Za-z0-9]{20,}"), R),
    (re.compile(r"glpat-[A-Za-z0-9_\-]{16,}|lsv2_[a-z]{2}_[A-Za-z0-9_]{16,}"), R),
    (re.compile(r"(hooks\.slack\.com/services/)[A-Za-z0-9/]+"), r"\1" + R),
    # curl -u user:pass, docker login -p PASS, aws configure set aws_secret_access_key VALUE
    (re.compile(r"(\s(?:-u|--user)[\s=]*['\"]?[^\s:'\"]+:)[^\s'\"]+"), r"\1" + R),
    (re.compile(r"(\blogin\b.*?\s-p\s+)\S+"), r"\1" + R),
    (re.compile(r"(?i)(configure\s+set\s+\S*(?:key|token|secret)\S*\s+)\S+"), r"\1" + R),
    (re.compile(r"eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}"), R),  # JWT
    (re.compile(r"(?i)(bearer|token|basic)\s+[A-Za-z0-9_\-\.=:+/]{12,}"), r"\1 " + R),
    # KEY=value where the name looks secret (export FOO_TOKEN=..., --api-key=...)
    (re.compile(r"(?i)\b([A-Z0-9_\-]*(?:key(?!word|note|board)|token|secret|passw(?:or)?[dt]|kennwort|passphrase|passcode|pwd|credential|auth(?!or))"
                r"[A-Z0-9_\-]*)(['\"]?\s*[=:]\s*)(?:'[^']*'|\"[^\"]*\"|[^\s'\"]+)"), r"\1\2" + R),
    # --api-key VALUE, --password VALUE
    (re.compile(r"(?i)(--[a-z0-9\-]*(?:key|token|secret|password|passwd)[a-z0-9\-]*\s+)(?:'[^']*'|\"[^\"]*\"|[^\s'\"]+)"),
     r"\1" + R),
    # mysql -pSECRET, sshpass -p SECRET
    (re.compile(r"(\s-p)(?!\s*\d+\b)\S{3,}"), r"\1" + R),
    (re.compile(r"(sshpass\s+-p\s+)\S+"), r"\1" + R),
    (re.compile(r"(\becho\s+)[^|]+(\|\s*sudo\b)"), r"\1" + R + r" \2"),
    # user:pass@host in URLs / connection strings
    (re.compile(r"([a-z][a-z0-9+.\-]*://)[^/\s:@]+:[^/\s@]+@", re.I), r"\1" + R + "@"),
]

_SECRET_PARAMS = re.compile(r"(?i)(token|key|secret|sig|signature|code|password|auth|session|sid|state)")


def redact_text(s: str) -> str:
    for pat, repl in _PATTERNS:
        s = pat.sub(repl, s)
    home = str(Path.home())
    if home and home != "/":
        s = s.replace(home, "~")
    try:
        user = getpass.getuser()
        if len(user) > 2:
            s = re.sub(rf"\b{re.escape(user)}\b", "<user>", s)
    except Exception:
        pass
    return s


# documents are prose and tables, so a password can be a whole phrase or a column
_DOCUMENT = [
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S), R),
    (re.compile(rf"(?i)(\b\w*{_PASSWORD}s?\b['\"]?(?:\s*[:=]|\s+(?:is|ist|was)\b)[ \t]*)[^\n]+"), r"\1" + R),
    (re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){3,7}(?: ?[A-Z0-9]{1,3})?\b"), R),   # IBAN
]
_PASSWORD_COLUMN = re.compile(rf"(?im)(?:^|[,;\t|])[ \"]*(?:\w+[ _])?{_PASSWORD}s?[ \"]*(?:[,;\t|]|$)")
_LONG_NUMBER = re.compile(r"\b\d(?:[ -]?\d){12,18}\b")


def _card(m: re.Match) -> str:
    d = [int(c) for c in m.group() if c.isdigit()]
    luhn = sum(x if i % 2 == 0 else (2 * x - 9 if x > 4 else 2 * x) for i, x in enumerate(reversed(d)))
    return R if luhn % 10 == 0 else m.group()


def redact_document(s: str) -> str:
    """Document text on its way to the model. A table or list with a password column is withheld whole."""
    if _PASSWORD_COLUMN.search(s):
        return "(Not shown: this file looks like a list of passwords.)"
    for pat, repl in _DOCUMENT:
        s = pat.sub(repl, s)
    for pat, repl in _PATTERNS:
        s = pat.sub(repl, s)
    return _LONG_NUMBER.sub(_card, s)


def redact_url(url: str) -> str:
    try:
        p = urlparse(url)
    except ValueError:
        return R
    q = [(k, R if _SECRET_PARAMS.search(k) else v) for k, v in parse_qsl(p.query, keep_blank_values=True)]
    netloc = p.netloc.split("@")[-1]
    return redact_text(urlunparse((p.scheme, netloc, p.path, p.params, urlencode(q, safe="[]/:"), "")))
