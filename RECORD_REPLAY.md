# RecordOnce AI — Record and Replay Architecture

## 1. Overview
RecordOnce AI combines **AI-first autonomous discovery** with **deterministic, secret-free replay**:
- **AI mode**: `AgentOrchestrator` observes the DOM, asks Ollama for the next tool call, validates it with `SafetyPolicyEngine`, and captures successful state-changing steps via `RecordingBuilder`.
- **Replay mode**: `ReplayEngine` executes saved `Recording` steps directly through `BrowserEngine` and `SafetyPolicyEngine` with **zero LLM calls**, cutting execution time to a fraction of an AI run.
- **Auto mode (default)**: Replays the active `Recording` if one exists for the `TestCase`; otherwise runs AI mode and saves a new `Recording` on `PASS`.

## 2. Data Model (`core/models.py` & `database/models/entities.py`)
- `RecordedLocator`: Ranked locator (`testid` → `role` → `id` → `name` → `placeholder` → `label` → `text` → `css`, max 6).
- `RecordedStep`: Action, ranked locators, sanitized `value` (only `{{PLACEHOLDERS}}`, never real secrets), `url_before`, `url_after` (path only), `element_fingerprint` (`tag`, `role`, `accessible_name`, `text`, `input_type`, `label`, `placeholder`), `wait_after`, `sensitive`, and `source` (`ai` | `manual`).
- `Recording`: Versioned per `test_case_id` in SQLite (`recordings` table with `ON DELETE CASCADE`), storing `steps`, `assertions` (`AssertionSpec`), `placeholders`, `needs_update`, and `stats`.

## 3. Security & Secret Handling
1. **No secrets in recordings**: `RecordingBuilder` replaces resolved secrets (longest-first) with `{{SECRET_KEY}}` and always forces `type="password"` inputs to `{{TEST_PASSWORD}}`. `ManualRecorder` masks `type="password"` in the browser listener before the value ever reaches Python.
2. **Load-time & save-time rejection**: `validate_recording_secret_free` rejects any recording containing a non-placeholder value on a `password` input.
3. **Identical safety boundary on replay**: `ReplayEngine` pins the target URL, enforces `validate_network_request` (including `read_only` and `allowed_hosts`), re-reads live DOM attributes (`data-action`, `form-action`, etc.), runs `SafetyPolicyEngine.validate_tool_call` / `validate_key_press`, and honors per-action `ApprovalManager` prompts.
4. **Deterministic PASS/FAIL**: `AssertionEngine` + baseline-change checks decide `PASS`/`FAIL`—completing replay steps without a passed assertion never produces `PASS`.

## 4. Healing & AI Fallback Decisions
1. **Locator resolution**: `ReplayEngine` tries `step.locators` in priority order and accepts a locator only if it matches **exactly 1 visible element** whose `fingerprint_matches()` score is ≥ `0.6` (matching `tag` and `input_type`).
2. **Deterministic Self-Healing (no LLM)**: If all locators fail, `SelfHealer.suggest()` inspects the live DOM. If confidence ≥ `heal_min_confidence` (`0.8`) and `SafetyPolicyEngine` allows the suggested element, `ReplayEngine` executes the healed step, logs `"healed step N"`, and marks `needs_update=True`.
3. **Hybrid AI Fallback**: If deterministic healing fails and `allow_ai_fallback=True` with a `fallback_orchestrator`, `ReplayEngine` hands over the live `BrowserEngine` session to `AgentOrchestrator` for the remaining goals (`mode="hybrid"`, `replay_status="healed_by_ai"`). On `PASS`, a **new** recording version is saved and activated while keeping the older version inactive.
4. **Assertion Mismatch = `FAIL` (no fallback)**: If all steps ran cleanly but expected assertions fail, `ReplayEngine` returns `FAIL` immediately without calling AI.

## 5. Design Choices for Ambiguities
- **Explicit `replay` mode with `allow_ai_fallback`**: `run_test_case(..., mode="replay")` uses `fallback_orchestrator` when `settings.execution.allow_ai_fallback=True` (disabled when `allow_ai_fallback=False` or when no orchestrator is passed).
- **Password inputs in exports**: `export_playwright_python` maps `{{VAR}}` to `os.environ['VAR']` and uses `expect(...)` for assertions, ensuring exported `.py` scripts contain zero secrets.
