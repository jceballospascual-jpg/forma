"""Turn raw Garmin history into three simple numbers and a few plain sentences.

Recovery (0-100)  How ready your body is today. Last night's HRV and resting
                  heart rate compared with YOUR last 30 days, plus how much of
                  the sleep you needed you actually got.
Effort (0-10)     How hard a day was: Garmin training load from workouts (or
                  intensity minutes on days without one), squashed so that
                  10 is very hard and hard to reach.
Sleep (%)         Hours slept / hours needed. Need = your base need, plus a bit
                  after hard days, plus part of any recent sleep debt.
"""
from __future__ import annotations

import math
import statistics
from datetime import date, timedelta

from . import coach

BASELINE_DAYS = 30
MIN_BASELINE = 5      # nights of data before Recovery stops "calibrating"
SERIES_DAYS = 30


# ---------- small helpers ----------

def _d(s: str) -> date:
    return date.fromisoformat(s)


def _iso(d: date) -> str:
    return d.isoformat()


def clamp(x, lo, hi):
    return max(lo, min(hi, x))


def _baseline(values: list[float], floor_abs: float, floor_rel: float = 0.0):
    if len(values) < MIN_BASELINE:
        return None
    mean = statistics.fmean(values)
    sd = statistics.pstdev(values) if len(values) > 1 else 0.0
    return mean, max(sd, floor_abs, floor_rel * mean)


def effort_from_load(load: float) -> float:
    return round(10 * (1 - math.exp(-max(load, 0) / 200)), 1)


def band(recovery: float | None) -> str | None:
    if recovery is None:
        return None
    return "high" if recovery >= 67 else "mid" if recovery >= 34 else "low"


# ---------- per-day metrics ----------

def day_load(history: dict, d: str) -> float:
    acts = [a for a in history.get("activities", {}).values() if a.get("date") == d]
    load = sum(a.get("load") or 0 for a in acts)
    if load > 0:
        return load
    day = history.get("days", {}).get(d, {})
    # no workout with a training load: use intensity minutes as a rough stand-in
    return (day.get("im_mod") or 0) + 2 * (day.get("im_vig") or 0)


def compute_series(history: dict, today: date, cfg: dict) -> list[dict]:
    days = history.get("days", {})
    base_need = float(cfg.get("sleep_need_hours", 8.0))
    start = today - timedelta(days=BASELINE_DAYS + SERIES_DAYS + 3)
    out: list[dict] = []
    by_date: dict[str, dict] = {}

    d = start
    while d <= today:
        key = _iso(d)
        raw = days.get(key, {})
        sl = raw.get("sleep") or {}
        row = {
            "date": key,
            "hrv": raw.get("hrv"),
            "rhr": raw.get("rhr"),
            "sleep_h": round(sl["total_s"] / 3600, 2) if sl.get("total_s") else None,
            "deep_h": round((sl.get("deep_s") or 0) / 3600, 2) if sl else None,
            "rem_h": round((sl.get("rem_s") or 0) / 3600, 2) if sl else None,
            "light_h": round((sl.get("light_s") or 0) / 3600, 2) if sl else None,
            "awake_h": round((sl.get("awake_s") or 0) / 3600, 2) if sl else None,
            "bed": sl.get("bed"),
            "wake": sl.get("wake"),
            "garmin_sleep_score": sl.get("score"),
            "stress": raw.get("stress"),
            "steps": raw.get("steps"),
            "bb_wake": raw.get("bb_wake"),
            "bb_high": raw.get("bb_high"),
            "im": (raw.get("im_mod") or 0) + 2 * (raw.get("im_vig") or 0),
            "readiness": raw.get("readiness"),
            "load": round(day_load(history, key)),
        }
        row["effort"] = effort_from_load(row["load"])

        # sleep need for the night that ended this morning
        prev = by_date.get(_iso(d - timedelta(days=1)))
        need = base_need
        if prev and prev["effort"] > 6:
            need += min(0.5, (prev["effort"] - 6) * 0.15)
        debt = 0.0
        for i in range(1, 4):
            p = by_date.get(_iso(d - timedelta(days=i)))
            if p and p["sleep_h"] is not None:
                debt += max(0.0, base_need - p["sleep_h"])
        need += min(0.75, debt / 4)   # pay back a quarter of recent debt, at most 45 min
        row["need_h"] = round(need, 2)
        row["base_need"] = base_need
        row["sleep_perf"] = round(100 * row["sleep_h"] / need) if row["sleep_h"] else None

        # baselines from the previous 30 days (never including today)
        prior = [by_date.get(_iso(d - timedelta(days=i))) for i in range(1, BASELINE_DAYS + 1)]
        prior = [p for p in prior if p]
        hb = _baseline([p["hrv"] for p in prior if p["hrv"]], floor_abs=2.0, floor_rel=0.06)
        rb = _baseline([p["rhr"] for p in prior if p["rhr"]], floor_abs=1.5)
        row["hrv_base"] = round(hb[0], 1) if hb else None
        row["rhr_base"] = round(rb[0], 1) if rb else None

        row["recovery"], row["calibrating"] = _recovery(row, hb, rb)
        row["band"] = band(row["recovery"])
        by_date[key] = row
        out.append(row)
        d += timedelta(days=1)

    return out[-(SERIES_DAYS + 1):]


def _recovery(row, hb, rb):
    parts, weights = [], []
    if row["hrv"] and hb:
        parts.append(clamp(50 + 20 * (row["hrv"] - hb[0]) / hb[1], 0, 100)); weights.append(0.5)
    if row["rhr"] and rb:
        parts.append(clamp(50 + 20 * (rb[0] - row["rhr"]) / rb[1], 0, 100)); weights.append(0.25)
    if row["sleep_perf"] is not None:
        parts.append(clamp((row["sleep_perf"] - 50) * 2, 0, 100)); weights.append(0.25)

    have_physio = bool(row["hrv"] and hb) or bool(row["rhr"] and rb)
    if have_physio and parts:
        score = sum(p * w for p, w in zip(parts, weights)) / sum(weights)
        return round(clamp(score, 1, 99)), False
    # Not enough history yet: lean on Garmin's own morning numbers meanwhile.
    for fallback in (row.get("readiness"), row.get("bb_wake")):
        if fallback is not None:
            return round(clamp(fallback, 1, 99)), True
    return None, True


# ---------- interpretation ----------

def load_ratio(series: list[dict]) -> float | None:
    """This week's training load against the 4-week average, once there's enough of it."""
    load7 = statistics.fmean([r["load"] for r in series[-7:]])
    load28 = statistics.fmean([r["load"] for r in series[-28:]])
    worn28 = sum(1 for r in series[-28:] if r.get("steps"))   # days the watch was actually worn
    return load7 / load28 if load28 > 20 and worn28 >= 21 else None


def headline_and_target(series: list[dict], ratio: float | None) -> tuple[str, str]:
    t = series[-1]
    b, bb = t["band"], coach.body_battery(t)
    untrained = coach.is_untrained(series)
    if t["recovery"] is None:
        return "No recovery data yet. Wear your watch tonight.", "–"
    if b == "low":
        return "Your body is still recovering. Keep today easy.", "0–3"
    if b == "high" and bb is not None and bb < 40:
        return "You recovered well overnight, but your energy is still low. Keep it light.", "2–4"
    if untrained:   # never tell someone coming back from a break to go hard
        if b == "high":
            return "You're well recovered. A good day for some easy exercise.", "3–5"
        return "Partly recovered. Gentle movement is enough today.", "2–4"
    if b == "mid":
        return "Partly recovered. Train, but don't go all-out.", "4–6"
    if ratio and ratio > 1.5:
        return "Recovered, but your training has ramped up fast. Push a little, not a lot.", "5–7"
    return "You're well recovered. A good day to push.", "6–9"


def week_summary(series: list[dict]) -> dict:
    def avg(rows, k):
        v = [r[k] for r in rows if r.get(k) is not None]
        return round(statistics.fmean(v), 1) if v else None
    this, last = series[-7:], series[-14:-7]
    return {
        "recovery": avg(this, "recovery"), "recovery_prev": avg(last, "recovery"),
        "sleep_h": avg(this, "sleep_h"), "sleep_h_prev": avg(last, "sleep_h"),
        "effort_total": round(sum(r["effort"] for r in this), 1),
        "effort_total_prev": round(sum(r["effort"] for r in last), 1),
        "hard_days": sum(1 for r in this if r["effort"] >= 7),
    }


def build_payload(history: dict, today: date, cfg: dict) -> dict:
    series = compute_series(history, today, cfg)
    view = series
    focus = series[-1]
    no_night = not (focus["sleep_h"] or focus["hrv"])

    ratio = load_ratio(view)
    headline, target = headline_and_target(view, ratio)
    low = target.split("–")[0]
    done = low.isdigit() and coach.exercise_done(view, int(low))
    if done:
        headline = {"high": "You're well recovered and today's exercise is done. Take it easy now.",
                    "mid": "Today's exercise is done. Take it easy now and sleep well tonight.",
                    "low": "You've done enough for a low-recovery day. Rest now."}[focus["band"]]
    notes = []
    if no_night and focus["recovery"] is not None:
        headline = f"No sleep data from last night. Garmin's readiness says {focus['recovery']}, so go by how you feel."
    if no_night:
        notes.append({"level": "info", "text": "No sleep recorded last night yet. Wear your watch to bed and let Garmin Connect sync in the morning: Recovery is built on your overnight HRV and heart rate."})
    nights = sum(1 for r in series[-BASELINE_DAYS:] if r["hrv"])
    if focus["calibrating"] and focus["recovery"] is not None:
        notes.append({"level": "info", "text": f"Still learning your normal: {nights} of {MIN_BASELINE} nights recorded. Until then Recovery shows Garmin's own readiness score."})

    acts = sorted(history.get("activities", {}).values(), key=lambda a: a.get("start") or "", reverse=True)[:8]
    for a in acts:
        a["effort"] = effort_from_load(a.get("load") or 0)

    return {
        "today": today.isoformat(),
        "focus_date": focus["date"],
        "stale": no_night,
        "headline": headline,
        "effort_target": target,
        "notes": notes,
        "insights": notes,   # read by copies of the page a phone cached before coaching existed
        "coach": coach.build_coach(view, ratio, no_night, done),
        "now": focus,
        "today_effort": series[-1]["effort"],
        "yesterday_effort": series[-2]["effort"],
        "week": week_summary(view),
        "series": series,
        "activities": acts,
        "sleep_need_base": float(cfg.get("sleep_need_hours", 8.0)),
    }
