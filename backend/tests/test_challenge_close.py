from datetime import UTC, datetime, timedelta
from uuid import uuid4

from test_challenge_approval import decide, run

INTERPRET = {"language": "en", "missing": []}


def headers(key=None):
    return {"Idempotency-Key": key or str(uuid4()), "X-Dealroom-Actor": "brand"}


def snapshot(client, conversation):
    return client.get(f"/conversations/{conversation}").json()


def open_offer(client, worker, *, creator="lucia", budget=1200, extra="no exclusivity", source=None):
    day = (datetime.now(UTC).date() + timedelta(days=60)).isoformat()
    message = source or (
        f"We are a fitness apparel brand. One Instagram Reel in Spanish on {day}, "
        f"organic only, {extra}, net 30. Our budget is USD {budget}."
    )
    response = client.post(
        "/conversations",
        json={"creator_id": creator, "brand_name": "Close example", "message": message},
        headers=headers(),
    )
    assert response.status_code == 202
    run(worker, INTERPRET)
    return response.json()["conversation_id"]


def confirm(client, conversation, offer_id=None, key=None):
    if offer_id is None:
        offer_id = snapshot(client, conversation)["deal"]["offer_id"]
    return client.post(
        f"/conversations/{conversation}/confirm",
        json={"offer_id": offer_id},
        headers=headers(key),
    )


def test_brand_confirmation_records_exact_terms_and_replays_once(approval_chat):
    client, _, worker, _ = approval_chat
    chat = open_offer(client, worker)
    offer = snapshot(client, chat)["deal"]
    assert offer["quote"]["total"] == "1200.00"
    key = str(uuid4())
    accepted = confirm(client, chat, key=key)
    assert accepted.status_code == 202
    assert confirm(client, chat, offer["offer_id"], key).json() == accepted.json()
    state = snapshot(client, chat)
    agreement = state["agreement"]
    assert agreement["amount"] == "1200.00"
    assert agreement["terms"] == offer["quote"]["offer_terms"]
    assert [message["kind"] for message in state["messages"]] == [
        "message",
        "message",
        "activity",
        "activity",
    ]
    assert confirm(client, chat, offer["offer_id"]).status_code == 409


def test_acknowledgment_preserves_current_offer_without_running_inference(approval_chat):
    client, _, worker, _ = approval_chat
    chat = open_offer(client, worker)
    original = snapshot(client, chat)["deal"]
    key = str(uuid4())
    body = {"message": "Thanks, I'll check with my team."}
    url = f"/conversations/{chat}/messages"
    accepted = client.post(url, json=body, headers=headers(key))
    assert accepted.status_code == 202
    assert client.post(url, json=body, headers=headers(key)).json() == accepted.json()
    current = snapshot(client, chat)
    assert current["pending_action_id"] is None
    assert current["deal"] == original
    assert current["confirmable"]
    assert [row["text"] for row in current["messages"]].count(body["message"]) == 1
    assert confirm(client, chat, original["offer_id"]).status_code == 202
    assert snapshot(client, chat)["agreement"]["amount"] == "1200.00"


def test_firm_brand_offer_closes_and_an_unconfirmed_conditional_counter_does_not(approval_chat):
    client, _, worker, _ = approval_chat
    chat = open_offer(client, worker, budget=1800)
    offer = snapshot(client, chat)["deal"]
    assert snapshot(client, chat)["agreement"] is None
    signed = client.post(
        f"/conversations/{chat}/firm-offer",
        json={"revision_id": offer["revision_id"]},
        headers=headers(),
    )
    assert signed.status_code == 202
    assert snapshot(client, chat)["agreement"]["amount"] == "1800.00"

    other = open_offer(client, worker)
    stale_offer = snapshot(client, other)["deal"]["offer_id"]
    response = client.post(
        f"/conversations/{other}/messages",
        json={"message": "If we can get 31 days of worldwide paid usage, we might agree."},
        headers=headers(),
    )
    assert response.status_code == 202
    assert confirm(client, other, stale_offer).status_code == 409
    run(worker, INTERPRET)
    assert confirm(client, other, stale_offer).status_code == 409
    assert snapshot(client, other)["agreement"] is None


def test_approved_offer_requires_a_distinct_close_approval(approval_chat):
    client, source, worker, _ = approval_chat
    chat = open_offer(client, worker, creator="tomas", source=source)
    get = lambda: client.get("/creators/tomas/approvals", headers={"X-Dealroom-Actor": "tomas"}).json()
    (offer_permission,) = get()
    assert offer_permission["action"] == "offer"
    assert decide(client, offer_permission).status_code == 202
    run(worker)
    assert confirm(client, chat).status_code == 202
    assert snapshot(client, chat)["agreement"] is None
    run(worker)
    (close_permission,) = get()
    assert close_permission["action"] == "close"
    assert close_permission["id"] != offer_permission["id"]
    assert [row["text"] for row in snapshot(client, chat)["messages"] if row["kind"] == "holding"] == [
        "I’ll check with the creator and let you know what’s possible.",
        "I’ll ask the creator to approve these terms before we finalize the deal.",
    ]
    assert decide(client, close_permission).status_code == 202
    run(worker)
    run(worker)
    assert snapshot(client, chat)["agreement"]["amount"] == "9000.00"


def test_linked_amendment_preserves_original_and_moves_current_agreement(approval_chat):
    client, _, worker, _ = approval_chat
    chat = open_offer(client, worker)
    assert confirm(client, chat).status_code == 202
    original = snapshot(client, chat)["agreement"]
    update = client.post(
        f"/conversations/{chat}/messages",
        json={"message": "Add 31 days of worldwide paid usage."},
        headers=headers(),
    )
    assert update.status_code == 202
    child = update.json()["conversation_id"]
    assert child != chat
    run(worker, INTERPRET)
    revision = snapshot(client, child)
    assert revision["parent_agreement"]["id"] == original["id"]
    assert revision["deal"]["quote"]["total"] == "1920.00"
    assert snapshot(client, chat)["agreement"] == original
    assert confirm(client, child).status_code == 202
    replacement = snapshot(client, child)["agreement"]
    assert replacement["parent_agreement_id"] == original["id"]
    assert replacement["amount"] == "1920.00"
    assert snapshot(client, chat)["agreement"] == original
    assert snapshot(client, chat)["current_agreement_id"] == replacement["id"]


def test_firm_offer_can_request_only_close_approval_for_an_exception(approval_chat):
    client, source, worker, _ = approval_chat
    chat = open_offer(client, worker, creator="tomas", source=source.replace("USD 8000", "USD 9000"))
    state = snapshot(client, chat)
    assert state["firm_offer_available"] is True
    (prior,) = client.get("/creators/tomas/approvals", headers={"X-Dealroom-Actor": "tomas"}).json()
    signed = client.post(
        f"/conversations/{chat}/firm-offer",
        json={"revision_id": state["deal"]["revision_id"]},
        headers=headers(),
    )
    assert signed.status_code == 202
    assert decide(client, prior).status_code == 409
    run(worker)
    (closing,) = client.get("/creators/tomas/approvals", headers={"X-Dealroom-Actor": "tomas"}).json()
    assert closing["action"] == "close"
    assert decide(client, closing).status_code == 202
    run(worker)
    assert snapshot(client, chat)["agreement"]["amount"] == "9000.00"


def test_overlapping_exclusivity_is_serialized_between_distinct_conversations(approval_chat):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    client, _, worker, _ = approval_chat
    first = open_offer(client, worker, extra="30 days exclusivity")
    second = open_offer(client, worker, extra="30 days exclusivity")
    ids = {chat: snapshot(client, chat)["deal"]["offer_id"] for chat in (first, second)}
    barrier = Barrier(2)

    def close(chat):
        barrier.wait(timeout=5)
        return confirm(client, chat, ids[chat]).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(close, (first, second)))
    assert sorted(results) == [202, 409]
    assert sum(bool(snapshot(client, chat)["agreement"]) for chat in (first, second)) == 1


def test_changed_policy_and_lost_response_preserve_close_authority(approval_chat, monkeypatch):
    from psycopg import connect

    from app.challenge.agreements import Agreements

    client, _, worker, url = approval_chat
    stale = open_offer(client, worker)
    with connect(url) as conn:
        conn.execute("UPDATE challenge_creator SET voice='Changed' WHERE id='lucia'")
    assert confirm(client, stale).status_code == 409
    assert snapshot(client, stale)["agreement"] is None

    chat = open_offer(client, worker)
    key = str(uuid4())
    offer = snapshot(client, chat)["deal"]["offer_id"]
    submit = Agreements.submit

    async def disconnect(*args, **kwargs):
        await submit(*args, **kwargs)
        raise RuntimeError("Simulated connection loss after transaction committed")

    with monkeypatch.context() as patch:
        patch.setattr(Agreements, "submit", disconnect)
        try:
            confirm(client, chat, offer, key)
        except RuntimeError as error:
            assert "connection loss" in str(error)
        else:
            raise AssertionError("The simulated lost response did not occur")
    original = snapshot(client, chat)["agreement"]
    assert confirm(client, chat, offer, key).status_code == 202
    assert snapshot(client, chat)["agreement"] == original
    assert sum("Agreement recorded" in row["text"] for row in snapshot(client, chat)["messages"]) == 1


def test_withdrawn_amendment_keeps_existing_reservation(approval_chat):
    client, _, worker, _ = approval_chat
    chat = open_offer(client, worker, extra="30 days exclusivity")
    assert confirm(client, chat).status_code == 202
    original = snapshot(client, chat)["agreement"]
    update = client.post(
        f"/conversations/{chat}/messages",
        json={"message": "Add 31 days of worldwide paid usage."},
        headers=headers(),
    )
    child = update.json()["conversation_id"]
    run(worker, INTERPRET)
    assert snapshot(client, child)["deal"]["status"] == "quoted"
    withdrawn = client.post(
        f"/conversations/{child}/messages",
        json={"message": "We are withdrawing our offer."},
        headers=headers(),
    )
    assert withdrawn.status_code == 202
    run(worker, INTERPRET)
    assert snapshot(client, child)["deal"]["status"] == "withdrawn"
    assert snapshot(client, chat)["agreement"] == original
    assert snapshot(client, chat)["current_agreement_id"] == original["id"]
    competing = open_offer(client, worker, extra="30 days exclusivity")
    assert snapshot(client, competing)["deal"]["status"] == "declined"


def test_closing_an_amendment_releases_the_replaced_lineage_reservation(approval_chat):
    client, _, worker, _ = approval_chat
    chat = open_offer(client, worker, extra="30 days exclusivity")
    assert confirm(client, chat).status_code == 202
    old = snapshot(client, chat)["agreement"]
    amended = client.post(
        f"/conversations/{chat}/messages",
        json={"message": "No exclusivity."},
        headers=headers(),
    )
    assert amended.status_code == 202
    child = amended.json()["conversation_id"]
    assert snapshot(client, chat)["active_amendment_conversation_id"] == child
    run(worker, INTERPRET)
    assert snapshot(client, child)["deal"]["status"] == "quoted"
    assert confirm(client, child).status_code == 202
    assert snapshot(client, chat)["agreement"] == old
    assert snapshot(client, chat)["active_amendment_conversation_id"] is None
    assert snapshot(client, child)["agreement"]["terms"]["exclusivity_days"] == 0
    competing = open_offer(client, worker, extra="30 days exclusivity")
    assert confirm(client, competing).status_code == 202


def test_below_target_firm_offer_returns_a_current_counter_without_closing(approval_chat):
    client, _, worker, _ = approval_chat
    chat = open_offer(client, worker, budget=1050)
    before = snapshot(client, chat)["deal"]
    sent = client.post(
        f"/conversations/{chat}/firm-offer",
        json={"revision_id": before["revision_id"]},
        headers=headers(),
    )
    assert sent.status_code == 202
    state = snapshot(client, chat)
    assert state["agreement"] is None
    assert state["deal"]["offer_id"] == sent.json()["action_id"]
    assert state["deal"]["quote"]["total"] == "1200.00"


def test_request_published_scope_alternative_requotes_and_can_be_replayed(approval_chat):
    import asyncio

    from psycopg import connect

    from app.challenge.store import ChatStore

    client, _, worker, url = approval_chat
    day = (datetime.now(UTC).date() + timedelta(days=60)).isoformat()
    chat = open_offer(
        client,
        worker,
        source=f"Running apparel brand. One Instagram Reel in Spanish on {day}, "
        "61 days of worldwide paid usage, no exclusivity, net 30. USD 2000.",
    )
    original = snapshot(client, chat)["deal"]
    assert original["quote"]["total"] == "2280.00"
    assert original["scope_alternative"]["total"] == "2000.00"
    path = f"/conversations/{chat}/scope-alternative"
    body = {"offer_id": original["offer_id"]}
    key = str(uuid4())
    first = client.post(path, json=body, headers=headers(key))
    assert first.status_code == 202
    assert client.post(path, json=body, headers=headers(key)).json() == first.json()
    assert client.post(path, json=body, headers=headers()).status_code == 409
    claimed = asyncio.run(ChatStore(url).claim())
    assert str(claimed["id"]) == first.json()["action_id"]
    assert claimed["scope_request"]["terms"]["paid_usage_days"] == 60
    with connect(url) as connection:
        connection.execute(
            "UPDATE challenge_job SET lease_until=now() - interval '1 second' WHERE id=%s",
            (claimed["id"],),
        )
    run(worker)
    revised = snapshot(client, chat)
    assert revised["agreement"] is None
    assert revised["deal"]["offer_id"] != original["offer_id"]
    assert revised["deal"]["quote"]["total"] == "2000.00"
    assert revised["deal"]["quote"]["offer_terms"]["paid_usage_days"] == 60
    assert confirm(client, chat, original["offer_id"]).status_code == 409
    assert confirm(client, chat).status_code == 202
    assert snapshot(client, chat)["agreement"]["terms"]["paid_usage_days"] == 60


def test_scope_request_revalidates_current_policy_and_rejects_expired_offers(approval_chat):
    from psycopg import connect

    client, _, worker, url = approval_chat
    day = (datetime.now(UTC).date() + timedelta(days=60)).isoformat()
    brief = (
        f"Running apparel brand. One Instagram Reel in Spanish on {day}, "
        "61 days of worldwide paid usage, no exclusivity, net 30. USD 2000."
    )
    expired = open_offer(client, worker, source=brief)
    stale = snapshot(client, expired)["deal"]["offer_id"]
    with connect(url) as connection:
        connection.execute(
            """UPDATE challenge_deal_sheet
               SET payload=jsonb_set(payload,'{valid_until}', to_jsonb('2026-01-01T00:00:00+00:00'::text))
               WHERE job_id=%s""",
            (stale,),
        )
    assert (
        client.post(
            f"/conversations/{expired}/scope-alternative", json={"offer_id": stale}, headers=headers()
        ).status_code
        == 409
    )

    chat = open_offer(client, worker, source=brief)
    offer = snapshot(client, chat)["deal"]["offer_id"]
    assert (
        client.post(
            f"/conversations/{chat}/scope-alternative", json={"offer_id": offer}, headers=headers()
        ).status_code
        == 202
    )
    with connect(url) as connection:
        connection.execute(
            """UPDATE challenge_creator SET profile=jsonb_set(profile, '{paid_usage,maximum_days}', '30')
               WHERE id='lucia'"""
        )
    run(worker)
    [pending] = client.get("/creators/lucia/approvals", headers={"X-Dealroom-Actor": "lucia"}).json()
    assert pending["candidate"]["terms"]["paid_usage_days"] == 60
    assert "paid_usage_limit" in pending["reasons"]
    assert snapshot(client, chat)["agreement"] is None


def test_additive_amendment_retains_the_parent_scope_and_agreement(approval_chat):
    client, _, worker, _ = approval_chat
    chat = open_offer(client, worker)
    assert confirm(client, chat).status_code == 202
    original = snapshot(client, chat)["agreement"]
    response = client.post(
        f"/conversations/{chat}/messages",
        json={"message": "Add one set of three Stories."},
        headers=headers(),
    )
    assert response.status_code == 202
    run(worker, INTERPRET)
    child = snapshot(client, response.json()["conversation_id"])
    assert [line["code"] for line in child["deal"]["quote"]["offer_terms"]["deliverables"]] == [
        "instagram_reel",
        "stories_set_of_three",
    ]
    assert snapshot(client, chat)["agreement"] == original
