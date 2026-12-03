CREATE TABLE IF NOT EXISTS challenge_category_reservation (
    creator_id text NOT NULL REFERENCES challenge_creator(id),
    category text NOT NULL,
    brand text NOT NULL,
    start_date date,
    end_date date NOT NULL,
    PRIMARY KEY (creator_id, category, brand),
    CHECK (start_date IS NULL OR start_date <= end_date)
);

CREATE TABLE IF NOT EXISTS challenge_deal_sheet (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    conversation_id uuid NOT NULL REFERENCES challenge_conversation(id),
    job_id uuid NOT NULL REFERENCES challenge_job(id),
    kind text NOT NULL CHECK (kind IN ('review', 'result')),
    payload jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (job_id, kind)
);

CREATE INDEX IF NOT EXISTS challenge_deal_sheet_latest
ON challenge_deal_sheet (conversation_id, id DESC);
