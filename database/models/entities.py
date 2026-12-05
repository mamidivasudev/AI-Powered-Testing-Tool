"""SQLAlchemy ORM entities for RecordOnce AI (Section 36)."""

from __future__ import annotations

from datetime import datetime, timezone
from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    """Naive UTC timestamp (datetime.utcnow() is deprecated since Python 3.12)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class ProjectRow(Base):
    __tablename__ = "projects"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    app_name: Mapped[str] = mapped_column(String(160), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    owner: Mapped[str] = mapped_column(String(120), default="QA Team")
    default_model: Mapped[str] = mapped_column(String(100), default="qwen2.5:7b")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class EnvironmentRow(Base):
    __tablename__ = "environments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(60))
    base_url: Mapped[str] = mapped_column(String(500), default="")
    allowed_hosts_json: Mapped[str] = mapped_column(Text, default='["localhost","127.0.0.1"]')
    allowed_asset_hosts_json: Mapped[str] = mapped_column(Text, default="[]")
    read_only: Mapped[bool] = mapped_column(Boolean, default=False)
    allow_destructive: Mapped[bool] = mapped_column(Boolean, default=False)
    require_approval: Mapped[bool] = mapped_column(Boolean, default=False)


class CredentialRefRow(Base):
    __tablename__ = "credential_references"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    alias: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    username: Mapped[str] = mapped_column(String(200), default="")
    description: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class TestCaseRow(Base):
    __tablename__ = "test_cases"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_name: Mapped[str] = mapped_column(String(120), index=True, default="Hospital Management")
    name: Mapped[str] = mapped_column(String(200), index=True)
    module: Mapped[str] = mapped_column(String(100), default="General")
    submodule: Mapped[str] = mapped_column(String(100), default="")
    test_scenario: Mapped[str] = mapped_column(String(200), default="")
    test_objective: Mapped[str] = mapped_column(Text, default="")
    test_type: Mapped[str] = mapped_column(String(40), default="Functional")
    description: Mapped[str] = mapped_column(Text, default="")
    preconditions: Mapped[str] = mapped_column(Text, default="")
    postconditions: Mapped[str] = mapped_column(Text, default="")
    url: Mapped[str] = mapped_column(String(500), default="")
    instruction: Mapped[str] = mapped_column(Text)
    expected_results: Mapped[str] = mapped_column(Text)
    priority: Mapped[str] = mapped_column(String(30), default="Medium")
    execution_mode: Mapped[str] = mapped_column(String(20), default="auto")
    lifecycle_status: Mapped[str] = mapped_column(String(30), default="Draft")
    automation_status: Mapped[str] = mapped_column(String(30), default="Manual")
    created_by: Mapped[str] = mapped_column(String(80), default="QA Tester")
    assigned_tester: Mapped[str] = mapped_column(String(80), default="")
    reviewed_by: Mapped[str] = mapped_column(String(80), default="")
    tags: Mapped[str] = mapped_column(String(255), default="")
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class TestCaseVersionRow(Base):
    __tablename__ = "test_case_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    test_case_id: Mapped[int] = mapped_column(ForeignKey("test_cases.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    instruction: Mapped[str] = mapped_column(Text)
    expected_results: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class TestDatasetRow(Base):
    __tablename__ = "test_datasets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(150), unique=True, index=True)
    source_type: Mapped[str] = mapped_column(String(30), default="json")
    rows_json: Mapped[str] = mapped_column(Text, default="[]")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class TestSuiteRow(Base):
    __tablename__ = "test_suites"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(150), unique=True, index=True)
    description: Mapped[str] = mapped_column(Text, default="")
    suite_type: Mapped[str] = mapped_column(String(40), default="Regression")
    tags: Mapped[str] = mapped_column(String(255), default="")
    priority: Mapped[str] = mapped_column(String(30), default="Medium")
    stop_on_failure: Mapped[bool] = mapped_column(Boolean, default=False)
    parallel: Mapped[bool] = mapped_column(Boolean, default=False)
    archived: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ReusableComponentRow(Base):
    __tablename__ = "reusable_components"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(150), unique=True, index=True)
    description: Mapped[str] = mapped_column(Text, default="")
    version: Mapped[int] = mapped_column(Integer, default=1)
    parameters_json: Mapped[str] = mapped_column(Text, default="[]")
    steps_json: Mapped[str] = mapped_column(Text, default="[]")
    assertions_json: Mapped[str] = mapped_column(Text, default="[]")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class SuiteTestCaseRow(Base):
    __tablename__ = "suite_test_cases"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    suite_id: Mapped[int] = mapped_column(ForeignKey("test_suites.id", ondelete="CASCADE"), index=True)
    test_case_id: Mapped[int] = mapped_column(ForeignKey("test_cases.id", ondelete="CASCADE"), index=True)
    order_index: Mapped[int] = mapped_column(Integer, default=0)


class RecordingRow(Base):
    __tablename__ = "recordings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    test_case_id: Mapped[int] = mapped_column(ForeignKey("test_cases.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    source: Mapped[str] = mapped_column(String(20), default="ai")
    json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class ExecutionRunRow(Base):
    __tablename__ = "execution_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    project_name: Mapped[str] = mapped_column(String(120), default="Hospital Management")
    environment_name: Mapped[str] = mapped_column(String(60), default="Local")
    build_number: Mapped[str] = mapped_column(String(80), default="")
    test_case_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    suite_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    mode: Mapped[str] = mapped_column(String(20), default="ai")
    recording_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    healed_steps_json: Mapped[str] = mapped_column(Text, default="[]")
    replay_notes_json: Mapped[str] = mapped_column(Text, default="[]")
    objective: Mapped[str] = mapped_column(Text)
    url: Mapped[str] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(40), index=True)
    duration_seconds: Mapped[float] = mapped_column(Float, default=0.0)
    total_actions: Mapped[int] = mapped_column(Integer, default=0)
    ai_request_count: Mapped[int] = mapped_column(Integer, default=0)
    summary: Mapped[str] = mapped_column(Text, default="")
    report_json_path: Mapped[str] = mapped_column(String(500), default="")
    started_at: Mapped[str] = mapped_column(String(40), default="")
    ended_at: Mapped[str] = mapped_column(String(40), default="")


class ExecutionStepRow(Base):
    __tablename__ = "execution_steps"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(64), index=True)
    step_number: Mapped[int] = mapped_column(Integer)
    tool_name: Mapped[str] = mapped_column(String(60))
    status: Mapped[str] = mapped_column(String(30))
    result_summary: Mapped[str] = mapped_column(Text)


class AssertionResultRow(Base):
    __tablename__ = "assertion_results"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(64), index=True)
    assertion_id: Mapped[str] = mapped_column(String(64))
    passed: Mapped[bool] = mapped_column(Boolean)
    expected_value: Mapped[str] = mapped_column(Text)
    actual_value: Mapped[str] = mapped_column(Text)


class SafetyEventRow(Base):
    __tablename__ = "safety_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(64), index=True)
    message: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class BuildRow(Base):
    __tablename__ = "builds"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_name: Mapped[str] = mapped_column(String(120), index=True, default="Hospital Management")
    build_number: Mapped[str] = mapped_column(String(80), index=True)
    app_version: Mapped[str] = mapped_column(String(60), default="")
    release_name: Mapped[str] = mapped_column(String(120), default="")
    environment_name: Mapped[str] = mapped_column(String(60), default="Local")
    deployment_date: Mapped[str] = mapped_column(String(40), default="")
    release_notes: Mapped[str] = mapped_column(Text, default="")
    testing_status: Mapped[str] = mapped_column(String(40), default="Pending")
    previous_build_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class RequirementRow(Base):
    __tablename__ = "requirements"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    req_code: Mapped[str] = mapped_column(String(60), unique=True, index=True)
    project_name: Mapped[str] = mapped_column(String(120), index=True, default="Hospital Management")
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    acceptance_criteria: Mapped[str] = mapped_column(Text, default="")
    business_rules: Mapped[str] = mapped_column(Text, default="")
    module: Mapped[str] = mapped_column(String(100), default="General")
    priority: Mapped[str] = mapped_column(String(30), default="Medium")
    status: Mapped[str] = mapped_column(String(30), default="Draft")
    source_doc: Mapped[str] = mapped_column(String(255), default="")
    is_ai_draft: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class RequirementTestCaseRow(Base):
    __tablename__ = "requirement_test_cases"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    requirement_id: Mapped[int] = mapped_column(ForeignKey("requirements.id", ondelete="CASCADE"), index=True)
    test_case_id: Mapped[int] = mapped_column(ForeignKey("test_cases.id", ondelete="CASCADE"), index=True)


class DefectRow(Base):
    __tablename__ = "defects"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    defect_code: Mapped[str] = mapped_column(String(60), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    project_name: Mapped[str] = mapped_column(String(120), index=True, default="Hospital Management")
    module: Mapped[str] = mapped_column(String(100), default="General")
    build_number: Mapped[str] = mapped_column(String(80), default="")
    environment_name: Mapped[str] = mapped_column(String(60), default="Local")
    requirement_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    test_case_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    run_id: Mapped[str] = mapped_column(String(40), default="")
    steps_to_reproduce: Mapped[str] = mapped_column(Text, default="")
    expected_result: Mapped[str] = mapped_column(Text, default="")
    actual_result: Mapped[str] = mapped_column(Text, default="")
    severity: Mapped[str] = mapped_column(String(30), default="Major")
    priority: Mapped[str] = mapped_column(String(30), default="Medium")
    assigned_developer: Mapped[str] = mapped_column(String(100), default="")
    reported_by: Mapped[str] = mapped_column(String(100), default="QA Tester")
    status: Mapped[str] = mapped_column(String(40), default="New")
    resolution: Mapped[str] = mapped_column(Text, default="")
    screenshots_json: Mapped[str] = mapped_column(Text, default="[]")
    trace_path: Mapped[str] = mapped_column(String(500), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class DefectHistoryRow(Base):
    __tablename__ = "defect_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    defect_id: Mapped[int] = mapped_column(ForeignKey("defects.id", ondelete="CASCADE"), index=True)
    old_status: Mapped[str] = mapped_column(String(40), default="")
    new_status: Mapped[str] = mapped_column(String(40))
    changed_by: Mapped[str] = mapped_column(String(100), default="QA Tester")
    comment: Mapped[str] = mapped_column(Text, default="")
    changed_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ScheduleRow(Base):
    __tablename__ = "schedules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    suite_id: Mapped[int] = mapped_column(ForeignKey("test_suites.id", ondelete="CASCADE"), index=True)
    cadence: Mapped[str] = mapped_column(String(30), default="daily")  # once | daily | weekly | on_build
    environment_name: Mapped[str] = mapped_column(String(60), default="Local")
    headless: Mapped[bool] = mapped_column(Boolean, default=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    next_run_at: Mapped[str] = mapped_column(String(40), default="")
    last_run_at: Mapped[str] = mapped_column(String(40), default="")
    last_status: Mapped[str] = mapped_column(String(30), default="NOT RUN")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AuditLogRow(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    actor: Mapped[str] = mapped_column(String(80), default="system")
    action: Mapped[str] = mapped_column(String(120))
    details: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
