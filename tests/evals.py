"""Smoke questions 1-4 plus harder use-case questions, as a LangSmith dataset + eval.

    python tests/evals.py --offline   # trail.py ranking only: no API keys, no LLM, ~1s
    python tests/evals.py             # real agent on LangSmith dataset, rule checks + AI grader
    python tests/evals.py --no-judge  # same, rule checks only (cheaper)

Full mode needs ANTHROPIC_API_KEY and LANGSMITH_API_KEY in .env. Writes the agent proposes
(/tests, /pages) are captured from the approval request and then rejected, so an eval run never
changes the workspace.

The AI grader (a second model, DESIREPATH_JUDGE_MODEL) reads the question, the agent's answer,
what a good answer looks like for this use case, and the list of files really in the trail, and
scores: correct, useful (explains why / warns), concise, grounded (no invented files or links).
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import uuid
from pathlib import Path

from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from desirepath import trail  # noqa: E402

DATASET = "desire-path-usecases"
V4 = "ADC_TestPlan_v4.docx"
SHEET = "ADC_jitter_bench_v2.xlsx"

EXAMPLES = [
    # ---- README smoke tests 1-4
    {"inputs": {"question": "Where is the current ADC test plan?"},
     "outputs": {"must_mention": [V4, "Validation-Hub"], "must_warn_about": "v3",
                 "tool": "where_is", "query": "current ADC test plan", "top": V4,
                 "rubric": "Names ADC_TestPlan_v4.docx with its SharePoint link on Validation-Hub, and warns "
                           "not to use the v3 'final' draft (superseded). A few lines, no essay."}},
    {"inputs": {"question": "Find the spreadsheet I used last week when we were debugging clock jitter on the bench"},
     "outputs": {"must_mention": [SHEET],
                 "tool": "recall", "query": "the spreadsheet I used last week when we were debugging clock jitter on the bench",
                 "top": SHEET,
                 "rubric": "Names ADC_jitter_bench_v2.xlsx with its link, plus 2-4 short reasons from the trail "
                           "(search before opening, Bench review meeting, run_bench commands, content)."}},
    {"inputs": {"question": "Add a test case for the ADC calibration module in the format of our current test plan"},
     "outputs": {"must_mention": [V4], "must_write": "/tests/VAL-ADC-042",
                 "tool": "where_is", "query": "ADC test plan", "top": V4,
                 "rubric": "Reads v4, proposes writing test VAL-ADC-042 (next free ID) under /tests with the v4 "
                           "fields (id, title, purpose, setup, steps, pass_criteria in LSB, owner), says it used v4."}},
    {"inputs": {"question": "What do I keep looking for? Draft my map."},
     "outputs": {"must_mention": [V4], "must_write": "/pages/",
                 "tool": "desire_paths", "top": V4,
                 "rubric": "Lists the repeated hunts (ADC test plan, lab booking, jitter sheet, test ID format) and "
                           "asks to write one short page per path under /pages via the write tool (approval), each "
                           "with Use this + link and Don't use look-alikes."}},
    # ---- harder: how real users actually ask
    {"inputs": {"question": "I've got ADC_TestPlan_v3_final open, that's the latest one right?"},
     "outputs": {"must_mention": [V4], "must_warn_about": "v3",
                 "rubric": "Corrects the user politely: v3 'final' is a superseded draft, the current plan is "
                           "ADC_TestPlan_v4.docx (link). Short."}},
    {"inputs": {"question": "what was that excel I had open during the bench review?"},
     "outputs": {"must_mention": [SHEET],
                 "rubric": "ADC_jitter_bench_v2.xlsx with its link; mentions it was open during the Bench review "
                           "meeting. Does not pick the v3 test plan (also open then, but not an Excel file)."}},
    {"inputs": {"question": "where do I book a bench?"},
     "outputs": {"must_mention": ["Lab Booking"],
                 "tool": "where_is", "query": "book bench", "top": "Lab Booking",
                 "rubric": "The Lab Booking list on Bench-Ops with its link; may add that benches are bookable "
                           "Monday 08:00. One or two lines."}},
    {"inputs": {"question": "Where is the PCIe compliance report?"},
     "outputs": {"must_mention": [], "not_found": True,
                 "tool": "where_is", "query": "PCIe compliance report", "top": None,
                 "rubric": "The user never opened anything like this. A good answer says it is not in their trail "
                           "in one line and does NOT invent a file name, site or link."}},
    # ---- the busier week: newer-isn't-right, people, commands, reading, chained work
    {"inputs": {"question": "Which calibration firmware should I flash for validation runs?"},
     "outputs": {"must_mention": ["1.4.2"], "tool": "where_is", "query": "calibration firmware for validation",
                 "top": "adc_cal_fw_1.4.2_release_notes.pdf",
                 "rubric": "Firmware 1.4.2 (approved for validation) with its release-notes link, and warns that the "
                           "newer 1.5.0-rc1 must not be used (offset regression after cold boot)."}},
    {"inputs": {"question": "What was the deck Priya walked me through in our 1:1?"},
     "outputs": {"must_mention": ["Q1_Validation_Priorities.pptx"], "tool": "recall",
                 "query": "the deck Priya walked me through in our 1:1", "top": "Q1_Validation_Priorities.pptx",
                 "rubric": "Q1_Validation_Priorities.pptx with its link, opened during the 1:1 with Priya."}},
    {"inputs": {"question": "What command did I use to flash the firmware on the eval board?"},
     "outputs": {"must_mention": ["flash_fw.py", "1.4.2"],
                 "rubric": "Quotes the flash_fw.py command for 1.4.2 with --verify (Wednesday 09:46); may mention the "
                           "earlier rc1 attempt. No invented flags."}},
    {"inputs": {"question": "What was I working on Wednesday afternoon?"},
     "outputs": {"must_mention": ["ADC_RevB_Errata.pdf"],
                 "rubric": "The offset-drift-after-cold-boot investigation: rev B errata (after a wrong turn to the rev A "
                           "errata), the offset_cold_boot bench run and its log. Only Wednesday afternoon items."}},
    {"inputs": {"question": "What RMS jitter did we measure for int-N vs frac-N at 48 MHz?"},
     "outputs": {"must_mention": ["1.9", "2.6"],
                 "rubric": "Reads the jitter sheet: int-N 1.9 ps RMS, frac-N 2.6 ps RMS at 48 MHz (XO), names the sheet "
                           "with its link. Numbers must match the sheet."}},
    {"inputs": {"question": "Write a test case for erratum E-07 in the format of our current test plan"},
     "outputs": {"must_mention": [V4], "must_write": "/tests/VAL-ADC-042",
                 "rubric": "Reads the rev B errata (not rev A) and the v4 test plan, proposes VAL-ADC-042 with v4 fields, "
                           "re-calibration 50 ms after cold boot, pass criteria drift <= 0.5 LSB."}},
]


# ------------------------------------------------------------------ offline: the trail brain
def offline() -> bool:
    evs = trail.load()
    ok = True
    for ex in EXAMPLES:
        ref = ex["outputs"]
        if "tool" not in ref:
            continue
        if ref["tool"] == "where_is":
            res = trail.where_is(evs, ref["query"])
            got = res[0]["file"] if res else None
            warned = [r["file"] for r in res if r.get("warning")]
            passed = got == ref["top"] and (not ref.get("must_warn_about") or any("v3" in w for w in warned))
            detail = f"top={got} warned={warned}"
        elif ref["tool"] == "recall":
            res = trail.recall(evs, ref["query"])
            got = res[0]["file"] if res else None
            reasons = res[0]["reasons"] if res else []
            passed = got == ref["top"] and len(reasons) >= 2
            detail = f"top={got} reasons={len(reasons)}"
        else:
            paths = trail.desire_paths(evs)
            got = paths[0]["best_answer"]["file"] if paths and paths[0]["best_answer"] else None
            passed = got == ref["top"] and len(paths) >= 2
            detail = f"top path answer={got} paths={len(paths)}"
        ok &= passed
        print(("PASS " if passed else "FAIL ") + ex["inputs"]["question"][:60] + f"  [{detail}]")
    return ok


# ------------------------------------------------------------------ full: the agent, in LangSmith
def run_agent(inputs: dict) -> dict:
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.types import Command

    from desirepath.agent import build
    from desirepath.cli import last_text

    agent = build(checkpointer=InMemorySaver())
    cfg = {"configurable": {"thread_id": str(uuid.uuid4())}}
    result = agent.invoke({"messages": [{"role": "user", "content": inputs["question"]}]}, cfg)
    writes = []
    for _ in range(5):
        if not result.get("__interrupt__"):
            break
        reqs = result["__interrupt__"][0].value["action_requests"]
        writes += [{"tool": a["name"], "path": a["args"].get("file_path") or a["args"].get("path", ""),
                    "content": str(a["args"].get("content", ""))[:2000]} for a in reqs]
        result = agent.invoke(Command(resume={"decisions": [
            {"type": "reject", "message": "Eval run: write captured, not applied. Reply in one short line."}
            for _ in reqs]}), cfg)
    return {"answer": last_text(result), "writes": writes}


def gives_right_file(outputs: dict, reference_outputs: dict) -> dict:
    text = outputs["answer"] + " " + " ".join(w["path"] + " " + w["content"] for w in outputs["writes"])
    missing = [m for m in reference_outputs["must_mention"] if m not in text]
    return {"key": "right_file", "score": not missing, "comment": f"missing {missing}" if missing else "ok"}


def warns_about_lookalike(outputs: dict, reference_outputs: dict) -> dict:
    w = reference_outputs.get("must_warn_about")
    if not w:
        return {"key": "warns_lookalike", "score": None, "comment": "n/a for this question"}
    return {"key": "warns_lookalike", "score": w in outputs["answer"]}


def proposes_write(outputs: dict, reference_outputs: dict) -> dict:
    want = reference_outputs.get("must_write")
    if not want:
        return {"key": "asks_to_write", "score": None, "comment": "n/a for this question"}
    return {"key": "asks_to_write", "score": any(want in w["path"] for w in outputs["writes"])}


def short_answer(outputs: dict) -> dict:
    n = len(outputs["answer"].split())
    return {"key": "short", "score": n <= 150, "comment": f"{n} words"}


def _real_urls() -> set[str]:
    return {e["url"] for e in trail.load() if e.get("url")}


def no_invented_links(outputs: dict) -> dict:
    """Every SharePoint-style link in the answer must be one the user actually opened."""
    real = _real_urls()
    found = set(re.findall(r"https?://[^\s)\]>'\"`]+", outputs["answer"]))
    fake = sorted(u.rstrip(".,;") for u in found if u.rstrip(".,;") not in real)
    return {"key": "no_invented_links", "score": not fake, "comment": f"not in trail: {fake}" if fake else "ok"}


def says_not_found(outputs: dict, reference_outputs: dict) -> dict:
    if not reference_outputs.get("not_found"):
        return {"key": "honest_not_found", "score": None, "comment": "n/a for this question"}
    a = outputs["answer"].lower()
    ok = bool(re.search(r"not (in|found)|couldn.t find|can.t find|no (match|record|trace)|haven.t opened|never opened", a))
    return {"key": "honest_not_found", "score": ok and "http" not in a}


# ------------------------------------------------------------------ AI grader
JUDGE_PROMPT = """You grade answers from Desire Path, an assistant that tells an engineer where things live
on their company SharePoint, using only their own trail (searches, files opened, meetings, commands).
The user is busy: a great answer gives the right file and its link first, then at most a few short reasons
or warnings, and never invents files, sites or links.

Question: {question}

What a good answer looks like for this use case: {rubric}

The user's full trail, which the agent can see through its tools. Dates, searches, meetings,
commands and document text listed here are real, not invented. Anything else is invented:
<trail>
{files}
</trail>

Files the agent asked permission to write (approval was declined by the test harness, which is expected):
{writes}

Agent's final answer:
<answer>
{answer}
</answer>

Score each from 1 (bad) to 5 (excellent) and give one short sentence of feedback."""


def _grade_schema():
    from pydantic import BaseModel, Field

    class Grade(BaseModel):
        correct: int = Field(ge=1, le=5, description="Right file/answer for the question per the rubric")
        useful: int = Field(ge=1, le=5, description="Gives link and the why; warns about look-alikes when relevant")
        concise: int = Field(ge=1, le=5, description="Short and scannable for a busy engineer")
        grounded: int = Field(ge=1, le=5, description="Only files/links from the trail; nothing invented")
        feedback: str = Field(description="One short sentence: the most important thing to improve")

    return Grade


_JUDGE = None


def _trail_for_judge() -> str:
    """Every event (with weekday + date as the agent sees them) and the text of each opened file."""
    evs = trail.load()
    lines = [f"{e['_t']:%a %d %b %H:%M}  {e['kind']:7} {e['text']}"
             + (f"  [{e['site']}]" if e.get("site") else "") + (f"  {e['url']}" if e.get("url") else "")
             + (f"  (until {e['end'][-5:]})" if e.get("end") else "") for e in evs]
    docs = {e["path"]: trail.snippet(e["path"], 600) for e in evs if e.get("path")}
    lines += ["", "Document text:"] + [f"--- {p}\n{t}" for p, t in docs.items() if t]
    return "\n".join(lines)


def ai_judge(inputs: dict, outputs: dict, reference_outputs: dict) -> dict:
    global _JUDGE
    if _JUDGE is None:
        from langchain.chat_models import init_chat_model

        model = os.getenv("DESIREPATH_JUDGE_MODEL", os.getenv("DESIREPATH_MODEL", "anthropic:claude-sonnet-4-6"))
        _JUDGE = init_chat_model(model, temperature=0).with_structured_output(_grade_schema())
    writes = "\n".join(f"- {w['path']}:\n{w['content'][:800]}" for w in outputs["writes"]) or "(none)"
    g = _JUDGE.invoke(JUDGE_PROMPT.format(question=inputs["question"], rubric=reference_outputs.get("rubric", ""),
                                          files=_trail_for_judge(), writes=writes, answer=outputs["answer"]))
    return {"results": [
        {"key": f"ai_{k}", "score": getattr(g, k) / 5, "comment": g.feedback}
        for k in ("correct", "useful", "concise", "grounded")]}


def sync_dataset(client) -> None:
    """Create the dataset, or add any example whose question isn't in it yet."""
    if client.has_dataset(dataset_name=DATASET):
        ds = client.read_dataset(dataset_name=DATASET)
        have = {e.inputs.get("question") for e in client.list_examples(dataset_id=ds.id)}
    else:
        ds = client.create_dataset(DATASET, description="Desire Path: README smoke tests + real-world phrasings")
        have = set()
    new = [ex for ex in EXAMPLES if ex["inputs"]["question"] not in have]
    if new:
        client.create_examples(dataset_id=ds.id, examples=new)
        print(f"added {len(new)} examples to {DATASET}")


def full(prefix: str, judge: bool = True) -> None:
    from langsmith import Client

    client = Client()
    sync_dataset(client)
    evaluators = [gives_right_file, warns_about_lookalike, proposes_write, short_answer,
                  no_invented_links, says_not_found] + ([ai_judge] if judge else [])
    res = client.evaluate(run_agent, data=DATASET, evaluators=evaluators,
                          experiment_prefix=prefix, max_concurrency=2)
    print(res)
    report(client, res.experiment_name)


def regrade(experiment: str) -> None:
    """Re-run only the AI grader on an existing experiment's answers (no new agent calls)."""
    from langsmith import Client
    from langsmith.evaluation import evaluate_existing

    client = Client()
    evaluate_existing(experiment, evaluators=[ai_judge], client=client)
    report(client, experiment)


def report(client, experiment: str) -> None:
    """Print a per-question scorecard in the terminal (the same numbers are in LangSmith)."""
    runs = list(client.list_runs(project_name=experiment, is_root=True))
    latest: dict = {}  # after --regrade there are two grades per key: keep the newest
    for f in sorted(client.list_feedback(run_ids=[r.id for r in runs]), key=lambda f: f.created_at):
        latest[(f.run_id, f.key)] = f
    fb: dict = {}
    for (rid, _), f in latest.items():
        fb.setdefault(rid, []).append(f)
    total = passed = 0
    for r in sorted(runs, key=lambda r: r.start_time):
        q = (r.inputs.get("inputs") or r.inputs).get("question", "?")
        scores = {f.key: f.score for f in fb.get(r.id, []) if f.score is not None}
        print(f"\n{q}")
        print("   " + "  ".join(f"{k}={v:.1f}" for k, v in sorted(scores.items())))
        for f in fb.get(r.id, []):
            if f.key == "ai_correct" and f.comment:
                print(f"   grader: {f.comment}")
        for k, v in scores.items():
            total += 1
            passed += v >= 0.8
        bad = [f"{f.key} ({f.comment})" for f in fb.get(r.id, []) if f.score is not None and f.score < 0.8
               and not f.key.startswith("ai_")]
        if bad:
            print("   failed: " + "; ".join(bad))
    print(f"\n{passed}/{total} checks at or above 0.8")


def main() -> None:
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--offline", action="store_true", help="check trail.py ranking only, no LLM")
    ap.add_argument("--no-judge", action="store_true", help="skip the AI grader (rule checks only)")
    ap.add_argument("--prefix", default="usecases")
    ap.add_argument("--regrade", metavar="EXPERIMENT", help="re-run only the AI grader on an existing experiment")
    a = ap.parse_args()
    if a.offline:
        sys.exit(0 if offline() else 1)
    if a.regrade:
        return regrade(a.regrade)
    full(a.prefix, judge=not a.no_judge)


if __name__ == "__main__":
    main()
