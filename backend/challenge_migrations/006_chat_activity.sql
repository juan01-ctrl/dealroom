UPDATE challenge_message AS message
SET kind = 'activity'
FROM challenge_idempotency AS request
WHERE message.job_id = request.action_id
  AND request.scope = 'close:' || message.conversation_id::text
  AND message.role = 'brand'
  AND message.kind = 'message';

UPDATE challenge_message AS message
SET kind = 'activity'
FROM challenge_agreement AS agreement
WHERE message.job_id = agreement.proof_id
  AND message.role = 'agent'
  AND message.kind = 'message';

UPDATE challenge_event AS event
SET data = event.data || '{"kind":"activity"}'::jsonb
FROM challenge_message AS message
WHERE event.action_id = message.job_id
  AND event.type = 'reply.delta'
  AND event.data ->> 'message_id' = message.id::text
  AND message.kind = 'activity';
