"""Forma: fetch Garmin data, score it, publish the encrypted dashboard data.

Runs in GitHub Actions on a schedule. Needs these environment variables:
  STATE_KEY            random key that protects tokens + history in the repo
  DASHBOARD_PASSWORD   the password you type on your phone
  GARMIN_EMAIL / GARMIN_PASSWORD   optional: lets it log in again by itself
                                   if the saved login ever expires (no 2FA)

  python build.py --demo   builds docs/demo.enc from made-up data (password: demo)
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from forma import analyze, crypto

ROOT = Path(__file__).parent
STATE = ROOT / "state"
DOCS = ROOT / "docs"
log = logging.getLogger("forma")


def load_cfg() -> dict:
    return json.loads((ROOT / "config.json").read_text(encoding="utf-8"))


def read_state(name: str, key: str) -> bytes | None:
    p = STATE / name
    return crypto.decrypt_state(p.read_bytes(), key) if p.exists() else None


def write_state_if_changed(name: str, data: bytes, key: str) -> bool:
    if read_state(name, key) == data:
        return False
    STATE.mkdir(exist_ok=True)
    (STATE / name).write_bytes(crypto.encrypt_state(data, key))
    return True


def write_dashboard_if_changed(payload: dict, password: str, path: Path) -> bool:
    data = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode()
    if path.exists():
        try:
            if crypto.decrypt_from_browser_format(path.read_text(), password) == data:
                return False
        except Exception:
            pass  # password changed or file corrupt: just rewrite it
    path.write_text(crypto.encrypt_for_browser(data, password))
    return True


def env(name: str, required: bool = True) -> str | None:
    v = os.environ.get(name) or None
    if required and not v:
        sys.exit(f"Missing environment variable {name} (add it as a GitHub secret)")
    return v


def run_live() -> None:
    from garminconnect import Garmin
    from forma.fetch import update_history

    cfg = load_cfg()
    key = env("STATE_KEY")
    password = env("DASHBOARD_PASSWORD")
    today = datetime.now(ZoneInfo(cfg.get("timezone", "UTC"))).date()

    history = json.loads(read_state("history.enc", key) or b"{}")
    tokens = read_state("tokens.enc", key)

    with tempfile.TemporaryDirectory() as tmp:
        token_file = Path(tmp) / "garmin_tokens.json"
        if tokens:
            token_file.write_bytes(tokens)
        email, gpass = env("GARMIN_EMAIL", False), env("GARMIN_PASSWORD", False)
        if not tokens and not (email and gpass):
            sys.exit("No saved Garmin login in state/tokens.enc and no GARMIN_EMAIL/GARMIN_PASSWORD secrets. Run setup.py on your PC.")
        client = Garmin(email, gpass)
        try:
            client.login(tmp)
        except Exception as e:
            sys.exit(f"Garmin login failed: {e}\nRun `python setup.py --relogin` on your PC to log in again.")

        fetched = update_history(client, history, today)
        log.info("fetched %d day(s)", len(fetched))

        # the library refreshes tokens as it goes; keep the newest copy
        if token_file.exists():
            if write_state_if_changed("tokens.enc", token_file.read_bytes(), key):
                log.info("login tokens refreshed")

    if write_state_if_changed("history.enc", json.dumps(history, sort_keys=True).encode(), key):
        log.info("history updated")

    payload = analyze.build_payload(history, today, cfg)
    if write_dashboard_if_changed(payload, password, DOCS / "data.enc"):
        log.info("dashboard updated: %s", payload["headline"])
    else:
        log.info("no change")


def run_demo() -> None:
    from forma.demo import make_history
    from datetime import date

    cfg = load_cfg()
    today = date.today()
    payload = analyze.build_payload(make_history(today), today, cfg)
    payload["demo"] = True
    out = DOCS / "demo.enc"   # open the page with ?demo to see it
    write_dashboard_if_changed(payload, "demo", out)
    print(json.dumps({k: payload[k] for k in ("headline", "effort_target", "insights")}, indent=2))
    print(f"recovery={payload['now']['recovery']} sleep={payload['now']['sleep_h']}h -> wrote {out} (password: demo)")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", action="store_true")
    args = ap.parse_args()
    run_demo() if args.demo else run_live()
