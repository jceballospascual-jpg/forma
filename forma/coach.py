"""The interpretation layer: what the numbers mean and what to do about them.

Everything here is a plain rule over the user's own recent data. It never claims
to know a cause, only what commonly explains a reading, and it isn't medical advice.

build_coach(series) -> {
  "summary": "...",                                  the story of today, in 1-3 sentences
  "plan":    [{"when", "text"}],                     what to do today and tonight
  "focus":   {"title", "text"},                      the one habit that matters most now
  "topics":  [{"key", "title", "level", "reading", "why", "do": [...]}],
  "patterns": {"items": [...], "nights", "needed"},  personal cause/effect, once there is enough data
}
"""
from __future__ import annotations

import statistics

PATTERN_NIGHTS = 14     # nights needed before looking for personal patterns
SETTLED_NIGHTS = 14     # below this, "your normal" is still an early estimate
ACTIVE_LOAD = 20        # training load (or intensity minutes) that counts as an active day
DAY = 24 * 60


# ---------- helpers ----------

def hm(hours: float) -> str:
    m = round(hours * 60)
    return f"{m // 60}h {m % 60:02d}m" if m >= 60 else f"{m} min"


def clock(mins: float, step: int = 15) -> str:
    m = int(round(mins / step) * step) % DAY
    return f"{m // 60:02d}:{m % 60:02d}"


def bed_min(s: str | None) -> int | None:
    """Bedtime as minutes, with after-midnight times counted as late (00:30 -> 24:30)."""
    if not s:
        return None
    h, m = map(int, s.split(":"))
    return h * 60 + m + (DAY if h < 12 else 0)


def wake_min(s: str | None) -> int | None:
    if not s:
        return None
    h, m = map(int, s.split(":"))
    return h * 60 + m


def vals(rows, key):
    return [r[key] for r in rows if r.get(key) is not None]


def mean(xs):
    return statistics.fmean(xs) if xs else None


def rem_share(r):
    return r["rem_h"] / r["sleep_h"] if r.get("sleep_h") and r.get("rem_h") is not None else None


def body_battery(r):
    b = [x for x in (r.get("bb_wake"), r.get("bb_high")) if x is not None]
    return max(b) if b else None


def active_days(series) -> int:
    """Days with real exercise in the last 4 weeks, today included."""
    return sum(1 for r in series[-28:] if r["load"] >= ACTIVE_LOAD)


def is_untrained(series) -> bool:
    """Hardly any exercise in the last 4 weeks. One workout doesn't end a long break."""
    worn = sum(1 for r in series[-28:] if r.get("steps"))
    return worn >= 5 and active_days(series) < 4


def exercise_done(series, target_low: int) -> bool:
    """Today's effort has already reached the day's target."""
    return series[-1]["effort"] >= max(3, target_low)


def rough_night(r, ref_hrv) -> bool:
    """Low HRV together with very little REM: the body was busy with something else."""
    s = rem_share(r)
    return bool(r.get("hrv") and ref_hrv and r["hrv"] < 0.75 * ref_hrv and s is not None and s < 0.12)


def topic(key, title, level, reading, why, do):
    return {"key": key, "title": title, "level": level, "reading": reading, "why": why, "do": do}


# ---------- tonight ----------

def tonight(series):
    """(asleep-by minutes, sleep need, wake minutes), or None without recent sleep."""
    recent = [r for r in series[-7:] if r.get("bed") and r.get("wake") and r.get("sleep_h")]
    if not recent:
        return None
    t = series[-1]
    base = t["base_need"]
    debt = sum(max(0.0, base - r["sleep_h"]) for r in series[-3:] if r.get("sleep_h"))
    need = base + min(0.75, debt / 4) + (min(0.5, (t["effort"] - 6) * 0.15) if t["effort"] > 6 else 0)
    wakes = [wake_min(r["wake"]) for r in recent]
    wake = min(wakes[-1], statistics.median(wakes))      # hold the earlier, not the later, rhythm
    asleep = wake + DAY - need * 60 - 15                 # 15 min for normal night-time waking
    asleep = max(asleep, bed_min(recent[-1]["bed"]) - 60)  # at most an hour earlier than last night
    return asleep, need, wake


# ---------- topics ----------

def sleep_topic(series):
    t, week = series[-1], series[-7:]
    slept = vals(week, "sleep_h")
    if not slept:
        return topic("sleep", "Sleep", "info", "No nights recorded this week.",
                     "Sleep is when most recovery happens, so without it the other scores are guesswork.",
                     ["Wear the watch to bed, and open Garmin Connect in the morning so it syncs."])
    base, avg = t["base_need"], mean(slept)
    beds = [b for b in (bed_min(r.get("bed")) for r in week) if b is not None]
    spread = max(beds) - min(beds) if len(beds) >= 4 else 0
    irregular = len(beds) >= 4 and statistics.pstdev(beds) > 60
    level, read, why, do = "good", [], [], []

    if t.get("sleep_h"):
        perf = t["sleep_perf"]
        read.append(f"You slept {hm(t['sleep_h'])}, "
                    + ("all you needed." if perf >= 95 else f"{perf}% of the {hm(t['need_h'])} you needed."))
        if perf < 85:
            level = "warn"
        rem, deep = rem_share(t), (t.get("deep_h") or 0) / t["sleep_h"]
        if rem is not None and rem < 0.12:
            level = "warn"
            read.append(f"Only {hm(t['rem_h'])} of it was REM, the stage that helps mood and memory.")
            why.append("Short REM often follows alcohol, a very late bedtime or a cut-short night.")
            do.append("Tonight, skip alcohol and leave 3 hours between dinner and bed.")
        elif deep < 0.10:
            read.append(f"Deep sleep was short ({hm(t['deep_h'])}), though watches only estimate it.")
            why.append("Deep sleep comes mostly in the first hours of the night, and regular exercise and a cool, dark room both help it.")
        if (t.get("awake_h") or 0) >= 0.75:
            level = "warn"
            read.append(f"You were awake for {hm(t['awake_h'])} during the night.")
            do.append("Keep the bedroom cool and dark, and drink less in the last 2 hours before bed.")
    else:
        read.append("Last night wasn't recorded.")
    if irregular:
        level = "warn"
        read.append(f"Your bedtimes ranged from {clock(min(beds), 5)} to {clock(max(beds), 5)} this week.")
        why.append(f"A swing of {round(spread / 60)} hours works like jet lag: your body clock can't settle, so the same hours of sleep restore you less.")
        do.append("Get up at about the same time every day, weekends included. Bedtime follows more easily.")
        do.append("Get outdoor light within an hour of waking. It sets your body clock for the night.")
    if avg < base - 0.75:
        level = "warn"
        read.append(f"You're averaging {hm(avg)} a night against a {hm(base)} target.")
        do.append("Move bedtime 15–30 minutes earlier every few days instead of catching up at the weekend.")
    if not why:
        why.append("Long, regular nights are the biggest lever you have on HRV and recovery.")
    if not do:
        do.append("Keep the same bedtime and wake time tonight. What you're doing works.")
    return topic("sleep", "Sleep", level, " ".join(read), " ".join(why), do[:3])


def hrv_topic(series):
    t, y = series[-1], series[-2]
    nights = len(vals(series, "hrv"))
    if not t.get("hrv") or not t.get("hrv_base"):
        got = f"Last night: {t['hrv']} ms. " if t.get("hrv") else ""
        return topic("hrv", "HRV", "info", f"{got}Not enough nights yet to know your normal.",
                     "HRV is the small variation between heartbeats. It is very personal, so only your own trend matters, not other people's numbers.",
                     ["Wear the watch every night this week to build your baseline."])
    pct = round(100 * (t["hrv"] - t["hrv_base"]) / t["hrv_base"])
    ref = statistics.median(vals(series, "hrv"))
    rough = [r for r in series[-7:] if rough_night(r, ref)]
    read = f"{t['hrv']} ms last night, against a usual {t['hrv_base']:.0f}."
    if nights < SETTLED_NIGHTS:
        read += f" That usual is an early estimate from {nights - 1} nights."
    do = []
    if pct <= -15:
        level = "bad"
        why = "A clear drop means your body is under load. The usual reasons are alcohol, a late heavy meal, a short night, stress, hard training or an infection starting."
        do = ["Keep today light: a walk or stretching, nothing intense.",
              "Drink water, eat dinner early and skip alcohol tonight.",
              "If you feel unwell, rest. If it stays low for several days, talk to a doctor."]
    elif pct <= -7:
        level = "warn"
        why = "Slightly low. One night like this is normal; two or three in a row is a sign to ease off."
        do = ["Train easy if you train, and protect tonight's sleep."]
    else:
        level = "good"
        why = "At or above your usual means your body has dealt with recent stress and can take on more."
        if y.get("hrv") and y["hrv"] < 0.7 * t["hrv"]:
            read += f" It was down at {y['hrv']} the night before."
            why = "A quick rebound like this usually means the dip had a one-off cause and wasn't lasting fatigue."
        do = ["Your body can handle some exercise today. Stay within today's effort target."]
    if len(rough) >= 2:
        level = "warn" if level == "good" else level
        read += f" {len(rough)} nights this week combined low HRV with very little REM."
        why += " Low HRV with little REM is typical after alcohol, a heavy late dinner, or going to bed very late."
        do.append("Think back to what those evenings had in common. That is probably your best way to improve.")
    return topic("hrv", "HRV", level, read, why, do[:3])


def rhr_topic(series):
    t, y = series[-1], series[-2]
    if not t.get("rhr") or not t.get("rhr_base"):
        return None
    d = round(t["rhr"] - t["rhr_base"])
    read = f"{t['rhr']} bpm, against a usual {t['rhr_base']:.0f}."
    y_up = bool(y.get("rhr") and y.get("rhr_base") and y["rhr"] - y["rhr_base"] >= 3)
    if d >= 3:
        return topic("rhr", "Resting heart rate", "bad" if y_up else "warn",
                     read + (" It has been raised two days running." if y_up else ""),
                     "Your heart is working harder than usual at rest. Common reasons are poor sleep, alcohol, dehydration, stress, heat or an illness starting.",
                     ["Skip hard training until it comes back down.", "Drink more water today and have dinner early.",
                      "If you also have a fever or feel ill, rest and get advice if it doesn't pass."])
    if d <= -3:
        return topic("rhr", "Resting heart rate", "good", read,
                     "Lower than usual points to good recovery. Over months, a falling trend also means better fitness.",
                     ["Nothing to change."])
    return topic("rhr", "Resting heart rate", "good", read,
                 "Right in your normal range, so there's no sign of illness or built-up fatigue here.",
                 ["Nothing to change. Regular easy cardio is what lowers it over time."])


def stress_topic(series):
    past = series[-8:-1]                    # today is still in progress
    s = vals(past, "stress")
    if not s:
        return None
    avg, y = mean(s), series[-2].get("stress")
    high = sum(1 for x in s if x >= 50)
    read = (f"Yesterday averaged {y} out of 100. " if y is not None else "") + f"Your average for the past week is {avg:.0f}."
    if high >= 2:
        read += f" {high} days were at 50 or more."
    why = ("Garmin reads this from your heartbeat, so it counts physical strain too: poor sleep, alcohol, "
           "illness and big meals raise it just like worries do.")
    if (y or 0) >= 50 or avg >= 45:
        return topic("stress", "Stress", "warn", read, why, [
            "Take two 5-minute breathing breaks today: in for 4 seconds, out for 6.",
            "Go for a 20-minute walk outside, ideally after lunch or dinner.",
            "Keep the last 45 minutes before bed free of work and phone."])
    if avg >= 35:
        return topic("stress", "Stress", "info", read, why + " Yours is moderate.", [
            "Add one real pause to the day, such as a short walk without your phone."])
    return topic("stress", "Stress", "good", read, "Your body is getting plenty of calm time in the day. " + why, ["Nothing to change."])


def activity_topic(series, ratio):
    past = [r for r in series[-8:-1] if r.get("steps")]
    if not past:
        return None
    steps = round(mean(vals(past, "steps")), -2)
    read = f"About {steps:,.0f} steps a day this past week."
    n = active_days(series)
    if is_untrained(series) and n:
        today = series[-1]["load"] >= ACTIVE_LOAD
        return topic("activity", "Activity", "info",
                     read + (" You exercised today." if today else "") + f" That makes {n} active day{'s' if n > 1 else ''} in the last 4 weeks.",
                     "After a break, your heart and lungs come back faster than your muscles and tendons, so building up slowly is what keeps you injury-free.",
                     ["Leave a day of rest or easy walking before the next session." if today else "Do another easy 20–30 minute session today or tomorrow.",
                      "Keep it at a pace where you can still talk.",
                      "Aim for two or three sessions a week before making any of them harder."])
    if is_untrained(series):
        return topic("activity", "Activity", "warn",
                     read + " Garmin shows no workouts or intensity minutes in the last 4 weeks.",
                     "Walking is a good base, but exercise that raises your heart rate is what improves fitness, deep sleep, HRV and stress. The general guideline is 150 minutes of moderate activity a week.",
                     ["Start with two or three easy sessions of 20–30 minutes this week, at a pace where you can still talk.",
                      "Start the activity on your watch, or it won't count here.",
                      "Add only a little each week. Going hard straight after a break is how people get injured."])
    if ratio and ratio > 1.3:
        return topic("activity", "Activity", "bad" if ratio > 1.5 else "warn",
                     read + f" Training is {round((ratio - 1) * 100)}% above your 4-week average.",
                     "Fitness builds slower than enthusiasm. Fast jumps in training raise the risk of injury.",
                     ["Make the next two sessions easy.", "Aim for a week close to your recent average before adding more."])
    im = sum(vals(series[-7:], "im"))     # today counts: exercise shows up as soon as it syncs
    if im < 150:
        return topic("activity", "Activity", "info", read + f" You logged {im:.0f} intensity minutes; the guideline is 150 a week.",
                     "Moderate exercise most days improves sleep, HRV and stress together.",
                     ["Add one 30-minute brisk walk, ride or run in the next two days."])
    return topic("activity", "Activity", "good", read + f" You logged {im:.0f} intensity minutes, above the 150 guideline.",
                 "That's enough to keep improving your fitness.", ["Keep going, with at least one easy day after each hard one."])


# ---------- patterns ----------

def patterns(series):
    nights = [r for r in series if r.get("hrv") and r.get("bed")]
    out = {"items": [], "nights": len(nights), "needed": PATTERN_NIGHTS}
    if len(nights) < PATTERN_NIGHTS:
        return out

    def compare(rows, key, say):
        rows = sorted(rows, key=key)
        k = len(rows) // 3
        if k < 4:
            return
        lo, hi = mean(vals(rows[:k], "hrv")), mean(vals(rows[-k:], "hrv"))
        if abs(hi - lo) / lo >= 0.10:
            out["items"].append(say(round(lo), round(hi)))

    compare(nights, lambda r: bed_min(r["bed"]),
            lambda lo, hi: f"On your latest nights HRV averages {hi} ms; on your earliest ones, {lo}. "
                           + ("Going to bed earlier seems to suit you." if hi < lo else "Bedtime alone isn't holding you back."))
    by_date = {r["date"]: i for i, r in enumerate(series)}
    after = []
    for r in nights:
        i = by_date[r["date"]]
        if i and series[i - 1].get("stress") is not None:
            after.append({"hrv": r["hrv"], "s": series[i - 1]["stress"]})
    compare(after, lambda r: r["s"],
            lambda lo, hi: f"After your most stressful days HRV averages {hi} ms; after calm ones, {lo}."
                           + (" Winding down matters most on tough days." if hi < lo else ""))
    return out


# ---------- summary, plan, focus ----------

def summary(series, no_night):
    t, y = series[-1], series[-2]
    if no_night:
        return "Last night wasn't recorded, so today's advice leans on the past few days."
    bits, bb = [], body_battery(t)
    if t.get("hrv") and y.get("hrv") and y["hrv"] < 0.7 * t["hrv"]:
        bits.append(f"You bounced back after a hard night: HRV rose from {y['hrv']} to {t['hrv']} ms.")
    elif t["band"] == "low":
        bits.append("Your body is asking for a quiet day.")
    elif t["band"] == "high":
        bits.append("Last night did its job.")
    elif t["band"] == "mid":
        bits.append("You're in the middle today: fine for normal life, not for your hardest effort.")
    if t.get("sleep_perf") and t["sleep_perf"] < 85:
        bits.append("Short sleep is what held you back.")
    if bb is not None and bb < 40 and t["band"] != "low":
        bits.append(f"Body Battery had only reached {bb} at the last sync, so your reserves aren't full yet.")
    return " ".join(bits)


def plan(series, untrained, no_night, done=False):
    t = series[-1]
    b, bb = t["band"], body_battery(t)
    drained = bb is not None and bb < 40
    out = []
    if done:
        out.append({"when": "Today", "text": f"Your exercise is done (effort {t['effort']:.1f}). Drink water, eat well and keep the rest of the day easy."
                    + (" Leave a day before the next session." if untrained else "")})
    elif b == "low":
        out.append({"when": "Today", "text": "Easy day. A relaxed walk is enough; leave hard training for another day."})
    elif untrained:
        out.append({"when": "Today", "text": "20–30 minutes of easy exercise: a brisk walk, light jog, bike or swim. You should be able to hold a conversation."})
    elif b == "high" and not drained and not no_night:
        out.append({"when": "Today", "text": "Good day for your harder session of the week, if you have one planned."})
    else:
        out.append({"when": "Today", "text": "A moderate session is fine. Stop while you still feel good."})
    if (series[-2].get("stress") or 0) >= 50:
        out.append({"when": "Daytime", "text": "Yesterday was stressful for your body, so take two 5-minute breathing breaks: in for 4 seconds, out for 6."})
    tn = tonight(series)
    if tn:
        asleep, need, wake = tn
        out.append({"when": f"After {clock(asleep - 8 * 60, 30)}", "text": "No more coffee, tea or energy drinks. Caffeine stays in your system for hours."})
        out.append({"when": f"By {clock(asleep - 3 * 60, 30)}", "text": "Finish dinner, and skip alcohol if you can. Both keep your heart rate up overnight."})
        out.append({"when": f"By {clock(asleep)}", "text": f"Be asleep. You need about {hm(need)} tonight; aim to get up around {clock(wake)}."})
    else:
        out.append({"when": "Tonight", "text": "Wear your watch to bed so tomorrow's advice is based on real data."})
    return out


def focus(series, untrained):
    week = series[-7:]
    beds = [b for b in (bed_min(r.get("bed")) for r in week) if b is not None]
    slept = vals(week, "sleep_h")
    stress = vals(series[-8:-1], "stress")
    if len(beds) >= 4 and statistics.pstdev(beds) > 60:
        return {"title": "A steady sleep schedule", "text": "Your hours are less of a problem than your timing. Keep bedtime within the same one-hour window for the next 7 nights and watch what HRV does."}
    if slept and mean(slept) < series[-1]["base_need"] - 0.75:
        return {"title": "More sleep", "text": "Nothing else will move your recovery as much. Try going to bed 30 minutes earlier all week."}
    if stress and mean(stress) >= 45:
        return {"title": "More calm in the day", "text": "Your body spends a lot of the day on alert. One walk and one breathing break every day is a realistic start."}
    if untrained:
        return {"title": "Getting moving again", "text": "Two or three easy 20–30 minute sessions this week. Consistency matters more than intensity."}
    return {"title": "Keep it steady", "text": "Sleep, stress and training are in balance. Don't change anything big."}


def build_coach(series: list[dict], ratio: float | None, no_night: bool, done: bool = False) -> dict:
    untrained = is_untrained(series)
    topics = [sleep_topic(series), hrv_topic(series), rhr_topic(series), stress_topic(series), activity_topic(series, ratio)]
    return {
        "summary": summary(series, no_night),
        "plan": plan(series, untrained, no_night, done),
        "focus": focus(series, untrained),
        "topics": [t for t in topics if t],
        "patterns": patterns(series),
    }
