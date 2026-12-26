"""End-to-end check with a fake Garmin client shaped like the real API responses.

Run:  python -m tests.test_pipeline
"""
import json
import os
import random
import shutil
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import build  # noqa: E402
from forma import crypto  # noqa: E402
from forma.fetch import update_history  # noqa: E402
import forma.fetch as fetch_mod  # noqa: E402

fetch_mod.PAUSE = 0


class FakeGarmin:
    calls = 0

    def __init__(self, *a, **k):
        self.rnd = random.Random(1)

    def login(self, tokenstore=None):
        p = Path(tokenstore) / "garmin_tokens.json"
        old = json.loads(p.read_text()) if p.exists() else {"n": 0}
        p.write_text(json.dumps({"n": old["n"] + 1}))   # simulate a token refresh

    def _c(self):
        FakeGarmin.calls += 1

    def get_sleep_data(self, d):
        self._c()
        t = int(self.rnd.gauss(7.3, .5) * 3600)
        base = 1_700_000_000_000
        return {"dailySleepDTO": {"calendarDate": d, "sleepTimeSeconds": t, "deepSleepSeconds": t // 5,
                                  "lightSleepSeconds": t // 2, "remSleepSeconds": t // 5, "awakeSleepSeconds": 900,
                                  "sleepStartTimestampLocal": base, "sleepEndTimestampLocal": base + t * 1000,
                                  "sleepScores": {"overall": {"value": 77}}},
                "avgOvernightHrv": 55, "restingHeartRate": 50}

    def get_hrv_data(self, d):
        self._c()
        return {"hrvSummary": {"lastNightAvg": round(self.rnd.gauss(55, 4)), "status": "BALANCED"}}

    def get_stats(self, d):
        self._c()
        return {"restingHeartRate": round(self.rnd.gauss(50, 1)), "totalSteps": 9000, "averageStressLevel": 30,
                "bodyBatteryAtWakeTime": 80, "moderateIntensityMinutes": 20, "vigorousIntensityMinutes": 5}

    def get_training_readiness(self, d):
        self._c()
        raise RuntimeError("not supported on this watch")   # must not break the run

    def get_activities_by_date(self, s, e):
        self._c()
        return [{"activityId": 99, "activityName": "Run", "activityType": {"typeKey": "running"},
                 "startTimeLocal": f"{e} 07:00:00", "duration": 3000, "distance": 9000,
                 "averageHR": 150, "activityTrainingLoad": 180}]


def main():
    tmp = Path(tempfile.mkdtemp())
    try:
        for d in ("docs", "state"):
            (tmp / d).mkdir()
        shutil.copy(ROOT / "config.json", tmp / "config.json")
        build.ROOT, build.STATE, build.DOCS = tmp, tmp / "state", tmp / "docs"

        key = crypto.new_state_key()
        os.environ.update(STATE_KEY=key, DASHBOARD_PASSWORD="correct horse battery",
                          GARMIN_EMAIL="", GARMIN_PASSWORD="")
        (tmp / "state" / "tokens.enc").write_bytes(crypto.encrypt_state(b'{"n": 0}', key))

        import garminconnect
        garminconnect.Garmin = FakeGarmin

        build.run_live()
        first_calls = FakeGarmin.calls
        hist = json.loads(crypto.decrypt_state((tmp / "state" / "history.enc").read_bytes(), key))
        assert len(hist["days"]) == 42, len(hist["days"])
        assert json.loads(crypto.decrypt_state((tmp / "state" / "tokens.enc").read_bytes(), key))["n"] == 1
        payload = json.loads(crypto.decrypt_from_browser_format((tmp / "docs" / "data.enc").read_text(),
                                                                "correct horse battery"))
        assert payload["now"]["recovery"] is not None and not payload["now"]["calibrating"]
        assert payload["activities"][0]["effort"] > 0
        assert payload["coach"]["plan"] and len(payload["coach"]["topics"]) == 5
        print("run 1 ok:", first_calls, "API calls;", payload["headline"], "| recovery", payload["now"]["recovery"])

        FakeGarmin.calls = 0
        build.run_live()
        assert FakeGarmin.calls == 3 * 4 + 1, FakeGarmin.calls   # only the last 3 days are re-read
        print("run 2 ok:", FakeGarmin.calls, "API calls (incremental)")

        # wrong password must not decrypt
        try:
            crypto.decrypt_from_browser_format((tmp / "docs" / "data.enc").read_text(), "wrong")
            raise AssertionError("decrypted with wrong password")
        except Exception as e:
            assert not isinstance(e, AssertionError)
        print("encryption ok")

        # empty history -> calibrating fallback path must not crash
        from forma import analyze
        p = analyze.build_payload({"days": {}, "activities": {}}, date.today(), {"sleep_need_hours": 8})
        assert p["now"]["recovery"] is None
        print("no-data path ok:", p["headline"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
