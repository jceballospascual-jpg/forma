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


def fmt_hm(hours: float | None) -> str:
    if hours is None:
        return "–"
    m = round(hours * 60)
    return f"{m // 60}h {m % 60:02d}m"


def _hhmm_to_min(s: str | None, *, bedtime: bool) -> float | None:
    if not s:
        return None
    h, m = map(int, s.split(":"))
    mins = h * 60 + m
    if bedtime and mins < 12 * 60:   # 00:30 bedtime -> 24:30, so 23:30 and 00:30 are close
        mins += 24 * 60
    return mins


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

def _pct(a, b):
    return round(100 * (a - b) / b) if a and b else None


def build_insights(series: list[dict]) -> tuple[str, str, list[dict]]:
    """Returns (headline, effort_target, insights)."""
    t = series[-1]
    y = series[-2] if len(series) > 1 else {}
    ins: list[dict] = []

    rec, b = t["recovery"], t["band"]
    load7 = statistics.fmean([r["load"] for r in series[-7:]])
    load28 = statistics.fmean([r["load"] for r in series[-28:]])
    worn28 = sum(1 for r in series[-28:] if r.get("steps"))   # days the watch was actually worn
    ratio = load7 / load28 if load28 > 20 and worn28 >= 21 else None

    if rec is None:
        headline, target = "No recovery data yet. Wear your watch tonight.", "–"
    elif b == "high":
        headline, target = "You're well recovered. A good day to push.", "6–9"
    elif b == "mid":
        headline, target = "Partly recovered. Train, but don't go all-out.", "4–6"
    else:
        headline, target = "Your body is still recovering. Keep today easy.", "0–3"
    if ratio and ratio > 1.5 and b == "high":
        headline = "Recovered, but your training has ramped up fast. Push a little, not a lot."
        target = "5–7"

    # HRV
    dh = _pct(t["hrv"], t["hrv_base"])
    if dh is not None:
        if dh <= -15:
            ins.append({"level": "bad", "text": f"HRV is {abs(dh)}% below your normal ({t['hrv']:.0f} vs {t['hrv_base']:.0f} ms). Hard training, alcohol, late meals, stress or a bug coming on can all do this."})
        elif dh <= -7:
            ins.append({"level": "warn", "text": f"HRV is a little low ({abs(dh)}% under your normal)."})
        elif dh >= 10:
            ins.append({"level": "good", "text": f"HRV is {dh}% above your normal: your nervous system is well rested."})

    # Resting heart rate
    if t["rhr"] and t["rhr_base"]:
        drhr = t["rhr"] - t["rhr_base"]
        y_up = y.get("rhr") and y.get("rhr_base") and y["rhr"] - y["rhr_base"] >= 3
        if drhr >= 3 and y_up:
            ins.append({"level": "bad", "text": f"Resting heart rate has been raised two mornings in a row (+{drhr:.0f} bpm). If you also feel off, it may be the start of an illness. Rest."})
        elif drhr >= 3:
            ins.append({"level": "warn", "text": f"Resting heart rate is up {drhr:.0f} bpm on your normal."})
        elif drhr <= -2:
            ins.append({"level": "good", "text": f"Resting heart rate is {abs(drhr):.0f} bpm below your normal: a good sign."})

    # Sleep
    if t["sleep_h"] is not None:
        perf = t["sleep_perf"]
        base = series[-1].get("base_need", 8.0)
        debt = sum(max(0, base - r["sleep_h"]) for r in series[-3:] if r["sleep_h"] is not None)
        if perf < 85:
            earlier = clamp(round((t["need_h"] - t["sleep_h"]) * 4) * 15, 15, 60)
            ins.append({"level": "warn", "text": f"You slept {fmt_hm(t['sleep_h'])} of the {fmt_hm(t['need_h'])} you needed. Try to be in bed {earlier} min earlier tonight."})
        elif perf >= 95:
            ins.append({"level": "good", "text": f"Full night: {fmt_hm(t['sleep_h'])} of the {fmt_hm(t['need_h'])} you needed."})
        if debt >= 2.5:
            ins.append({"level": "warn", "text": f"Over the last 3 nights you're about {fmt_hm(debt)} short of your {fmt_hm(base)} target. An early night or two will pay it back."})

    beds = [_hhmm_to_min(r["bed"], bedtime=True) for r in series[-7:]]
    beds = [x for x in beds if x is not None]
    if len(beds) >= 5:
        sd = statistics.pstdev(beds)
        if sd > 60:
            ins.append({"level": "info", "text": f"Your bedtime moved around by ±{round(sd)} min this week. A steadier schedule usually lifts HRV and recovery."})

    # Training load trend
    if ratio:
        if ratio > 1.5:
            ins.append({"level": "bad", "text": f"This week's training is {round((ratio - 1) * 100)}% above your 4-week average. Ramping this fast raises injury risk."})
        elif ratio > 1.3:
            ins.append({"level": "warn", "text": "Training load is building quickly. Fine for a week or two, then ease off."})
        elif ratio < 0.7 and b == "high":
            ins.append({"level": "info", "text": "You've trained less than usual this week and you're fresh. There's room to build."})

    if y.get("stress") and y["stress"] >= 50:
        ins.append({"level": "warn", "text": f"Yesterday was a high-stress day (Garmin stress {y['stress']}). That costs recovery too, not just workouts."})

    order = {"bad": 0, "warn": 1, "good": 2, "info": 3}
    ins.sort(key=lambda i: order[i["level"]])
    return headline, target, ins[:4]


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

    headline, target, insights = build_insights(view)
    notes = []
    if no_night and focus["recovery"] is not None:
        headline = f"No sleep data from last night. Garmin's readiness says {focus['recovery']}, so go by how you feel."
    if no_night:
        notes.append({"level": "info", "text": "No sleep recorded last night yet. Wear your watch to bed and let Garmin Connect sync in the morning: Recovery is built on your overnight HRV and heart rate."})
    nights = sum(1 for r in series[-BASELINE_DAYS:] if r["hrv"])
    if focus["calibrating"] and focus["recovery"] is not None:
        notes.append({"level": "info", "text": f"Still learning your normal: {nights} of {MIN_BASELINE} nights recorded. Until then Recovery shows Garmin's own readiness score."})
    insights = (notes + insights)[:5]

    acts = sorted(history.get("activities", {}).values(), key=lambda a: a.get("start") or "", reverse=True)[:8]
    for a in acts:
        a["effort"] = effort_from_load(a.get("load") or 0)

    return {
        "today": today.isoformat(),
        "focus_date": focus["date"],
        "stale": no_night,
        "headline": headline,
        "effort_target": target,
        "insights": insights,
        "now": focus,
        "today_effort": series[-1]["effort"],
        "yesterday_effort": series[-2]["effort"],
        "week": week_summary(view),
        "series": series,
        "activities": acts,
        "sleep_need_base": float(cfg.get("sleep_need_hours", 8.0)),
    }
