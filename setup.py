"""One-time setup, run on your own PC:  python setup.py

It will:
  1. log in to Garmin (you type your password here; 2-step codes work too)
  2. save that login, encrypted, so GitHub can reuse it every day
  3. create your GitHub repository, store the secrets, turn on the web page
  4. start the first update and print your dashboard address

If the cloud job ever reports that the Garmin login expired:
  python setup.py --relogin
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LOCAL = ROOT / ".local-secrets"   # stays on this PC (gitignored)
sys.path.insert(0, str(ROOT))

from forma import crypto  # noqa: E402

WIN_TOOL_DIRS = [
    Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "GitHub CLI",
    Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Git" / "cmd",
    Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Git" / "cmd",
]


def tool(name: str) -> str:
    found = shutil.which(name)
    if not found:
        for d in WIN_TOOL_DIRS:
            for ext in ("", ".exe"):
                if (d / f"{name}{ext}").exists():
                    return str(d / f"{name}{ext}")
        sys.exit(f"'{name}' is not installed. See README.md, step 1.")
    return found


def run(*args, input: str | None = None, check=True, capture=True) -> str:
    exe = tool(args[0])
    r = subprocess.run([exe, *args[1:]], cwd=ROOT, input=input, text=True,
                       capture_output=capture)
    if check and r.returncode != 0:
        sys.exit(f"Command failed: {' '.join(args[:3])}...\n{(r.stderr or '').strip()}")
    return (r.stdout or "").strip()


def say(msg: str) -> None:
    print(f"\n==> {msg}")


def garmin_login() -> tuple[bytes, str, str]:
    from garminconnect import Garmin

    email = input("Garmin email: ").strip()
    password = getpass.getpass("Garmin password (hidden as you type): ")
    with tempfile.TemporaryDirectory() as tmp:
        client = Garmin(email, password,
                        prompt_mfa=lambda: input("Garmin 2-step verification code: ").strip())
        try:
            client.login(tmp)
        except Exception as e:
            sys.exit(f"Garmin login failed: {e}")
        name = client.get_full_name() or "you"
        tokens = (Path(tmp) / "garmin_tokens.json").read_bytes()
    print(f"Logged in to Garmin as {name}.")
    return tokens, email, password


def load_local() -> dict:
    return json.loads(LOCAL.read_text()) if LOCAL.exists() else {}


def relogin() -> None:
    local = load_local()
    if "STATE_KEY" not in local:
        sys.exit("No .local-secrets file here; run the full `python setup.py` instead.")
    say("Logging in to Garmin again")
    tokens, *_ = garmin_login()
    run("git", "pull", "--rebase", "--autostash")
    (ROOT / "state").mkdir(exist_ok=True)
    (ROOT / "state" / "tokens.enc").write_bytes(crypto.encrypt_state(tokens, local["STATE_KEY"]))
    run("git", "add", "state/tokens.enc")
    run("git", "commit", "-m", "Refresh Garmin login")
    run("git", "push")
    run("gh", "workflow", "run", "update.yml")
    say("Done. The dashboard will refresh in a couple of minutes.")


def full_setup(repo_name: str) -> None:
    say("Checking GitHub login")
    if subprocess.run([tool("gh"), "auth", "status"], capture_output=True).returncode != 0:
        sys.exit("You're not logged in to GitHub yet. Run:  gh auth login   (then run this again)")
    me = json.loads(run("gh", "api", "user"))
    login, uid = me["login"], me["id"]
    print(f"GitHub account: {login}")

    say("Step 1/4: Garmin login")
    tokens, email, gpass = garmin_login()

    say("Step 2/4: Dashboard password")
    print("This is what you'll type on your phone. Use something long (a short sentence works well).")
    while True:
        p1 = getpass.getpass("Choose a dashboard password: ")
        if len(p1) < 10:
            print("Please use at least 10 characters.")
            continue
        if getpass.getpass("Type it again: ") == p1:
            break
        print("They didn't match, try again.")
    keep_pw = input("\nAlso store your Garmin password in GitHub's encrypted secrets so it can log\n"
                    "in again by itself if the saved login ever expires? (doesn't work with\n"
                    "2-step verification) [y/N]: ").strip().lower() == "y"

    local = load_local()
    state_key = local.get("STATE_KEY") or crypto.new_state_key()
    LOCAL.write_text(json.dumps({"STATE_KEY": state_key, "repo": repo_name}))
    (ROOT / "state").mkdir(exist_ok=True)
    (ROOT / "state" / "tokens.enc").write_bytes(crypto.encrypt_state(tokens, state_key))

    say("Step 3/4: Creating your GitHub repository")
    if not (ROOT / ".git").exists():
        run("git", "init", "-b", "main")
    run("git", "config", "user.name", login)
    run("git", "config", "user.email", f"{uid}+{login}@users.noreply.github.com")
    run("git", "add", "-A")
    run("git", "commit", "-m", "Set up Forma", check=False)
    if not run("git", "remote", check=False):
        run("gh", "repo", "create", repo_name, "--public", "--source", ".", "--remote", "origin",
            "--description", "Personal recovery dashboard (data is encrypted)")
    run("git", "push", "-u", "origin", "main")

    secrets = {"STATE_KEY": state_key, "DASHBOARD_PASSWORD": p1}
    if keep_pw:
        secrets.update(GARMIN_EMAIL=email, GARMIN_PASSWORD=gpass)
    for name, value in secrets.items():
        run("gh", "secret", "set", name, input=value)
        print(f"  saved secret {name}")

    say("Step 4/4: Turning on the web page and starting the first update")
    repo = f"{login}/{repo_name}"
    run("gh", "api", "-X", "POST", f"repos/{repo}/pages", "-f", "build_type=legacy",
        "-f", "source[branch]=main", "-f", "source[path]=/docs", check=False)
    run("gh", "workflow", "run", "update.yml")

    url = f"https://{login.lower()}.github.io/{repo_name}/"
    say("All set!")
    print(f"""
  Your dashboard:  {url}
  (the first update takes ~3 minutes; the page itself can take up to 10 minutes to appear the first time)

  On your phone: open that address, unlock it, then use "Add to Home Screen".
  Progress of updates:  https://github.com/{repo}/actions
""")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--relogin", action="store_true", help="log in to Garmin again")
    ap.add_argument("--repo", default="forma", help="GitHub repository name (default: forma)")
    a = ap.parse_args()
    relogin() if a.relogin else full_setup(a.repo)
