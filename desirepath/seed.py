"""Demo world: Halvard Semiconductors (fictional). Maya's last week + a fake SharePoint.

Run:  python -m desirepath.seed
Writes data/trail.json (her trail) and workspace/intranet/** (text extracts of the files).
Dates are relative to today, so "last week" always means last week.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TENANT = "https://halvard.sharepoint.com/sites"

# ---- the fake SharePoint: path -> extracted text ------------------------------------
FILES = {
    "Validation-Hub/Test Plans/ADC/ADC_TestPlan_v4.docx": """ADC Test Plan v4 (current, approved 2026-11-02)
Owner: Mixed-Signal Validation
Applies to: ADC calibration module, rev B silicon

Test ID format: VAL-ADC-<nnn>  (three digits, next free ID after the last one listed)
Every test case has: id, title, purpose, setup, steps, pass_criteria, owner

Existing test cases (last ID: VAL-ADC-041)
- VAL-ADC-039  Gain calibration at 25 C
- VAL-ADC-040  Gain calibration at 125 C
- VAL-ADC-041  Offset calibration after cold boot

Bench: ADC eval board, 48 MHz reference clock, calibration firmware build.
Pass criteria are stated in LSB.""",
    "Test-Engineering/Shared Documents/ADC_TestPlan_v3_final.docx": """ADC Test Plan v3 FINAL
DRAFT - superseded by v4 on Validation-Hub. Do not use.
Test ID format: ADC-TC-<nn> (old format)""",
    "Mixed-Signal-Lab/Documents/ADC_Cal_TestPlan_v1.docx": """ADC Calibration Test Plan v1 (2023)
Outdated. Rev A silicon only.""",
    "Validation-Hub/Templates/Test Plan Template (2023).docx": """Test plan template (2023). Generic, no ADC content.""",
    "Validation-Hub/SitePages/Validation-Conventions.aspx": """Validation conventions
Test IDs: VAL-<block>-<nnn>, for example VAL-ADC-041.
Pass criteria always in measurable units (LSB, ps, dB).""",
    "Bench-Ops/Shared Documents/Jitter/ADC_jitter_bench_v2.xlsx": """Sheet 'Jitter'
clock_source,pll_config,ref_clock_mhz,rms_jitter_ps
XO,int-N,48,1.9
XO,frac-N,48,2.6
TCXO,int-N,48,1.4
Notes: frac-N spur at 3.1 MHz offset, see bench review 2026-11 notes""",
    "PLL-Design/Documents/Clock_config_notes.docx": """Clock config notes
PLL lock time with 48 MHz reference, frac-N vs int-N comparison.""",
    "Bench-Ops/Lists/Lab Booking.aspx": """Lab booking calendar (current). Owner: Bench Ops.
Bench 3 and 4 bookable Monday 08:00. Bookings open 7 days ahead, max 4 hours per slot.""",
    # ---- firmware: the newest build is NOT the one to use
    "Firmware-Releases/ADC/adc_cal_fw_1.5.0-rc1_notes.pdf": """ADC calibration firmware 1.5.0-rc1 (release candidate)
Do not use for validation runs: known offset regression after cold boot (FW-312). Use 1.4.2.
New: faster gain trim, experimental temperature compensation.""",
    "Firmware-Releases/ADC/adc_cal_fw_1.4.2_release_notes.pdf": """ADC calibration firmware 1.4.2 (approved for validation, current)
Image: adc_cal_fw_1.4.2.bin. Flash with: python flash_fw.py --board <evb> --image adc_cal_fw_1.4.2.bin --verify
Fixes: gain trim overflow at 125 C. Owner: Firmware team (Jonas Weber).""",
    # ---- errata: rev A look-alike vs the rev B sheet that matters
    "Mixed-Signal-Lab/Errata/ADC_RevA_Errata.pdf": """ADC errata, rev A silicon. Archived: rev A only, not valid for rev B.
E-02 reference buffer startup glitch.""",
    "Validation-Hub/Errata/ADC_RevB_Errata.pdf": """ADC errata, rev B silicon (current)
E-07 Offset drift after cold boot: offset can drift up to 3 LSB in the first 50 ms after power-up.
Workaround: re-run offset calibration 50 ms after cold boot. Verify drift <= 0.5 LSB after workaround.
E-08 Gain error +0.2% above 120 C. Workaround: firmware 1.4.2 gain trim.""",
    "Bench-Ops/Shared Documents/Offset/offset_cold_boot_log.csv": """cycle,delay_ms,offset_lsb
1,0,2.9
1,50,0.3
2,0,3.1
2,50,0.4
summary: drift 2.9-3.1 LSB at 0 ms, <= 0.4 LSB after 50 ms recalibration""",
    # ---- the 1:1 deck
    "Validation-Hub/Planning/Q1_Validation_Priorities.pptx": """Q1 validation priorities (Priya Raman, validation lead)
1. Close ADC rev B erratum E-07 with a test case in the v4 test plan.
2. Int-N jitter under 2 ps RMS at 48 MHz.
3. Move every test ID to the VAL-<block>-<nnn> format.""",
    # ---- noise: a normal week has nothing to do with ADCs
    "Halvard-Intranet/SitePages/Canteen.aspx": """Canteen menu week 48. Monday: lentil curry. Friday: fish and chips.""",
    "HR/Policies/Travel_Expense_Policy_2026.pdf": """Travel expense policy 2026. Hotels up to 140 EUR per night. Claims within 30 days.""",
    "Team-Mixed-Signal/Documents/Team_offsite_agenda.docx": """Mixed-signal team offsite agenda. Bowling, then dinner. Bring ideas for 2027 roadmap.""",
    "Validation-Hub/Jira/VAL-board.aspx": """VAL board (Jira). Open: VAL-118 offset drift after cold boot (rev B), assigned Maya.""",
}

# (day offset from last Monday, "HH:MM", kind, text, site, path or None)
# kinds: search | visit (web page) | open (file history) | cmd (terminal) | meeting
TRAIL = [
    (0, "09:12", "search", "ADC test plan", "Validation-Hub", None),
    (0, "09:14", "open", "Test Plan Template (2023).docx", "Validation-Hub", "Validation-Hub/Templates/Test Plan Template (2023).docx"),
    (0, "09:20", "search", "ADC calibration test plan", "Mixed-Signal-Lab", None),
    (0, "09:23", "open", "ADC_Cal_TestPlan_v1.docx", "Mixed-Signal-Lab", "Mixed-Signal-Lab/Documents/ADC_Cal_TestPlan_v1.docx"),
    (0, "09:41", "search", "test plan ADC owner", "Test-Engineering", None),
    (0, "09:47", "search", "ADC test plan template", "Validation-Hub", None),
    (0, "08:02", "visit", "Lab Booking", "Bench-Ops", "Bench-Ops/Lists/Lab Booking.aspx"),
    (1, "14:00", "meeting", "Bench review", "", None),
    (1, "14:02", "search", "ADC test plan v3", "Test-Engineering", None),
    (1, "14:05", "open", "ADC_TestPlan_v3_final.docx", "Test-Engineering", "Test-Engineering/Shared Documents/ADC_TestPlan_v3_final.docx"),
    (1, "14:10", "search", "jitter measurement setup", "Bench-Ops", None),
    (1, "14:12", "open", "ADC_jitter_bench_v2.xlsx", "Bench-Ops", "Bench-Ops/Shared Documents/Jitter/ADC_jitter_bench_v2.xlsx"),
    (1, "14:15", "cmd", "python run_bench.py --clock 48MHz --pll frac-n", "", None),
    (1, "14:19", "cmd", "python run_bench.py --clock 48MHz --pll int-n", "", None),
    (1, "14:31", "search", "validation test ID format", "Validation-Hub", None),
    (1, "14:33", "visit", "Validation conventions", "Validation-Hub", "Validation-Hub/SitePages/Validation-Conventions.aspx"),
    (1, "14:40", "search", "ADC test plan latest", "PLL-Design", None),
    (1, "15:03", "open", "Clock_config_notes.docx", "PLL-Design", "PLL-Design/Documents/Clock_config_notes.docx"),
    (2, "08:01", "visit", "Lab Booking", "Bench-Ops", "Bench-Ops/Lists/Lab Booking.aspx"),
    (2, "11:20", "open", "ADC_jitter_bench_v2.xlsx", "Bench-Ops", "Bench-Ops/Shared Documents/Jitter/ADC_jitter_bench_v2.xlsx"),
    (3, "15:58", "search", "ADC calibration plan", "Mixed-Signal-Lab", None),
    (3, "16:02", "search", "ADC test plan v4", "Test-Engineering", None),
    (3, "16:04", "search", "where is ADC test plan", "Bench-Ops", None),
    (3, "16:05", "search", "ADC test plan", "Validation-Hub", None),
    (3, "16:09", "open", "ADC_TestPlan_v4.docx", "Validation-Hub", "Validation-Hub/Test Plans/ADC/ADC_TestPlan_v4.docx"),
    # desire path 2: the lab booking list, hunted for every morning
    (0, "07:58", "search", "lab booking", "Bench-Ops", None),
    (2, "07:57", "search", "book bench lab", "Bench-Ops", None),
    (4, "07:55", "search", "lab booking calendar", "Mixed-Signal-Lab", None),
    (4, "07:59", "visit", "Lab Booking", "Bench-Ops", "Bench-Ops/Lists/Lab Booking.aspx"),
    # desire path 3: the jitter numbers, found again by searching each time
    (2, "11:14", "search", "jitter bench measurement", "Bench-Ops", None),
    (4, "13:40", "meeting", "PLL sync", "", None),
    (4, "13:52", "search", "frac-N jitter measurement", "PLL-Design", None),
    (4, "13:55", "open", "Clock_config_notes.docx", "PLL-Design", "PLL-Design/Documents/Clock_config_notes.docx"),
    (4, "14:06", "open", "ADC_jitter_bench_v2.xlsx", "Bench-Ops", "Bench-Ops/Shared Documents/Jitter/ADC_jitter_bench_v2.xlsx"),
    # test ID format, looked up again before writing a test
    (2, "10:02", "search", "validation test ID format", "Validation-Hub", None),
    (2, "10:03", "visit", "Validation conventions", "Validation-Hub", "Validation-Hub/SitePages/Validation-Conventions.aspx"),
    (4, "16:30", "search", "VAL test ID format", "Test-Engineering", None),
    # firmware hunt: opened the newest build first, it was the wrong one
    (2, "09:05", "search", "calibration firmware release", "Firmware-Releases", None),
    (2, "09:07", "open", "adc_cal_fw_1.5.0-rc1_notes.pdf", "Firmware-Releases", "Firmware-Releases/ADC/adc_cal_fw_1.5.0-rc1_notes.pdf"),
    (2, "09:15", "cmd", "python flash_fw.py --board evb-adc-03 --image adc_cal_fw_1.5.0-rc1.bin", "", None),
    (2, "09:24", "search", "cal firmware rc1 offset fail", "Firmware-Releases", None),
    (2, "09:28", "search", "approved firmware for validation", "Validation-Hub", None),
    (2, "09:40", "open", "adc_cal_fw_1.4.2_release_notes.pdf", "Firmware-Releases", "Firmware-Releases/ADC/adc_cal_fw_1.4.2_release_notes.pdf"),
    (2, "09:46", "cmd", "python flash_fw.py --board evb-adc-03 --image adc_cal_fw_1.4.2.bin --verify", "", None),
    (4, "09:02", "search", "which firmware for ADC validation", "Firmware-Releases", None),
    (4, "09:04", "open", "adc_cal_fw_1.4.2_release_notes.pdf", "Firmware-Releases", "Firmware-Releases/ADC/adc_cal_fw_1.4.2_release_notes.pdf"),
    # errata: Wednesday afternoon on the offset drift bug
    (2, "14:20", "search", "rev B offset drift cold boot", "Mixed-Signal-Lab", None),
    (2, "14:24", "open", "ADC_RevA_Errata.pdf", "Mixed-Signal-Lab", "Mixed-Signal-Lab/Errata/ADC_RevA_Errata.pdf"),
    (2, "14:31", "search", "ADC errata rev B", "Validation-Hub", None),
    (2, "14:35", "open", "ADC_RevB_Errata.pdf", "Validation-Hub", "Validation-Hub/Errata/ADC_RevB_Errata.pdf"),
    (2, "14:50", "cmd", "python run_bench.py --test offset_cold_boot --cycles 50 --delay-ms 0,50", "", None),
    (2, "15:22", "open", "offset_cold_boot_log.csv", "Bench-Ops", "Bench-Ops/Shared Documents/Offset/offset_cold_boot_log.csv"),
    (2, "15:30", "visit", "VAL board - Jira", "Validation-Hub", "Validation-Hub/Jira/VAL-board.aspx"),
    # the 1:1
    (4, "10:30", "meeting", "1:1 with Priya (validation lead)", "", None),
    (4, "10:36", "open", "Q1_Validation_Priorities.pptx", "Validation-Hub", "Validation-Hub/Planning/Q1_Validation_Priorities.pptx"),
    # noise: standups, lunch, HR, an offsite
    (1, "09:30", "meeting", "Standup", "", None),
    (3, "09:30", "meeting", "Standup", "", None),
    (0, "12:10", "search", "canteen menu", "Halvard-Intranet", None),
    (0, "12:12", "visit", "Canteen menu week 48", "Halvard-Intranet", "Halvard-Intranet/SitePages/Canteen.aspx"),
    (1, "11:30", "search", "travel expense policy", "HR", None),
    (1, "11:33", "open", "Travel_Expense_Policy_2026.pdf", "HR", "HR/Policies/Travel_Expense_Policy_2026.pdf"),
    (3, "10:15", "search", "VAL jira board", "Validation-Hub", None),
    (3, "10:16", "visit", "VAL board - Jira", "Validation-Hub", "Validation-Hub/Jira/VAL-board.aspx"),
    (3, "12:40", "open", "Team_offsite_agenda.docx", "Team-Mixed-Signal", "Team-Mixed-Signal/Documents/Team_offsite_agenda.docx"),
    (4, "16:45", "search", "parking permit renewal", "Facilities", None),
]
MEETING_MINUTES = 45


def last_monday(today: date) -> date:
    return today - timedelta(days=today.weekday() + 7)


def build(today: date | None = None) -> list[dict]:
    monday = last_monday(today or date.today())
    events = []
    for day, hhmm, kind, text, site, path in TRAIL:
        h, m = map(int, hhmm.split(":"))
        ts = datetime.combine(monday + timedelta(days=day), datetime.min.time()).replace(hour=h, minute=m)
        ev = {"ts": ts.isoformat(timespec="minutes"), "kind": kind, "text": text, "site": site}
        if path:
            ev["path"] = path
            ev["url"] = f"{TENANT}/{path}".replace(" ", "%20")
        if kind == "meeting":
            ev["end"] = (ts + timedelta(minutes=MEETING_MINUTES)).isoformat(timespec="minutes")
        events.append(ev)
    return sorted(events, key=lambda e: e["ts"])


def main() -> None:
    (ROOT / "data").mkdir(exist_ok=True)
    (ROOT / "data" / "trail.json").write_text(json.dumps(build(), indent=1), encoding="utf-8")
    for path, text in FILES.items():
        p = ROOT / "workspace" / "intranet" / (path + ".txt")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text + "\n", encoding="utf-8")
    print(f"seeded {len(TRAIL)} trail events and {len(FILES)} intranet files")


if __name__ == "__main__":
    main()
