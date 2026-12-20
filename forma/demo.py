"""Made-up but realistic data, only for previewing the dashboard (build.py --demo)."""
from __future__ import annotations

import random
from datetime import date, timedelta


def make_history(today: date, days: int = 60, seed: int = 7) -> dict:
    rnd = random.Random(seed)
    hist = {"days": {}, "activities": {}}
    for i in range(days, -1, -1):
        d = today - timedelta(days=i)
        key = d.isoformat()
        hard_yesterday = (d - timedelta(days=1)).weekday() in (1, 3, 5)
        sleep_h = rnd.gauss(7.2, 0.6) - (0.9 if i == 0 else 0)
        hrv = rnd.gauss(58, 4) - (6 if hard_yesterday else 0) - (9 if i == 0 else 0)
        rhr = round(rnd.gauss(52, 1.2) + (2 if hard_yesterday else 0) + (3 if i == 0 else 0))
        total = int(sleep_h * 3600)
        bed = f"{23 + rnd.choice([0, 0, 0, 1]) - 24 * 0:02d}:{rnd.randint(0, 59):02d}".replace("24:", "00:")
        hist["days"][key] = {
            "date": key, "hrv": round(hrv), "rhr": rhr,
            "sleep": {"total_s": total, "deep_s": int(total * .18), "rem_s": int(total * .22),
                      "light_s": int(total * .55), "awake_s": int(total * .05),
                      "bed": bed, "wake": "07:1" + str(rnd.randint(0, 9)), "score": rnd.randint(60, 90)},
            "steps": rnd.randint(6000, 14000), "stress": rnd.randint(22, 48),
            "im_mod": rnd.randint(10, 40), "im_vig": rnd.randint(0, 10),
            "bb_wake": rnd.randint(55, 95),
        }
        if d.weekday() in (1, 3, 5) and i > 0:
            load = rnd.randint(140, 260)
            hist["activities"][str(1000 + i)] = {
                "id": 1000 + i, "name": "Morning run" if d.weekday() != 5 else "Long run",
                "type": "running", "start": f"{key} 08:00:00", "date": key,
                "dur_s": load * 20, "dist_m": load * 60, "avg_hr": rnd.randint(140, 158),
                "load": load, "te_aer": round(rnd.uniform(2.5, 4.2), 1), "kcal": load * 3,
            }
        elif d.weekday() == 0 and i > 0:
            hist["activities"][str(1000 + i)] = {
                "id": 1000 + i, "name": "Strength", "type": "strength_training",
                "start": f"{key} 19:00:00", "date": key, "dur_s": 2700, "avg_hr": 112,
                "load": rnd.randint(40, 70), "te_aer": 1.8, "kcal": 280,
            }
    return hist
