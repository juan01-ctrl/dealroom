CREATE TABLE IF NOT EXISTS challenge_creator (
    id text PRIMARY KEY,
    name text NOT NULL,
    voice text NOT NULL,
    profile jsonb NOT NULL
);

CREATE TABLE IF NOT EXISTS challenge_conversation (
    id uuid PRIMARY KEY,
    creator_id text NOT NULL REFERENCES challenge_creator(id),
    brand_name text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS challenge_job (
    id uuid PRIMARY KEY,
    sequence bigint GENERATED ALWAYS AS IDENTITY UNIQUE,
    conversation_id uuid NOT NULL REFERENCES challenge_conversation(id),
    state text NOT NULL DEFAULT 'queued' CHECK (state IN ('queued', 'running', 'done', 'failed')),
    attempts integer NOT NULL DEFAULT 0,
    available_at timestamptz NOT NULL DEFAULT now(),
    lease_token uuid,
    lease_until timestamptz
);

CREATE TABLE IF NOT EXISTS challenge_message (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    conversation_id uuid NOT NULL REFERENCES challenge_conversation(id),
    job_id uuid NOT NULL REFERENCES challenge_job(id),
    role text NOT NULL CHECK (role IN ('brand', 'agent')),
    text text NOT NULL,
    UNIQUE (job_id, role)
);

CREATE INDEX IF NOT EXISTS challenge_message_history
ON challenge_message (conversation_id, id);

CREATE INDEX IF NOT EXISTS challenge_job_by_chat
ON challenge_job (conversation_id, state, available_at);

CREATE TABLE IF NOT EXISTS challenge_event (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    conversation_id uuid NOT NULL REFERENCES challenge_conversation(id),
    action_id uuid NOT NULL REFERENCES challenge_job(id),
    type text NOT NULL,
    data jsonb NOT NULL
);

CREATE INDEX IF NOT EXISTS challenge_event_cursor
ON challenge_event (conversation_id, id);

CREATE TABLE IF NOT EXISTS challenge_idempotency (
    scope text NOT NULL,
    key text NOT NULL,
    payload jsonb NOT NULL,
    action_id uuid NOT NULL REFERENCES challenge_job(id),
    PRIMARY KEY (scope, key)
);
