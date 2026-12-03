ALTER TABLE challenge_creator ADD COLUMN policy_version integer NOT NULL DEFAULT 1;

CREATE TABLE challenge_creator_policy_version (
    creator_id text NOT NULL REFERENCES challenge_creator(id),
    version integer NOT NULL CHECK (version >= 1),
    settings jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (creator_id, version)
);

ALTER TABLE challenge_agreement ADD COLUMN first_offer jsonb;
ALTER TABLE challenge_event ADD COLUMN created_at timestamptz;
ALTER TABLE challenge_event ALTER COLUMN created_at SET DEFAULT now();

-- Use the sheet from the actual opening-cash message. A later sheet may carry the same
-- amount and additional scope that the brand did not include in the opening offer.
WITH first_evidence AS (
    SELECT DISTINCT ON (d.conversation_id) d.conversation_id,
        jsonb_build_object(
            'amount', payload->'brand'->>'first_amount',
            'terms', (payload->'terms') - ARRAY(
                SELECT jsonb_array_elements_text(coalesce(payload->'unresolved', '[]'::jsonb))
            )
        ) AS baseline
    FROM challenge_deal_sheet d
    JOIN challenge_message m ON m.job_id=d.job_id AND m.role='brand'
    WHERE payload->'brand'->>'first_amount' IS NOT NULL
      AND payload->'brand'->>'first_amount' = payload->'brand'->>'latest_amount'
      AND payload->'evidence'->'brand_amount'->>'message_id' = m.id::text
    ORDER BY d.conversation_id, d.id
), updated_agreements AS (
    UPDATE challenge_agreement a SET first_offer=f.baseline
    FROM first_evidence f WHERE a.lineage_id=f.conversation_id
)
UPDATE challenge_deal_sheet d
SET payload=payload || jsonb_build_object('first_offer', f.baseline, 'baseline_frozen', c.parent_agreement_id IS NOT NULL)
FROM challenge_conversation c
LEFT JOIN challenge_agreement parent ON parent.id=c.parent_agreement_id
LEFT JOIN first_evidence f ON f.conversation_id=coalesce(parent.lineage_id, c.id)
WHERE d.conversation_id=c.id AND (
    c.parent_agreement_id IS NOT NULL OR d.payload->'brand'->>'first_amount'=f.baseline->>'amount'
);
