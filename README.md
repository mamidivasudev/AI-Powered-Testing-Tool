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
