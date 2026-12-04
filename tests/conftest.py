"""Shared pytest setup: keep every test run away from the real ./storage folder."""

from __future__ import annotations

import os
import tempfile

# Must happen before `config.settings` is imported anywhere.
os.environ.setdefault("RECORDONCE_STORAGE_DIR", tempfile.mkdtemp(prefix="recordonce_test_storage_"))
os.environ.setdefault("RECORDONCE_HEADLESS", "true")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
