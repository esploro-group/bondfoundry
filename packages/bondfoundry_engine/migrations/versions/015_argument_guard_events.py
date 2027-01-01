"""Add the argument-guard audit event types to auditeventtype.

Revision ID: 015_argument_guard_events
Revises: 014_audit_policy_sha256
Create Date: 2027-01-01

Governed MCP tool calls are checked against the tool's input schema and the
prompt firewall before the tool runs (AIR-PREV-19, #2). A refusal writes a
``SCHEMA_VIOLATION`` or ``PROMPT_INJECTION_BLOCKED`` row; a firewall match in
``detect`` mode writes ``PROMPT_INJECTION_SUSPECTED``.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "015_argument_guard_events"
down_revision: str | None = "014_audit_policy_sha256"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NEW_VALUES = ("SCHEMA_VIOLATION", "PROMPT_INJECTION_BLOCKED", "PROMPT_INJECTION_SUSPECTED")


def upgrade() -> None:
    for value in _NEW_VALUES:
        op.execute(f"ALTER TYPE auditeventtype ADD VALUE IF NOT EXISTS '{value}';")


def downgrade() -> None:
    # Postgres has no DROP VALUE for enums; rebuild + cast. This fails if the
    # append-only audit log already holds rows with the new values, which is
    # intended: those rows cannot be removed.
    op.execute(
        """
        ALTER TYPE auditeventtype RENAME TO auditeventtype_old;
        CREATE TYPE auditeventtype AS ENUM (
            'TOOL_INVOKE',
            'TOOL_ALLOW',
            'TOOL_FAIL',
            'POLICY_VIOLATION',
            'APPROVAL_REQUESTED',
            'APPROVAL_RESOLVED',
            'T3_SECOND_APPROVAL'
        );
        ALTER TABLE audit_events
            ALTER COLUMN event_type
            TYPE auditeventtype
            USING event_type::text::auditeventtype;
        DROP TYPE auditeventtype_old;
        """
    )
