# Changelog — RecordOnce AI Upgrade (Milestones 1–8)

## Milestone 1 — Critical Testing Correctness
- Added negative/regex/exact-URL assertions (`text_not_contains`, `text_not_equals`, `text_regex`, `element_hidden`, `url_equals`) with configurable `observation_wait_ms`.
- Added step-level (`step_id`, `step_index`) and `hard`/`soft` assertions in `ReplayEngine`.
- Fixed assertion version consistency (`resolve_replay_assertions`) and strict `Replay Only` isolation (`fallback_orchestrator=None`).
- Added Assertion Editor tab (`AssertionEditDialog`) in `ViewStepsDialog`.

## Milestone 2 — Complete Test Authoring
- Added No-Code Step Builder (`StepEditDialog`, 20 action keywords, enable/disable, cleanup, comments) in `ViewStepsDialog`.
- Added Visual Element Inspector (`ElementPicker`) with hover highlight and ranked locators + XPath fallback.
- Enhanced Manual Recorder toolbar (`Undo Step`, `Add Assertion`, `Cancel`, `Stop & Review`).
- Extended `TestCaseRow` lifecycle (`Draft` → `Approved` → `Active` → `Deprecated`/`Archived`) + 3-tab editor + Keyword/BDD/CSV/Excel/JSON import (`keyword_parser.py`).
- Added Manual Test Execution Mode (`ManualTestExecutionDialog`).

## Milestone 3 — Data and Regression
- Added `SyntheticDataGenerator` and `VariableScopeStore` (`services/datasets/variables.py`).
- Added per-row `EXPECTED_RESULT` support, row enable/disable, sensitive column masking, and `DatasetEditorDialog`.
- Added `ReusableComponentRow` and `ComponentService` (`services/components/service.py`) with dependency tracking.
- Added `TestSuiteService` failed-only reruns, suite duplication/deletion, filtering, and controlled parallel execution.

## Milestone 4 — Reporting and Evidence
- Extended `ExecutionReport` metadata (`project_name`, `test_case_id`, `build_version`, `browser`, `ai_model`, `masked_test_data`, `failure_category`).
- Added `reporting/comparison.py` (`classify_failure`, `compare_runs`).
- Added CSV & JUnit XML exports (`ReportExporter.export_csv`, `export_junit_xml`).
- Added Screenshot Gallery & Run Comparison in `HistoryScreen`.

## Milestone 5 — Defect and Release Management
- Added `BuildRow` / `BuildService` (`services/releases/service.py`) with cross-build comparison.
- Added `RequirementRow` / `RequirementService` (`services/requirements/service.py`) with file import & RTM (`build_rtm`).
- Added `DefectRow` / `DefectHistoryRow` / `DefectService` (`services/defects/service.py`) with retesting workflow.
- Added `BuildsDialog`, `RequirementsRTMDialog`, and `DefectsDialog` (`ui/screens/quality.py`).

## Milestone 6 — Advanced AI Capabilities
- Added `AIProvider` / `OllamaAIProvider` (`ai/provider.py`).
- Added `AITestCaseGenerator` (`ai/generation/test_generator.py`), `AppDiscovery` (`core/agent/discovery.py`), and `ExploratoryRunner` (`core/agent/exploratory.py`).
- Added `healing_policy` configuration in `ExecutionConfig`.

## Milestone 7 — Additional Testing Adapters
- Added `APITestAdapter` (`adapters/api_adapter.py`), `DBValidationAdapter` (`adapters/db_adapter.py`), `VisualRegressionAdapter` (`adapters/visual_adapter.py`), and `AccessibilityAdapter` / `PerformanceAdapter` (`adapters/a11y_perf_adapter.py`).
- Added configurable viewport dimensions and cross-browser selection (`chromium`, `firefox`, `webkit`).

## Milestone 8 — Operational Maturity
- Added Headless CLI (`cli.py`) with JUnit XML & exit codes.
- Added CI/CD templates (`ci/github-actions.yml`, `ci/Jenkinsfile`, `ci/gitlab-ci.yml`, `ci/azure-pipelines.yml`).
- Added `ScheduleService` (`services/scheduler/service.py`), `BackupService` (`services/backup/service.py`), and optional `GitHubIssuesAdapter` / `JiraAdapter` (`integrations/trackers.py`).
