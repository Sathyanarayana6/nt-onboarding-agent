"""Exports: one standard-format CSV and manifest per approved file.

Revision ID: 0003
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE onboarding_case DROP CONSTRAINT onboarding_case_status_check,
            ADD CONSTRAINT onboarding_case_status_check
                CHECK (status IN ('OPEN','READY_FOR_APPROVAL','APPROVED','EXPORTED'));

        CREATE TABLE export (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            case_id uuid NOT NULL REFERENCES onboarding_case(id),
            file_id uuid NOT NULL UNIQUE REFERENCES source_file(id),
            blob_name text NOT NULL,
            manifest_blob text NOT NULL,
            sha256 char(64) NOT NULL,
            row_count int NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now()
        );
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE export;
        ALTER TABLE onboarding_case DROP CONSTRAINT onboarding_case_status_check,
            ADD CONSTRAINT onboarding_case_status_check
                CHECK (status IN ('OPEN','READY_FOR_APPROVAL','APPROVED'));
        """
    )
