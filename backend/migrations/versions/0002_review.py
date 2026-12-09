"""Review workflow: case submission and approval comments.

Revision ID: 0002
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE onboarding_case
            ADD COLUMN submitted_by text,
            ADD COLUMN submitted_at timestamptz,
            ADD CONSTRAINT onboarding_case_status_check
                CHECK (status IN ('OPEN','READY_FOR_APPROVAL','APPROVED'));
        ALTER TABLE approval ADD COLUMN comment text NOT NULL DEFAULT '';
        ALTER TABLE row_decision ADD COLUMN note text NOT NULL DEFAULT '';
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE row_decision DROP COLUMN note;
        ALTER TABLE approval DROP COLUMN comment;
        ALTER TABLE onboarding_case DROP CONSTRAINT onboarding_case_status_check,
            DROP COLUMN submitted_at, DROP COLUMN submitted_by;
        """
    )
