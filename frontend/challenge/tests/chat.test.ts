import assert from "node:assert/strict";
import test from "node:test";
import { applyFrame, type Snapshot } from "../src/chat-state.ts";

test("stream duplicates and reconnect never duplicate persisted text", () => {
  const start: Snapshot = {
    id: "conversation", brand_name: "Harbor", creator_id: "lucia",
    messages: [{ id: 10, role: "brand", text: "Hello" }],
    last_event_id: 1, pending_action_id: "job", failed_action_id: null,
  };
  const chunk = {
    id: 2, action_id: "job", type: "reply.delta" as const,
    data: { message_id: 11, offset: 0, text: "Thanks! " },
  };
  const partial = applyFrame(start, chunk);
  assert.equal(applyFrame(partial, chunk), partial);
  const final = applyFrame(
    applyFrame(partial, { ...chunk, id: 3, data: { message_id: 11, offset: 1, text: "Which dates?" } }),
    { id: 4, action_id: "job", type: "reply.done", data: { message_id: 11 } },
  );
  assert.deepEqual(final.messages.map(({ text }) => text), ["Hello", "Thanks! Which dates?"]);
  assert.equal(final.pending_action_id, null);
});

test("streamed agreement confirmation retains its activity kind", () => {
  const snapshot: Snapshot = {
    id: "conversation", creator_id: "lucia", brand_name: "Harbor", messages: [],
    last_event_id: 1, pending_action_id: "close", failed_action_id: null,
  };
  const updated = applyFrame(snapshot, {
    id: 2, action_id: "close", type: "reply.delta",
    data: { message_id: 3, offset: 0, text: "Agreement recorded.", kind: "activity" },
  });
  assert.equal(updated.messages[0].kind, "activity");
});
