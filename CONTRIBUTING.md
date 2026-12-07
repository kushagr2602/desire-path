# Contributing

We'd love more contributors! Desire Path started as a one-evening hackathon project, and there
is plenty left to build. Open an issue to share an idea or report a bug, or send a pull request.

Good places to start:

- **More signals:** Linux file history, terminal history on Windows (PowerShell), more browsers
- **Calendar:** meetings that repeat monthly, and reading macOS Calendar without a link
- **Ranking:** smarter matching in `trail.py`, for example across languages
- **The demo page:** accessibility, a phone layout, new views of the trail
- **Evals:** more real-world questions in `tests/evals.py`

To work on the code:

```bash
git clone https://github.com/kushagr2602/desire-path && cd desire-path
uv venv && uv pip install -e .
uv run --no-project python tests/test_security.py      # security rules, no keys
uv run --no-project python tests/test_calendar.py      # meeting times, no keys
uv run --no-project python tests/test_connect.py       # Dora inside another AI app, no keys
uv run --no-project python tests/test_trail.py         # everyday questions, no keys
uv run --no-project python tests/test_log.py           # a trail that keeps going, no keys
uv run --no-project python tests/evals.py --offline    # ranking, no keys
```

A checkout keeps its trails in the project folder. For development, copy `.env.example` to `.env`, add your key,
and start Dora with `uv run --no-project --env-file .env dora`.
Run all six checks before a pull request. `tests/evals.py` without `--offline` runs 14 questions in
[LangSmith](https://smith.langchain.com/) with an AI grader. For LangSmith Studio, `uv pip install "langgraph-cli[inmem]"`
and run `langgraph dev`. Opening the page with `/?autoplay` plays the demo questions for screen recordings.

Packages are pinned in `requirements.txt`, made from `requirements.in`. Please keep the demo world fictional, and never
commit a real trail or `.env`.
