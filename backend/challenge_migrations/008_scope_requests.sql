CREATE TABLE challenge_scope_request (
    job_id uuid PRIMARY KEY REFERENCES challenge_job(id),
    source_offer_id uuid NOT NULL REFERENCES challenge_job(id),
    terms jsonb NOT NULL,
    displayed_total numeric(12, 2) NOT NULL
);
