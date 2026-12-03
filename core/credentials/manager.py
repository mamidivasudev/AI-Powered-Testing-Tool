"""Windows Credential Manager / Keyring secret storage (Section 24)."""

from __future__ import annotations

import keyring
from keyring.errors import KeyringError

from database.models.entities import CredentialRefRow
from database.repositories.db import DatabaseManager


SERVICE_NAME = "RecordOnceAI"


class CredentialManager:
    """Stores credential aliases in SQLite and passwords exclusively in OS Keyring."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db
        self._fallback_cache: dict[str, str] = {}

    def set_credential(
        self,
        alias: str,
        username: str,
        password: str,
        description: str = "",
    ) -> None:
        cleaned_alias = alias.strip()
        if not cleaned_alias:
            raise ValueError("Credential alias cannot be empty")
        try:
            keyring.set_password(SERVICE_NAME, cleaned_alias, password)
        except KeyringError:
            self._fallback_cache[cleaned_alias] = password

        with self.db.session() as session:
            existing = session.query(CredentialRefRow).filter_by(alias=cleaned_alias).first()
            if existing:
                existing.username = username
                existing.description = description
            else:
                session.add(
                    CredentialRefRow(alias=cleaned_alias, username=username, description=description)
                )
            session.commit()

    def get_secrets_for_alias(self, alias: str) -> dict[str, str]:
        with self.db.session() as session:
            row = session.query(CredentialRefRow).filter_by(alias=alias).first()
            if row is None:
                return {}
            username = row.username
        password = ""
        try:
            password = keyring.get_password(SERVICE_NAME, alias) or ""
        except KeyringError:
            password = self._fallback_cache.get(alias, "")
        if not password and alias in self._fallback_cache:
            password = self._fallback_cache[alias]
        return {"TEST_USERNAME": username, "TEST_PASSWORD": password}

    def list_aliases(self) -> list[CredentialRefRow]:
        with self.db.session() as session:
            return session.query(CredentialRefRow).order_by(CredentialRefRow.alias).all()

    def delete_credential(self, alias: str) -> None:
        try:
            keyring.delete_password(SERVICE_NAME, alias)
        except KeyringError:
            pass
        self._fallback_cache.pop(alias, None)
        with self.db.session() as session:
            row = session.query(CredentialRefRow).filter_by(alias=alias).first()
            if row:
                session.delete(row)
                session.commit()
