"""Pull the handful of Garmin numbers Forma needs and keep a compact history.

history = {
  "days": {"YYYY-MM-DD": {...compact daily record...}},
  "activities": {"<activityId>": {...compact activity...}},
}
"""
from __future__ import annotations

import logging
import time
from datetime import date, datetime, timedelta, timezone

log = logging.getLogger("forma.fetch")

BACKFILL_DAYS = 42   # first run: enough history for 28-day load + 30-day baselines
REFRESH_DAYS = 3     # later runs: re-read the last few days (late syncs, naps, edits)
PAUSE = 0.4          # be gentle with Garmin


def _safe(fn, *args):
    try:
        return fn(*args)
    except Exception as e:  # one missing metric must never sink the whole run
        log.warning("%s%s failed: %s", getattr(fn, "__name__", fn), args, e)
        return None
    finally:
        time.sleep(PAUSE)


def _ts_to_hhmm(ms):
    if not ms:
        return None
    # Garmin's *Local timestamps are local wall-clock time encoded as if UTC.
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%H:%M")


def fetch_day(client, d: str) -> dict:
    rec: dict = {"date": d}

    sleep = _safe(client.get_sleep_data, d) or {}
    s = sleep.get("dailySleepDTO") or {}
    if s.get("sleepTimeSeconds"):
        rec["sleep"] = {
            "total_s": s.get("sleepTimeSeconds"),
            "deep_s": s.get("deepSleepSeconds"),
            "light_s": s.get("lightSleepSeconds"),
            "rem_s": s.get("remSleepSeconds"),
            "awake_s": s.get("awakeSleepSeconds"),
            "bed": _ts_to_hhmm(s.get("sleepStartTimestampLocal")),
            "wake": _ts_to_hhmm(s.get("sleepEndTimestampLocal")),
            "score": ((s.get("sleepScores") or {}).get("overall") or {}).get("value"),
            "resp": s.get("averageRespirationValue"),
        }
    if sleep.get("avgOvernightHrv"):
        rec["hrv"] = sleep.get("avgOvernightHrv")
    if sleep.get("restingHeartRate"):
        rec["rhr"] = sleep.get("restingHeartRate")

    hrv = _safe(client.get_hrv_data, d) or {}
    summ = hrv.get("hrvSummary") or {}
    if summ.get("lastNightAvg"):
        rec["hrv"] = summ["lastNightAvg"]
        rec["hrv_status"] = summ.get("status")

    st = _safe(client.get_stats, d) or {}
    if st.get("restingHeartRate"):
        rec["rhr"] = st["restingHeartRate"]
    rec["steps"] = st.get("totalSteps")
    rec["stress"] = st.get("averageStressLevel") if (st.get("averageStressLevel") or -1) >= 0 else None
    rec["bb_wake"] = st.get("bodyBatteryAtWakeTime")
    rec["bb_high"] = st.get("bodyBatteryHighestValue")
    rec["bb_low"] = st.get("bodyBatteryLowestValue")
    rec["im_mod"] = st.get("moderateIntensityMinutes")
    rec["im_vig"] = st.get("vigorousIntensityMinutes")
    rec["active_kcal"] = st.get("activeKilocalories")

    tr = _safe(client.get_training_readiness, d)
    if isinstance(tr, list) and tr:
        rec["readiness"] = tr[0].get("score")

    return {k: v for k, v in rec.items() if v is not None}


def _compact_activity(a: dict) -> dict:
    return {
        "id": a.get("activityId"),
        "name": a.get("activityName"),
        "type": (a.get("activityType") or {}).get("typeKey"),
        "start": a.get("startTimeLocal"),
        "date": (a.get("startTimeLocal") or "")[:10],
        "dur_s": a.get("duration"),
        "dist_m": a.get("distance"),
        "avg_hr": a.get("averageHR"),
        "max_hr": a.get("maxHR"),
        "load": a.get("activityTrainingLoad"),
        "te_aer": a.get("aerobicTrainingEffect"),
        "te_ana": a.get("anaerobicTrainingEffect"),
        "kcal": a.get("calories"),
    }


def update_history(client, history: dict, today: date) -> list[str]:
    """Fetch new/changed days into history in place. Returns the dates fetched."""
    days = history.setdefault("days", {})
    acts = history.setdefault("activities", {})

    window = [(today - timedelta(days=i)).isoformat() for i in range(BACKFILL_DAYS)]
    recent = set(window[:REFRESH_DAYS])
    to_fetch = [d for d in window if d in recent or d not in days]

    for d in sorted(to_fetch):
        log.info("fetching %s", d)
        days[d] = fetch_day(client, d)

    start = min(to_fetch) if to_fetch else window[REFRESH_DAYS - 1]
    got = _safe(client.get_activities_by_date, start, today.isoformat())
    for a in got or []:
        c = _compact_activity(a)
        if c["id"] is not None:
            acts[str(c["id"])] = {k: v for k, v in c.items() if v is not None}

    # keep the stored history small: ~6 months
    cutoff = (today - timedelta(days=183)).isoformat()
    for d in [d for d in days if d < cutoff]:
        del days[d]
    for k in [k for k, a in acts.items() if a.get("date", "9") < cutoff]:
        del acts[k]
    return to_fetch
