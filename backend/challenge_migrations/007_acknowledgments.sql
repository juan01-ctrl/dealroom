ALTER TABLE challenge_job
ADD COLUMN acknowledgment boolean NOT NULL DEFAULT false,
ADD CONSTRAINT challenge_acknowledgment_is_done CHECK (NOT acknowledgment OR state = 'done');

CREATE VIEW challenge_negotiation_job AS
SELECT * FROM challenge_job WHERE NOT acknowledgment;
