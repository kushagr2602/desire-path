# Desire Path

<p align="center"><img src="docs/dora.svg" width="640" alt="Dora, the Desire Path agent, following a worn trail across the lawn to the right file"></p>

**Search needs the name. Desire Path remembers the why.**

> 🥉 **3rd place at the LangChain Hackathon** (December 2026)

You know the file exists. You opened it last week, during the bench review, right after
searching for "jitter". But you can't remember what it was called, and SharePoint search
keeps offering you `ADC_TestPlan_v3_final.docx` (which is not final).

Desire Path reads your own *trail*: the searches you ran, the pages and files you opened,
the commands you typed, the meetings you were in. Its agent, **Dora**, answers questions like:

- *"Where is the current ADC test plan?"* → the right file and its link, plus a warning about
  the look-alike drafts you opened and then kept searching past
- *"Find the spreadsheet I used last week when we were debugging clock jitter"* → the file,
  with the reasons it matches (what you searched before opening it, the meeting, the commands)
- *"What do I keep looking for?"* → the things you hunt for again and again, drafted as
  "where to find it" pages
- *"Write a test case in the format of our current test plan"* → reads the right document,
  follows its conventions, and asks before writing anything

The name comes from urban planning: a *desire path* is the trail people wear into the grass
where the sidewalk should have been.

## How it works

- **The trail brain** (`trail.py`, plain Python, no AI): ranks files by how your hunts actually
  ended. A file that ended a search beats one you opened and then kept searching past; files
  whose own text says "superseded" or "draft" are pushed down and flagged.
- **The agent** (`agent.py`): a [LangChain Deep Agent](https://github.com/langchain-ai/deepagents)
  on Claude, with five tools over the trail. It can only read files that are in your trail, and
  every write (test cases, map pages) pauses for your approval.
- **LangSmith**: every run is traced, and `evals.py` scores the agent on use-case questions
  with rule checks and an AI grader.

It ships with a fictional demo world, **Halvard Semiconductors**: one week in the life of
Maya, a validation engineer, plus a fake intranet. Nothing in it is real.

## Quick start

You need Python 3.11+ and an [Anthropic API key](https://console.anthropic.com/). A
[LangSmith](https://smith.langchain.com/) key is optional (for traces, Studio and evals).

macOS / Linux:

```bash
git clone https://github.com/kushagr2602/desire-path && cd desire-path
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # then add your keys
python -m desirepath.seed       # builds the demo trail and fake intranet
python -m desirepath.web        # open http://127.0.0.1:8765
```

Windows (PowerShell):

```powershell
git clone https://github.com/kushagr2602/desire-path; cd desire-path
python -m venv .venv; .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env     # then add your keys
python -m desirepath.seed
python -m desirepath.web        # open http://127.0.0.1:8765
```

Open the page through the server address, not by double-clicking `web.html`.

### Questions to try

The sidebar on the demo page has all of these, grouped by what they show:

| Question | What Dora does |
| --- | --- |
| *Which calibration firmware should I flash for validation runs?* | Picks the approved release and skips the release candidate that says "do not use for validation" |
| *I've got ADC_TestPlan_v3_final open, that's the latest one right?* | Says no, and points to v4 |
| *What was the deck Priya walked me through in our 1:1?* | Matches the meeting time to the file Maya opened during it |
| *What command did I use to flash the firmware on the eval board?* | Finds it in shell history |
| *What was I working on Wednesday afternoon?* | Reads the raw trail for that day |
| *Write a test case for erratum E-07 in the format of our current test plan* | Reads two documents, then asks before writing the file |
| *Where is the PCIe compliance report?* | "Not in your trail": it never invents a file |

Other ways to run it:

| Command | What it does |
| --- | --- |
| `python -m desirepath.cli` | Chat with Dora in the terminal, approve writes with y/n |
| `langgraph dev` | The same agent in LangSmith Studio (graph view, tool calls, approvals) |
| `python -m desirepath.evals --offline` | Check the ranking on the demo questions. No keys, no AI calls |
| `python -m desirepath.evals` | Run the agent on 14 use-case questions in LangSmith, with an AI grader |
| `/?autoplay` on the demo page | Plays the demo questions by itself, for screen recordings |

If your LangSmith account is in the EU region, add
`LANGSMITH_ENDPOINT=https://eu.api.smith.langchain.com` to `.env`.

**Cost:** each question is a few Claude calls on your own API key. The default model is set
in `agent.py` and can be changed with `DESIREPATH_MODEL` in `.env`.

## Real mode: your own trail

Desire Path can also build a trail from your own computer. Everything stays on your machine
except the questions you send to the AI (and LangSmith traces, if tracing is on).

```bash
python -m desirepath.collect --days 7          # macOS or Windows, auto-detected
DESIREPATH_TRAIL=data/trail.real.json python -m desirepath.web
```

On Windows: `$env:DESIREPATH_TRAIL = "data/trail.real.json"; python -m desirepath.web`

| Signal | macOS | Windows |
| --- | --- | --- |
| Browser history | Chrome, Edge, Arc, Brave, Safari, Firefox | Chrome, Edge |
| Files you opened | Spotlight (Documents, Desktop, Downloads, OneDrive/SharePoint sync folders) | Office recent files (including SharePoint links) and Recent Items |
| Calendar | `.ics` export, or macOS Calendar via `brew install ical-buddy` | Outlook desktop, or `.ics` export |
| Calendar, any OS | Google Calendar, Outlook.com or iCloud through a private iCal link in `DESIREPATH_ICS_URLS` | same |
| Terminal | zsh, bash, fish history | not yet |

What it keeps, and what it doesn't:

- **Work only by default.** Pages are kept only from work and docs sites (SharePoint, Confluence,
  GitHub, Stack Overflow, docs pages…). Web searches are kept only if they led to one of those
  pages. YouTube, news and shopping are dropped. `DESIREPATH_KEEP_ALL=1` keeps everything.
- **Secrets are never read.** Tokens and passwords in URLs and commands are redacted, and files
  like `.env`, keys and credentials are never collected or opened.
- **Never committed.** The trail is written to `data/trail.real.json`, which is gitignored.
  Check it before showing it to anyone.

Safari history needs Full Disk Access for your terminal (System Settings > Privacy & Security).

In real mode, ask about things you actually did: *"what did I search about X?"*, *"which model
was I looking at on Y?"*, *"what was I doing on Sunday night?"*. If your browsing is in another
language, Dora retries with the words translated.

### Where your data lives

Everything is plain files inside the project folder:

| Path | What's in it |
| --- | --- |
| `data/trail.json` | The demo trail (Maya's week), made by `seed.py` |
| `data/trail.real.json` | Your own trail, made by `collect.py`. A snapshot: run `collect` again to refresh it, then restart the server |
| `workspace/intranet/` | The demo world's fake documents |
| `workspace/pages/` | "Where to find it" pages Dora writes, after you approve |
| `workspace/tests/` | Test cases Dora writes, after you approve |

Dora can only read and write inside `workspace/`. Delete `workspace/pages/*.md` and
`workspace/tests/*.md` to start fresh.

## Settings (`.env`)

| Setting | Default | What it does |
| --- | --- | --- |
| `ANTHROPIC_API_KEY` | required | Claude, for the agent |
| `LANGSMITH_API_KEY`, `LANGSMITH_TRACING`, `LANGSMITH_PROJECT` | optional | Traces, Studio and evals |
| `LANGSMITH_ENDPOINT` | US region | Set to the EU endpoint for EU LangSmith accounts |
| `DESIREPATH_MODEL` | see `agent.py` | The model Dora uses |
| `DESIREPATH_JUDGE_MODEL` | same as above | The model that grades answers in `evals.py` |
| `DESIREPATH_TRAIL` | demo trail | Path to another trail, e.g. `data/trail.real.json` |
| `DESIREPATH_CALENDAR` | `auto` | `feed` (iCal links), `local` (Outlook / macOS Calendar) or `none` |
| `DESIREPATH_ICS_URLS` | empty | Private iCal links, comma separated. Treat them like passwords |
| `DESIREPATH_KEEP_ALL` | off | Keep personal browsing too |

## Project layout

| File | What it does |
| --- | --- |
| `desirepath/trail.py` | The trail brain: context cards, `where_is`, `recall`, `desire_paths`. Plain Python |
| `desirepath/tools.py` | The agent's tools, wrapping `trail.py` |
| `desirepath/agent.py` | The Deep Agent: model, tools, prompt, write permissions with human approval |
| `desirepath/web.py`, `web.html` | The demo page: trail map, Dora's answer, the hunt without Dora |
| `desirepath/cli.py` | Terminal chat |
| `desirepath/seed.py` | The fictional demo world |
| `desirepath/collect.py`, `collectors.py` | Real mode: builds a trail from your computer |
| `desirepath/redact.py` | Strips secrets from commands and URLs |
| `desirepath/evals.py` | Use-case questions, rule checks and the AI grader (LangSmith) |

## Contributing

We'd love more contributors! Desire Path started as a one-evening hackathon project, and there
is plenty left to build. Open an issue to share an idea or report a bug, or send a pull request.

Good places to start:

- **More signals:** Linux file history, terminal history on Windows (PowerShell), more browsers
- **Calendar:** an easier macOS Calendar setup, without `icalBuddy`
- **Ranking:** smarter matching in `trail.py`, for example across languages
- **The demo page:** accessibility, a phone layout, new views of the trail
- **Evals:** more real-world questions in `evals.py`

Before a pull request, run `python -m desirepath.evals --offline` (no keys needed) and make
sure it still passes. Please keep the demo world fictional, and never commit a real trail or `.env`.

## Credits

Built in one evening at the LangChain Hackathon (December 2026), where it took **3rd place**,
by [Kushagr Gupta](https://github.com/kushagr2602) and Hemant Parakh.

## License

[MIT](LICENSE)
