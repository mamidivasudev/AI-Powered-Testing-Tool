# RecordOnce AI — Development Status

Last Updated: 2026-12-03
Current Phase: **Phase 5 — Advanced AI (Implemented)**

## Completed Modules (Phase 1)
- **Configuration (`config/settings.py`)**: Ollama config (`http://<your-ollama-host>:11434/`, `qwen2.5:7b`, `qwen2.5vl:7b`, `nomic-embed-text`), execution/safety bounds, storage directory management.
- **Core Domain Models (`core/models.py`)**: Pydantic v2 models for `ExecutionStatus`, `GoalStatus`, `AssertionType`, `ObservedElement`, `PageObservation`, `TestPlan`, `ToolCallRequest`, `ToolExecutionResult`, and `ExecutionReport`.
- **Ollama Client (`ai/ollama/client.py`)**: `/api/tags` model listing, health check, `/api/chat` JSON mode with fence stripping, timeout/connection/response exception hierarchy.
- **Playwright Browser Engine (`core/browser/engine.py`)**: Isolated Chromium context, service-worker blocking, download blocking, URL route validation, console error & failed request capture, unique-locator enforcement.
- **DOM Observer (`core/observation/dom_observer.py`)**: Compact element extraction with temporary refs (`e1..eN`), password masking, prioritized candidate locators, and SHA-256 page state fingerprinting.
- **Safety & Permission Engine (`core/safety/policy.py`)**: Deny-by-default URL/host allowlist, destructive action blocking (keywords + `data-action="destructive"` + `/delete` endpoints), secret masking.
- **Deterministic Assertion Engine (`core/assertions/engine.py`)**: Text exact/contains, element visibility/existence/absence/enabled/disabled, URL/title/input value checks.
- **Goal Tracker (`core/goals/tracker.py`)**: Structured multi-goal tracking with deterministic auto-completion when all mandatory goals pass (resolving the V0.1/V0.2 repeated-verify bug).
- **Loop Detector (`core/execution/loop_detector.py`)**: Repeated action/assertion detection with page fingerprinting, no-progress streak limit, max actions, and max duration bounds.
- **Controlled Tool Registry (`core/tools/registry.py`)**: Pydantic-validated schemas for 20 controlled tools and secret alias resolution (`{{TEST_USERNAME}}`, `{{TEST_PASSWORD}}`) inside `fill` only.
- **Test Planner & Agent Orchestrator (`core/planner/planner.py`, `core/agent/orchestrator.py`)**: `OBSERVE -> PLAN -> DECIDE -> VALIDATE -> ACT -> OBSERVE -> VERIFY` loop with JSON report output to `storage/reports/`.
- **Local HMS Demo (`demo_application/server.py`)**: Synthetic Hospital Management System (login, dashboard, patient registration/validation, patient search/list, delayed appointment booking, simulated destructive endpoints).
- **Entry Point (`app.py`, `setup.bat`)**: CLI (`--cli --demo`) and Tkinter Phase 1 runner.

## Completed Modules (Phase 2)
- **Domain & Endpoint Policies (`core/safety/policy.py`, `config/settings.py`)**: Wildcard host matching (`*.domain`), separation of `allowed_hosts` (navigation) vs `allowed_asset_hosts` (subresources), HTTP method allowlist (`DELETE` blocked by default), and blocked endpoint path patterns.
- **Per-Action Human Approval System (`core/approvals/manager.py`, `core/models.py`)**: `ApprovalRequest` & `ApprovalDecision` (`APPROVE_ONCE`, `REJECT`, `STOP`) with zero global bypass and default-reject when no reviewer callback is present.
- **Multi-Page, Tab & Iframe Browser Engine (`core/browser/engine.py`)**: `back`, `forward`, `refresh`, `list_tabs`, `switch_tab`, `switch_frame`, `read_table`, and `active_target` routing.
- **Enhanced DOM Observer (`core/observation/dom_observer.py`)**: Discovers tables, dialogs, alerts, iframes, and open shadow DOM elements; builds prioritized locators including `role=...[name="..."]`.
- **Extended Tool Registry (`core/tools/registry.py`)**: Added `back`, `forward`, `refresh`, `switch_tab`, `switch_frame`, `read_table`, `verify_table`, and human approval gating.

## Completed Modules (Phase 3)
- **PySide6 Desktop Shell (`ui/main_window.py`, `ui/themes/styles.py`)**: Dark navy/slate theme (plus Light theme toggle) and left sidebar navigation (`Dashboard`, `AI Testing`, `Projects`, `Test Cases`, `Test Suites`, `Test Data`, `History`, `Reports`, `Safety`, `Settings`).
- **Dashboard (`ui/screens/dashboard.py`)**: Execution KPIs, Ollama health check, browser status, recent executions table, Quick Start button.
- **AI Testing Assistant (`ui/screens/ai_testing.py`)**: Project/Environment selectors, URL/instruction/credentials, `Start AI Testing`, `Generate Plan`, `Pause`/`Resume`, `Stop`, `LIVE EXECUTION` timeline, live Screenshot Viewer, and bottom `Actions`/`Assertions`/`Duration` cards.
- **Projects & Environments (`ui/screens/projects.py`, `services/projects/store.py`)**: Create/manage projects and environment policies (`Local`, `Development`, `QA`, `UAT`, `Staging`, `Production` read-only by default).
- **Settings, History & Safety (`ui/screens/settings.py`, `ui/screens/secondary.py`)**: Ollama URL/model/parameter config with Test Connection & Refresh Models, JSON execution history viewer, active safety guardrails view.
- **Interactive Approval Modal (`ui/components/widgets.py`)**: Per-action `Approve Once` / `Reject` / `Stop Execution` dialog wired to `AgentOrchestrator`.
- **Pause/Resume & Live Events (`core/agent/orchestrator.py`)**: `pause_event` gating and real-time step/screenshot event emissions.

## Completed Modules (Phase 4)
- **SQLite Database & ORM (`database/models/entities.py`, `database/repositories/db.py`)**: SQLAlchemy tables for projects, environments, credential references, test cases & versions, datasets, test suites, execution runs, steps, assertions, safety events, and audit logs (`storage/recordonce.db`).
- **Secure Credential Manager (`core/credentials/manager.py`)**: Stores passwords in Windows Credential Manager (`keyring`) with zero plain-text passwords in SQLite.
- **Test Case, Suite & Dataset Services (`services/test_cases/service.py`, `services/test_suites/service.py`, `services/datasets/service.py`)**: CRUD, versioning, duplication, sequential suite execution (`stop_on_failure` / `continue_on_failure`), CSV/Excel/JSON dataset parsing, and template/synthetic variable rendering (`{{TIMESTAMP}}`, `{{UNIQUE_ID}}`).
- **Multi-Format Reporters (`reporting/exporters/exporter.py`)**: Export execution reports to HTML (Jinja2), PDF (ReportLab), Excel (OpenPyXL), and JSON.
- **Phase 4 PySide6 Screens (`ui/screens/test_management.py`, `ui/main_window.py`)**: Activated `Test Cases`, `Test Suites`, `Test Data`, and `Reports` in the sidebar.

## Completed Modules (Phase 5)
- **LangGraph Orchestration (`core/agent/langgraph_runner.py`)**: Compiled `StateGraph` (`observe -> decide -> act -> verify`) with conditional completion/continuation routing.
- **Vision AI (`ai/vision/analyzer.py`)**: Uses `qwen2.5vl:7b` via Ollama `/api/chat` on screenshots when DOM is insufficient; explicitly marks visual outputs as `is_verified_fact=False`.
- **AI Failure Analysis (`ai/analysis/failure_analyzer.py`)**: Separates deterministic `confirmed_facts` from `ai_hypotheses` and categorizes failures (`locator_issue`, `application_defect`, `test_data_issue`, `network_issue`, `safety_block`); integrated into `AgentOrchestrator` for failed/incomplete runs.
- **Self-Healing Suggestions (`ai/analysis/self_healer.py`)**: Suggests replacement locators when UI labels change (e.g. `Login` -> `Sign In`) while requiring human approval (`requires_human_approval=True`) and never altering objectives or expected results.
- **Record & Replay (`core/recording/builder.py`, `core/recording/manual_recorder.py`, `core/recording/exporters.py`, `core/replay/engine.py`, `core/agent/runner.py`, `services/recordings/service.py`)**: Secret-free AI & manual recording, deterministic zero-LLM replay under full `SafetyPolicyEngine` enforcement, deterministic `SelfHealer` + hybrid AI fallback, Playwright `.py`/JSON export, and PySide6 UI integration (mode selector, manual recorder overlay, View Steps editor).
- **CAPTCHA Detection & Human Intervention Manager (`core/observation/challenge_detector.py`, `core/approvals/intervention.py`, `core/browser/session_store.py`, `ui/components/widgets.py`)**: Detects Google reCAPTCHA v2/v3, hCaptcha, Turnstile, OTP/MFA, and expired sessions (including official QA test sitekeys); pauses execution and notifies the user to complete verification in the controlled browser without attempting any bypass; saves/reuses Playwright `storage_state` sessions; records all intervention events in `ExecutionReport`.

## Pending Modules (Upcoming Phases)
- **Phase 4**: SQLite + SQLAlchemy + Alembic persistence, Test Case & Suite management, Data-driven datasets, Windows Credential Manager keyring, HTML/PDF/Excel reporting.
- **Phase 5**: LangGraph orchestration, Vision AI (`qwen2.5vl:7b`), AI failure analysis, self-healing suggestions.
- **Phase 6**: Controlled API testing, read-only DB validation, scheduler.
- **Phase 7**: Knowledge Base & RAG (`nomic-embed-text` + vector DB).
- **Phase 8**: PyInstaller packaging, Windows installer, full documentation & security validation.

## Test Results
- `pytest -v` (Phases 1–5 + CAPTCHA/Intervention/Session tests): **31 passed in 67.37s**.
- Live Ollama E2E (`app.py --cli --demo --headless` against `http://<your-ollama-host>:11434/` with `qwen2.5:7b`): Login **PASS** (`18.92s`, `3` actions) & Multi-page HMS Patient Registration **PASS** (`47.83s`, `12` actions).

## Known Limitations
- Phase 1 restricts target URLs to `localhost` / `127.0.0.1` by default (`ExecutionConfig.allowed_hosts`).
- GUI is still Tkinter until Phase 3 introduces PySide6.
- Credentials are passed in-memory in Phase 1; OS keyring integration arrives in Phase 4.

## Security Considerations
- Webpage text/attributes are framed as untrusted data in the AI system prompt.
- Destructive actions are blocked by default even when disguised behind non-delete labels (`Cleanup Records` with `data-action="destructive"`).
- Raw passwords are masked in observations, logs, step records, and JSON reports.

## Next Development Tasks
1. Begin **Phase 6 — Advanced Testing** (controlled API testing, read-only database validation, scheduler, regression testing).


## Review fixes (Dec 2026)
See README for the new status/safety semantics. Added tests: tests/unit/test_review_fixes.py, tests/integration/test_review_fixes_agent.py.
