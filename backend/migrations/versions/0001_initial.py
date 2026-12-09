"""Initial schema: cases, files, profiles, mappings, staged rows, reviews, audit, outbox, jobs.

Revision ID: 0001
"""

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE onboarding_case (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            client_ref text NOT NULL,
            prior_custodian text NOT NULL,
            status text NOT NULL DEFAULT 'OPEN',
            created_by text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now()
        );

        CREATE TABLE mapping (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            custodian text NOT NULL,
            header_fingerprint text NOT NULL,
            version int NOT NULL,
            status text NOT NULL CHECK (status IN ('PROPOSED','APPROVED','RETIRED','REJECTED')),
            body jsonb NOT NULL,
            preview jsonb,
            model text,
            prompt_version text,
            proposed_by text NOT NULL,
            approved_by text,
            created_at timestamptz NOT NULL DEFAULT now(),
            approved_at timestamptz,
            UNIQUE (custodian, header_fingerprint, version)
        );

        CREATE TABLE source_file (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            case_id uuid NOT NULL REFERENCES onboarding_case(id),
            filename text NOT NULL,
            kind text NOT NULL CHECK (kind IN ('csv','xlsx')),
            blob_name text NOT NULL,
            sha256 char(64) NOT NULL,
            size_bytes bigint NOT NULL,
            header_fingerprint text,
            row_count int,
            mapping_id uuid REFERENCES mapping(id),
            status text NOT NULL DEFAULT 'RECEIVED',
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (case_id, sha256)
        );

        CREATE TABLE profile (
            file_id uuid PRIMARY KEY REFERENCES source_file(id),
            body jsonb NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now()
        );

        CREATE TABLE staged_row (
            id bigserial PRIMARY KEY,
            file_id uuid NOT NULL REFERENCES source_file(id),
            row_no int NOT NULL,
            data jsonb NOT NULL,
            flag text NOT NULL CHECK (flag IN ('OK','WARN','ERROR')),
            reasons text[] NOT NULL DEFAULT '{}',
            decision text CHECK (decision IN ('ACCEPTED','CORRECTED')),
            UNIQUE (file_id, row_no)
        );
        CREATE INDEX staged_row_file_flag ON staged_row (file_id, flag);

        CREATE TABLE row_decision (
            id bigserial PRIMARY KEY,
            row_id bigint NOT NULL REFERENCES staged_row(id),
            actor text NOT NULL,
            action text NOT NULL,
            before jsonb,
            after jsonb,
            at timestamptz NOT NULL DEFAULT now()
        );

        CREATE TABLE approval (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            case_id uuid NOT NULL REFERENCES onboarding_case(id),
            approver text NOT NULL,
            decision text NOT NULL CHECK (decision IN ('APPROVED','REJECTED')),
            at timestamptz NOT NULL DEFAULT now()
        );

        CREATE TABLE audit_event (
            id bigserial PRIMARY KEY,
            actor text NOT NULL,
            action text NOT NULL,
            entity text NOT NULL,
            entity_id text NOT NULL,
            payload jsonb NOT NULL DEFAULT '{}',
            at timestamptz NOT NULL DEFAULT now(),
            prev_hash char(64) NOT NULL,
            hash char(64) NOT NULL
        );
        CREATE INDEX audit_event_entity ON audit_event (entity, entity_id);

        CREATE TABLE outbox (
            id bigserial PRIMARY KEY,
            topic text NOT NULL,
            payload jsonb NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            published_at timestamptz
        );
        CREATE INDEX outbox_unpublished ON outbox (id) WHERE published_at IS NULL;

        CREATE TABLE job (
            id bigserial PRIMARY KEY,
            file_id uuid NOT NULL REFERENCES source_file(id),
            step text NOT NULL,
            status text NOT NULL DEFAULT 'QUEUED'
                CHECK (status IN ('QUEUED','RUNNING','DONE','DEAD')),
            attempts int NOT NULL DEFAULT 0,
            max_attempts int NOT NULL DEFAULT 5,
            run_after timestamptz NOT NULL DEFAULT now(),
            lease_until timestamptz,
            last_error text,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (file_id, step)
        );
        CREATE INDEX job_ready ON job (run_after) WHERE status IN ('QUEUED','RUNNING');
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE job, outbox, audit_event, approval, row_decision, staged_row, profile,
                   source_file, mapping, onboarding_case;
        """
    )
