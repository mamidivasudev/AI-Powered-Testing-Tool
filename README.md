# RecordOnce AI

AI-driven web test automation: a local Ollama model decides the next browser action, Playwright performs it,
and **deterministic assertions** (not the model) decide PASS / FAIL.

## Setup (Windows)
1. Install Python 3.11, 3.12 or 3.13.
2. Run `setup.bat` (creates the venv, installs requirements, installs Chromium).
3. Copy `.env.example` to `.env` and set `RECORDONCE_OLLAMA_URL` (and the model if you use another one).
   Ollama must be running and reachable.
4. Run `start.bat` and click **Start AI Testing**.

CLI: `python app.py --cli --demo --headless` (flags override `.env`; unset flags use `.env`).
Record & Replay CLI: `--mode auto|ai|replay`, `--record-url <url>`, `--recording <id>`.

## Record and Replay Modes
* **Auto (`--mode auto`, default)**: Replays the active recording for a test case if one exists; otherwise runs AI mode and saves a recording on `PASS`.
* **AI only (`--mode ai`)**: Runs Ollama + Playwright and captures successful state-changing steps (`RecordingBuilder`).
* **Replay only (`--mode replay`)**: Replays saved steps without calling Ollama. If a locator breaks, deterministic `SelfHealer` runs first; if `allow_ai_fallback=True`, `AgentOrchestrator` can take over (`hybrid` mode) and save a new recording version on `PASS`.
* **Manual recording**: Click **Record manually** in the UI (or `--record-url`) to record browser interactions directly.
* **Security**: Passwords (`type="password"`) and resolved `{{SECRET}}` / dataset values are NEVER stored in recordings or exported Playwright `.py` scripts (`os.environ[...]`). Replays enforce the exact same `SafetyPolicyEngine` rules as AI runs.

Optional extras (LangGraph experiment): `pip install -r requirements-advanced.txt`.
Tests: `python -m pytest` (or just `pytest`; `pytest.ini` sets the path). Tests use a temporary storage folder.

## Auto Explore Menus (smoke test every menu & tab)
Logs in (if credentials are given), then visits every safe menu, sidebar entry and sub-tab depth-first and flags blank pages,
error pages, HTTP 4xx/5xx from the app's own API, failed requests and console errors. Logout/delete/reset-style entries
and links to other hosts are skipped. Each run is saved to **History** and a failed run can be logged as a defect.

* **Desktop:** AI Test Assistant -> **Auto Explore Menus** (uses the User/Pass fields or the saved credential, the selected
  environment's allowed hosts and read-only rules, and the optional session name).
* **CI / command line:**
  ```
  set RECORDONCE_USERNAME=qa_user
  set RECORDONCE_PASSWORD=...        (or: --cred-alias <keyring alias>)
  python cli.py explore --url https://qa.example.com/login --max-menus 30 --junit
  ```
  Only the `--url` host is allowed (add more with `--allow-host`). Images, fonts and stylesheets load from any host; scripts and data requests only from the app and the allowed asset hosts (add one with `--asset-host`). Exit code `0` = every menu loaded cleanly, `1` = issues found,
  `2` = bad arguments. Passwords are never passed on the command line.

### Deep mode: automatic form testing
Add `--deep` (CLI) or tick **Auto Explore: also test forms** (desktop) and every screen's forms are exercised too, with no LLM
and no setup. For each non-destructive form it runs: **empty submit** (required fields must block it, or the server must answer
without errors), **format validation** (malformed e-mail / URL / out-of-range numbers must be rejected by the field) and a
**valid submit** with clearly synthetic data (`QA AutoTest`, `qa.autotest@example.com`, ...). Failures = HTTP 5xx, failed requests,
console errors, error/blank pages. An HTTP 4xx or an app validation message is *not* a failure: the sample data is generic.

* **Safe by default:** GET forms (search/filter) are submitted; **POST forms are only submitted with `--submit-forms`** (desktop:
  "...and submit sample data"), which creates test records, so use it on test environments only. It is ignored for read-only
  environments such as Production.
* **Never touched:** delete/cleanup/destructive forms, password forms, file uploads, and anything the safety policy blocks or
  that would need human approval. Skipped forms are counted in the report summary.

### Safe in-page clicking
Add `--interact` (CLI) or tick **Auto Explore: also try buttons & filters** (desktop) to go beyond menus on live admin panels:
Add / New / Edit / View / Filter / date buttons are opened and closed again (Close, Cancel or Escape), search boxes get
`autotest`, and filter dropdowns outside tables are switched and restored. Save, Delete, Export, Approve and similar buttons,
per-row dropdowns and checkboxes, and on/off switches are never touched. A filter checkbox (next to a dropdown or a
Search button) is ticked, searched and put back.

Nothing is saved: while clicking, data-changing requests (PUT/PATCH/DELETE and non-search POSTs, including Firestore writes)
are blocked in the browser and reported as *"tried to save data - BLOCKED"*. After any block the guard stays on for the rest
of the run, and `--submit-forms` is ignored. **Limit:** data sent over WebSockets (e.g. Firebase Realtime Database) cannot be
blocked; only the never-touched button list protects there. Try it on a test environment first.

### Running everything in CI (GitHub Actions)
`.github/workflows/ci.yml` runs on every push/PR: the full test suite, and a deep Auto Explore of the bundled demo app
(`python -m demo_application`). Run it manually (**Actions -> RecordOnce AI CI -> Run workflow**) to also:
* Auto Explore **your own app**: enter `target_url` and choose deep / submit options. Add repository secrets
  `EXPLORE_USERNAME` and `EXPLORE_PASSWORD` for the login.
* Replay **saved suites**: commit a Backup ZIP (Settings -> Backup Data), give its path as `backup_zip` and the `suite_id`;
  the job runs `cli.py restore-backup` then `cli.py run-suite --mode replay --junit`.
JUnit XML and JSON reports are uploaded as build artifacts.

## How results are decided
* **PASS** needs at least one *predefined* expected result that was verified after real page changes.
* Expected-result syntax (separate several with `|`): plain text = page text contains it,
  `url:/dashboard` = URL contains it, `title:Dashboard` = page title contains it.
* No expected result? A run can only end `REVIEW REQUIRED` (AI-chosen checks passed) or `INCOMPLETE`, never PASS.
* The model's own `verify_*` calls are hints. They never fail a run; only the plan's assertions do.

## Statuses
`PASS`, `FAIL`, `BLOCKED` (a real safety/permission block), `INCOMPLETE` (limits, loops, repeated failures,
nothing verified), `REVIEW REQUIRED`, `CANCELLED`, `ERROR`.
Invalid model output (unknown tool, stale element ref) is reported back to the model and retried; it is not a block.

## Safety model
* Deny-by-default hosts. `localhost` only matches the **target URL's port** (plus 80/443); write `host:port`
  to be explicit. Subresource/API requests are checked too.
* Destructive controls are detected by keywords, `data-action="destructive"`, link/form targets and endpoint
  patterns. This is a heuristic: use environments with `allow_destructive=False` for real systems.
* Keyboard activation (Enter/Space) goes through the same checks as clicks.
* **Read-only environments** allow only GET/HEAD/OPTIONS plus login/search requests.
* Secrets live in the OS keyring (Test Data screen) and are masked in logs and reports.
* Saved sessions (`storage/sessions`) contain cookies: keep that folder private.

## Data
Everything is stored under `storage/` (override with `RECORDONCE_STORAGE_DIR`): SQLite DB, reports (JSON/HTML/PDF/XLSX),
screenshots, Playwright traces (kept for runs that do not PASS: `npx playwright show-trace <file>.zip`), sessions.
Older databases are upgraded automatically (missing columns are added).

## Limits
Windows GUI, live Ollama and real-world sites depend on your model quality. Stop is cooperative and may wait for an
ongoing request. This is not a general-purpose security sandbox.
