# Forma

Your Garmin data turned into three numbers and a few plain sentences, on your phone,
updated automatically every hour. Free: it runs on GitHub's free scheduled jobs
and GitHub Pages.

- **Recovery (0–100%)**: last night's HRV and resting heart rate compared with *your*
  last 30 days, plus how much of the sleep you needed you got.
  67%+ high · 34–66% medium · under 34% low.
- **Effort (0–10)**: how hard a day or workout was, from Garmin's training load.
- **Sleep (%)**: hours slept ÷ hours needed (your base need plus extra after hard days
  or short nights).
- **Coaching** (`forma/coach.py`): a plan for today with a target bedtime, one focus for the
  week, and for sleep, HRV, resting heart rate, stress and activity: what the data says, what
  it usually means and what to do. After 14 nights it also shows your personal patterns.

## How it works

```
GitHub Actions (every hour)
  └─ build.py ──► Garmin Connect (with your saved, encrypted login)
       ├─ scores the data (forma/analyze.py)
       ├─ state/*.enc       encrypted history + login (only the job can read it)
       └─ docs/data.enc     encrypted dashboard data
GitHub Pages serves docs/ ──► your phone unlocks it with your password
```

The repository is public, because that's what makes Pages and Actions free. All of your data in it is
encrypted. The code is visible, but your health numbers and Garmin login are not.

## Setup (once, ~10 minutes)

1. **GitHub account**: sign up free at <https://github.com/signup> if you don't have one.
2. **Log GitHub in on this PC**: open a terminal in this folder and run
   `gh auth login` (choose GitHub.com → HTTPS → "Login with a web browser").
3. **Run the setup**:
   ```
   ~\.forma-venv\Scripts\python setup.py
   ```
   It asks for your Garmin email and password (and a 2-step code if you use one),
   then for a dashboard password. It creates the repository, stores the secrets,
   turns on the web page and starts the first update. At the end it prints your
   dashboard address, something like `https://<you>.github.io/forma/`.
4. **On your phone**: open that address, unlock it, then **Share → Add to Home Screen**
   (iPhone) or **⋮ → Add to Home screen** (Android). It opens like an app.

To preview it with sample data, add `?demo` to the address (password: `demo`).

## Day to day

Nothing to do. Wear the watch and let the Garmin Connect app sync. Recovery shows up
after the first update that runs once last night has synced.

- **Change your sleep need or timezone**: edit `config.json` on GitHub (pencil icon).
- **Force an update now**: the repository's **Actions** tab → *Update dashboard* → *Run workflow*.
- **If an update fails**, GitHub emails you. If the message says the Garmin login
  expired, run `~\.forma-venv\Scripts\python setup.py --relogin` on this PC.

## Notes and limits

- This uses the unofficial `garminconnect` library (Garmin has no free personal
  API). If Garmin changes its login, updates can stop until the library is fixed.
  Then `pip install -U garminconnect` and bump `requirements.txt`.
- For the first ~5 days Recovery shows Garmin's own readiness or Body Battery while
  it learns your normal (marked "Calibrating").
- These scores are guidance for training and habits, not medical advice.
- `.local-secrets` (on this PC only) holds the key needed for `--relogin`. Don't share it.
