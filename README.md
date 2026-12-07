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
- **LangSmith** (optional): runs can be traced, and `evals.py` scores the agent on use-case questions
  with rule checks and an AI grader.

It ships with a fictional demo world, **Halvard Semiconductors**: one week in the life of
Maya, a validation engineer, plus a fake intranet. Nothing in it is real.

## Quick start

You need [uv](https://docs.astral.sh/uv/getting-started/installation/) (it brings its own Python) and either an AI app
that supports MCP, such as the Claude or ChatGPT desktop app, or a [Claude API key](https://platform.claude.com/settings/keys) or a [Gemini API key](https://aistudio.google.com/apikey). The same commands are meant for macOS and Windows, but Windows is not tested yet.
For a step-by-step guide, see the [website](https://kushagr2602.github.io/desire-path/#run).

```bash
uv tool install --python 3.13 "desirepath @ https://github.com/kushagr2602/desire-path/archive/refs/heads/main.zip"
dora
```

Dora asks for your key, offers to build a trail from your last 7 days, and opens in your browser, ready for your own
questions. Nothing is read from your laptop until you say yes. To look around with made-up data first, run `dora demo`.

The key is never saved, so Dora asks at each start.
To skip the question, set the `ANTHROPIC_API_KEY` or `GOOGLE_API_KEY` environment variable, for example from your password manager.

| Command | What it does |
| --- | --- |
| `dora` | Opens Dora on your own trail. The first start offers to build it, later ones to refresh it after a day |
| `dora demo` | Opens the demo |
| `dora collect` | Rebuilds your trail, or adds to one that keeps going, with options such as `--days 14` or a calendar file |
| `dora log on`, `dora log off` | Keeps adding to your trail, or stops |
| `dora connect` | Sets up Dora inside an AI app you already have |
| `dora chat` | Chat in the terminal, approve writes with y/n |

If your terminal can't find `dora`, run `uv tool update-shell` and open a new terminal.

To update, run the install command again with `--reinstall`. To remove Dora, run
`uv tool uninstall desirepath` and delete the `.desirepath` folder in your home folder.

### Use it inside your AI app, with no API key

`dora connect` builds your trail if you say yes, offers to add your calendar, then shows how to add Dora to the Claude desktop app, the ChatGPT desktop
app or any other app that supports [MCP](https://modelcontextprotocol.io). The app starts `dora mcp`, which can search your
trail and read files in it, and can't write. What it finds goes to the company behind that app.

### Questions to try

On your own trail: *Which version of my CV did I open last?*, *What was I working on Thursday?*,
*Which paper was I reading on Tuesday night?*, *What do I keep looking for?*

In the demo, the sidebar has all of these, grouped by what they show:

| Question | What Dora does |
| --- | --- |
| *Which calibration firmware should I flash for validation runs?* | Picks the approved release and skips the release candidate that says "do not use for validation" |
| *I've got ADC_TestPlan_v3_final open, that's the latest one right?* | Says no, and points to v4 |
| *What was the deck Priya walked me through in our 1:1?* | Matches the meeting time to the file Maya opened during it |
| *What command did I use to flash the firmware on the eval board?* | Finds it in shell history |
| *What was I working on Wednesday afternoon?* | Reads the raw trail for that day |
| *Write a test case for erratum E-07 in the format of our current test plan* | Reads two documents, then asks before writing the file |
| *Where is the PCIe compliance report?* | "Not in your trail": it never invents a file |

**Gemini** is new here and not yet tested with a real key. It has a free tier, but on free keys Google may use what Dora
sends to improve its products, and people may review it. In the EEA, the UK and Switzerland, Google's
[terms](https://ai.google.dev/gemini-api/terms) allow only paid keys for apps like this one.

**Cost:** about 1 to 3 cents a question with Claude in our tests, on your own key. The default model is set
in `agent.py` and can be changed with `DESIREPATH_MODEL` in the [settings](#settings).

## Real mode: your own trail

Dora builds your trail from your own computer the first time you run `dora`. The trail stays on your
machine. When you ask something, your question, the matching parts of your trail and the text of any
document Dora opens go to Anthropic or Google, whichever key you use (and to LangSmith, only if you turn tracing on).

```bash
dora                        # offers to build or refresh your trail, then opens
dora collect --days 14      # go back further
```

The first trail covers your last 7 days. Dora then asks once if it may keep going. If you say yes, it adds new activity every
15 minutes while Dora or your connected AI app is open, catches up on the time in between, and keeps older days until you
delete them. `dora log off` stops it. Lines you delete from the file are not added again, unless you run `dora collect`.

| Signal | macOS | Windows |
| --- | --- | --- |
| Browser history | Chrome, Edge, Arc, Brave, Safari, Firefox | Chrome, Edge |
| Files you opened | Spotlight (Documents, Desktop, Downloads, OneDrive/SharePoint sync folders) | Office recent files (including SharePoint links) and Recent Items |
| Calendar | `.ics` export, or macOS Calendar via `brew install ical-buddy` | Outlook desktop, or `.ics` export |
| Calendar, any OS | Google Calendar, Outlook.com or iCloud through a private link: click **Connect your calendar** in Dora, or run `dora connect` | same |
| Terminal | zsh, bash, fish history | not yet |

What it keeps, and what it doesn't:

- **Work only by default.** Pages are kept only from work and docs sites (SharePoint, Confluence,
  GitHub, Stack Overflow, docs pages…). Web searches are kept only if they led to one of those
  pages. YouTube, news and shopping are dropped. `DESIREPATH_KEEP_ALL=1` keeps everything.
- **Secrets are filtered.** Common token and password formats in URLs, commands and meeting titles are
  redacted, and so are passwords, card numbers and IBANs in documents before the AI sees them. Saved browser passwords
  are never opened. Password managers, sign-in pages, hidden files and files named like keys and passwords are skipped.
  Filters miss things: a password written with no label can get through.
- **Yours to check.** The trail is one readable file. Look it over before you use it or show it to anyone.

Safari history needs Full Disk Access for your terminal (System Settings > Privacy & Security).

In real mode, ask about things you actually did: *"what did I search about X?"*, *"which model
was I looking at on Y?"*, *"what was I doing on Sunday night?"*. If your browsing is in another
language, Dora retries with the words translated.

### Where your data lives

Everything is plain files in the `.desirepath` folder in your home folder, which only your account can
open on macOS. Set `DESIREPATH_HOME` to use another folder.

| Path | What's in it |
| --- | --- |
| `settings.txt` | Your settings and calendar link, if you have any. No API keys |
| `data/logged.json` | Up to when each source was read, so nothing is added twice |
| `data/trail.json` | The demo trail (Maya's week), rebuilt when it gets old |
| `data/trail.real.json` | Your own trail. Restart Dora after refreshing it |
| `workspace/intranet/` | The demo world's fake documents |
| `workspace/pages/` | "Where to find it" pages Dora writes, after you approve |
| `workspace/tests/` | Test cases Dora writes, after you approve |

Dora can read files in your trail and in `workspace/`, and write only to the last two folders. Delete `workspace/pages/*.md` and
`workspace/tests/*.md` to start fresh.

## Settings

Put the `DESIREPATH_` settings in `.desirepath/settings.txt`, one per line, for example `DESIREPATH_KEEP_ALL=1`.
The API keys and other `LANGSMITH_` settings are read only from environment variables.

| Setting | Default | What it does |
| --- | --- | --- |
| `ANTHROPIC_API_KEY` or `GOOGLE_API_KEY` | asked at start | Claude or Gemini, for the agent. Claude is used if both are set |
| `LANGSMITH_API_KEY`, `LANGSMITH_TRACING`, `LANGSMITH_PROJECT` | off | Traces, Studio and evals. Set `LANGSMITH_TRACING=true` to send traces |
| `LANGSMITH_ENDPOINT` | US region | Set to the EU endpoint for EU LangSmith accounts |
| `DESIREPATH_LOG` | asked once | `1` keeps adding to your trail. Set it with `dora log on` and `dora log off` |
| `DESIREPATH_MODEL` | see `agent.py` | The model Dora uses |
| `DESIREPATH_JUDGE_MODEL` | same as above | The model that grades answers in `evals.py` |
| `DESIREPATH_TRAIL` | your trail, else the demo | Path to another trail |
| `DESIREPATH_CALENDAR` | `auto` | `feed` (iCal links), `local` (Outlook / macOS Calendar) or `none` |
| `DESIREPATH_ICS_URLS` | empty | Private iCal links, comma separated. **Connect your calendar** fills this in. Treat them like passwords |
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
| `desirepath/app.py`, `home.py` | The `dora` command, and where it keeps files |
| `tests/` | Not installed. Security checks, and use-case questions, rule checks and the AI grader (LangSmith) |

## Contributing

We'd love more contributors! Ideas, places to start and developer setup are in
[CONTRIBUTING.md](https://github.com/kushagr2602/desire-path/blob/main/CONTRIBUTING.md).

## Credits

Built in one evening at the LangChain Hackathon (December 2026), where it took **3rd place**,
by [Kushagr Gupta](https://github.com/kushagr2602) and Hemant Parakh.

## License

[MIT](LICENSE)
