"""Does the advice match the situation?  Run:  python -m tests.test_coach"""
import copy
import json
from datetime import date, timedelta

from forma import analyze

TODAY = date(2026, 6, 30)
CFG = {"sleep_need_hours": 8}


def history(nights=30, load=60, **last):
    """Steady, healthy days; `last` overrides today's values."""
    h = {"days": {}, "activities": {}}
    for i in range(nights - 1, -1, -1):
        k = (TODAY - timedelta(days=i)).isoformat()
        h["days"][k] = {"date": k, "hrv": 60 + i % 3, "rhr": 52, "steps": 8000, "stress": 28, "bb_wake": 90, "bb_high": 90,
                        "im_mod": load, "im_vig": 0,
                        "sleep": {"total_s": 8 * 3600, "deep_s": 5000, "rem_s": 6500, "light_s": 17300, "awake_s": 600,
                                  "bed": "23:15", "wake": "07:20"}}
    d = h["days"][TODAY.isoformat()]
    d["sleep"].update(last.pop("sleep", {}))
    d.update(last)
    return h


def run(h):
    p = analyze.build_payload(copy.deepcopy(h), TODAY, CFG)
    json.dumps(p)
    return p, {t["key"]: t for t in p["coach"]["topics"]}


def main():
    p, t = run(history())
    assert all(x["level"] == "good" for x in t.values()), {k: x["level"] for k, x in t.items()}
    assert p["coach"]["focus"]["title"] == "Keep it steady"
    asleep = [x for x in p["coach"]["plan"] if x["text"].startswith("Be asleep")][0]
    assert asleep["when"] == "By 23:00", asleep

    p, t = run(history(hrv=35, rhr=60, bb_wake=20, bb_high=20, sleep={"total_s": 5 * 3600, "rem_s": 1200, "bed": "02:30"}))
    assert p["now"]["band"] == "low" and p["effort_target"] == "0–3"
    assert t["hrv"]["level"] == "bad" and t["sleep"]["level"] == "warn" and "REM" in t["sleep"]["reading"]
    assert "Easy day" in p["coach"]["plan"][0]["text"]

    # someone who hasn't trained is never told to push, however recovered
    p, t = run(history(load=0, hrv=75))
    assert p["now"]["band"] == "high" and p["effort_target"] == "3–5" and t["activity"]["level"] == "warn"

    # first workout after a long break: credited today, and still no push
    h = history(load=0, hrv=75)
    h["activities"]["1"] = {"id": 1, "date": TODAY.isoformat(), "load": 76, "type": "running"}
    p, t = run(h)
    assert p["today_effort"] == 3.2 and p["yesterday_effort"] == 0 and p["effort_target"] == "3–5"
    assert "exercise is done" in p["headline"] and "effort 3.2" in p["coach"]["plan"][0]["text"]
    assert "You exercised today" in t["activity"]["reading"] and "1 active day " in t["activity"]["reading"]

    # regular training, nothing done yet today: a push day is still a push day
    p, _ = run(history(hrv=75, im_mod=0))
    assert p["effort_target"] == "6–9" and "push" in p["headline"]

    # recovered overnight but drained
    p, _ = run(history(hrv=75, bb_wake=None, bb_high=25))
    assert p["effort_target"] == "2–4"

    # irregular bedtimes, including after 6 am
    h = history()
    for i, bed in enumerate(["00:00", "02:15", "01:55", "02:55", "06:15"]):
        h["days"][(TODAY - timedelta(days=i)).isoformat()]["sleep"]["bed"] = bed
    p, t = run(h)
    assert p["coach"]["focus"]["title"] == "A steady sleep schedule" and "06:15" in t["sleep"]["reading"]

    # late nights that lower HRV show up as a personal pattern
    h = history()
    for i, k in enumerate(sorted(h["days"])):
        if i % 2:
            h["days"][k]["hrv"] = 45
            h["days"][k]["sleep"]["bed"] = "01:30"
    p, _ = run(h)
    assert any("Going to bed earlier" in x for x in p["coach"]["patterns"]["items"]), p["coach"]["patterns"]

    # missing pieces must never crash: no data, one night, no sleep, no hrv, no stress, no heart rate
    run({"days": {}, "activities": {}})
    run(history(nights=1))
    for gone in ("sleep", "hrv", "stress", "rhr", "steps", "bb_wake"):
        h = history()
        for i in range(8):
            h["days"][(TODAY - timedelta(days=i)).isoformat()].pop(gone, None)
        run(h)
    for part in ("bed", "wake", "rem_s", "deep_s"):
        h = history()
        for d in h["days"].values():
            d["sleep"][part] = None
        run(h)
    print("coach ok")


if __name__ == "__main__":
    main()
