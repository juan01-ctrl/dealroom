ALTER TABLE challenge_job DROP CONSTRAINT IF EXISTS challenge_job_state_check;
ALTER TABLE challenge_job ADD CONSTRAINT challenge_job_state_check
CHECK (state IN ('queued', 'running', 'waiting', 'done', 'failed', 'superseded'));

ALTER TABLE challenge_message DROP CONSTRAINT IF EXISTS challenge_message_job_id_role_key;
ALTER TABLE challenge_message ADD COLUMN IF NOT EXISTS kind text NOT NULL DEFAULT 'message';
CREATE UNIQUE INDEX IF NOT EXISTS challenge_message_job_role_kind
ON challenge_message (job_id, role, kind);

CREATE TABLE IF NOT EXISTS challenge_deal_revision (
    id uuid PRIMARY KEY,
    job_id uuid NOT NULL REFERENCES challenge_job(id),
    terms jsonb NOT NULL,
    fingerprint text NOT NULL,
    original_message_id bigint NOT NULL REFERENCES challenge_message(id)
);

CREATE TABLE IF NOT EXISTS challenge_approval (
    id uuid PRIMARY KEY REFERENCES challenge_deal_revision(id),
    state text NOT NULL CHECK (state IN ('pending', 'decided', 'superseded', 'resolved')),
    reason_codes text[] NOT NULL,
    policy_fingerprint text NOT NULL,
    action text NOT NULL CHECK (action = 'offer'),
    expires_at timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    guidance_prompt text
);

CREATE TABLE IF NOT EXISTS challenge_creator_decision (
    id uuid PRIMARY KEY,
    approval_id uuid NOT NULL UNIQUE REFERENCES challenge_approval(id),
    actor text NOT NULL REFERENCES challenge_creator(id),
    action text NOT NULL CHECK (action IN ('approve', 'reject', 'instruct')),
    instruction text,
    decided_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS challenge_approval_current ON challenge_approval (state, expires_at);
