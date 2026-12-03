ALTER TABLE challenge_deal_sheet ADD COLUMN policy_fingerprint text;

CREATE TABLE challenge_close_proof (
    id uuid PRIMARY KEY REFERENCES challenge_job(id),
    conversation_id uuid NOT NULL REFERENCES challenge_conversation(id),
    sheet_id bigint NOT NULL REFERENCES challenge_deal_sheet(id),
    kind text NOT NULL CHECK (kind IN ('confirm', 'firm_offer')),
    candidate jsonb NOT NULL,
    policy_fingerprint text NOT NULL,
    expires_at timestamptz NOT NULL,
    UNIQUE (conversation_id, sheet_id, kind)
);

CREATE TABLE challenge_agreement (
    id uuid PRIMARY KEY,
    conversation_id uuid NOT NULL UNIQUE REFERENCES challenge_conversation(id),
    lineage_id uuid NOT NULL REFERENCES challenge_conversation(id),
    parent_agreement_id uuid REFERENCES challenge_agreement(id),
    creator_id text NOT NULL REFERENCES challenge_creator(id),
    proof_id uuid NOT NULL UNIQUE REFERENCES challenge_close_proof(id),
    decision_id uuid UNIQUE REFERENCES challenge_creator_decision(id),
    terms jsonb NOT NULL,
    amount numeric(12,2) NOT NULL CHECK (amount >= 0),
    policy_fingerprint text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE challenge_agreement_head (
    lineage_id uuid PRIMARY KEY REFERENCES challenge_conversation(id),
    agreement_id uuid NOT NULL UNIQUE REFERENCES challenge_agreement(id)
);

CREATE TABLE challenge_agreement_reservation (
    lineage_id uuid PRIMARY KEY REFERENCES challenge_agreement_head(lineage_id),
    agreement_id uuid NOT NULL UNIQUE REFERENCES challenge_agreement(id),
    creator_id text NOT NULL REFERENCES challenge_creator(id),
    category text NOT NULL,
    start_date date NOT NULL,
    end_date date NOT NULL,
    CHECK (start_date <= end_date)
);

ALTER TABLE challenge_conversation ADD COLUMN parent_agreement_id uuid REFERENCES challenge_agreement(id);
CREATE INDEX challenge_conversation_parent ON challenge_conversation(parent_agreement_id);

ALTER TABLE challenge_approval DROP CONSTRAINT challenge_approval_action_check;
ALTER TABLE challenge_approval ADD CONSTRAINT challenge_approval_action_check CHECK (action IN ('offer', 'close'));
