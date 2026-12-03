from uuid import uuid4

import pytest


def create_case(client, source):
    response = client.post(
        "/conversations",
        json={"creator_id": "tomas", "brand_name": "Clear Audio", "message": source},
        headers={"Idempotency-Key": str(uuid4())},
    )
    assert response.status_code == 202
    return response.json()["conversation_id"]


def current_approval(client):
    response = client.get("/creators/tomas/approvals", headers={"X-Dealroom-Actor": "tomas"})
    assert response.status_code == 200
    items = response.json()
    assert len(items) == 1, items
    return items[0]


def decide(client, approval, action="approve", actor="tomas", owner="tomas", key=None, **extra):
    return client.post(
        f"/creators/{owner}/approvals/{approval['id']}/decision",
        json={"action": action, "revision": approval["revision"], **extra},
        headers={"Idempotency-Key": key or str(uuid4()), "X-Dealroom-Actor": actor},
    )


def messages(client, chat):
    return client.get(f"/conversations/{chat}").json()["messages"]


def run(worker, *args, **kwargs):
    result = worker(*args, **kwargs)
    assert result.returncode == 0, result.stderr.decode()


def test_dedicated_quote_uses_grounded_terms_even_when_model_formats_amount_differently(approval_chat):
    client, source, worker, _ = approval_chat
    chat = create_case(client, source)
    run(
        worker,
        {
            "language": "en",
            "missing": [],
            "dedicated_offer": {
                "publication_date": source.split(" on ")[1].split(" for ")[0],
                "content_language": "es",
                "category": "consumer_electronics",
                "product": "headphones",
                "amount": "8000.00",
                "payment_days": 30,
                "organic_only": True,
                "no_exclusivity": True,
            },
        },
    )
    approval = current_approval(client)
    assert approval["conversation_id"] == chat
    assert approval["candidate"]["amount"] == "9000.00"


def test_creator_can_offer_an_exact_amount_conditioned_on_one_story(approval_chat):
    from datetime import UTC, datetime, timedelta

    from test_challenge_close import confirm, open_offer, snapshot

    client, _, worker, _ = approval_chat
    day = (datetime.now(UTC).date() + timedelta(days=60)).isoformat()
    chat = open_offer(
        client,
        worker,
        source=f"Fitness apparel brand. One Instagram Reel in Spanish on {day}, "
        "organic only, no exclusivity, net 30. Our final budget is USD 800.",
    )

    def pending():
        [item] = client.get("/creators/lucia/approvals", headers={"X-Dealroom-Actor": "lucia"}).json()
        return item

    original = pending()
    assert (
        decide(
            client,
            original,
            "instruct",
            actor="lucia",
            owner="lucia",
            instruction="Offer them 1,000 if they add a story",
        ).status_code
        == 202
    )
    run(worker)
    revised = pending()
    assert revised["id"] != original["id"]
    assert revised["candidate"]["amount"] == "1000.00"
    terms = revised["candidate"]["terms"]
    assert terms["deliverables"] == [
        {"code": "instagram_reel", "quantity": 1},
        {"code": "instagram_story", "quantity": 1},
    ]
    assert not snapshot(client, chat)["deal"]["quote"]
    assert decide(client, revised, actor="lucia", owner="lucia").status_code == 202
    run(worker)
    sent = snapshot(client, chat)
    assert sent["deal"]["quote"]["offer_terms"] == terms
    assert sent["deal"]["quote"]["total"] == "1000.00"
    assert sent["agreement"] is None
    assert confirm(client, chat).status_code == 202
    run(worker)
    closing = pending()
    assert closing["action"] == "close"
    assert closing["candidate"]["terms"] == terms
    assert snapshot(client, chat)["agreement"] is None
    assert decide(client, closing, actor="lucia", owner="lucia").status_code == 202
    run(worker)
    assert snapshot(client, chat)["agreement"]["terms"] == terms


def test_restart_reconciles_checkpoint_and_publishes_the_exact_approved_offer_once(approval_chat):
    from psycopg import connect

    client, source, worker, url = approval_chat
    chat = create_case(client, source)
    crashed = worker(failpoint="after_interrupt")
    assert crashed.returncode == 78, crashed.stderr.decode()
    with connect(url) as connection:
        connection.execute("UPDATE challenge_job SET lease_until=now() - interval '1 second'")
    run(worker)
    assert (
        client.get("/creators/tomas/approvals", headers={"X-Dealroom-Actor": "brand"}).status_code == 404
    )
    approval = current_approval(client)
    assert approval["source"] == source
    assert approval["candidate"]["amount"] == "9000.00"
    assert approval["reasons"] == ["dedicated_video"]
    assert all("9,000" not in message["text"] for message in messages(client, chat))
    assert decide(client, approval, actor="brand").status_code == 404
    assert decide(client, approval | {"revision": approval["revision"] + 1}).status_code == 409
    assert decide(client, approval, actor="lucia", owner="lucia").status_code == 404
    key = str(uuid4())
    decision = decide(client, approval, key=key)
    assert decision.status_code == 202
    assert decide(client, approval, key=key).json() == decision.json()
    assert decide(client, approval, action="reject", key=key).status_code == 409
    interrupted = worker(failpoint="after_resume")
    assert interrupted.returncode == 78, interrupted.stderr.decode()
    assert all("9,000" not in message["text"] for message in messages(client, chat))
    with connect(url) as connection:
        connection.execute("UPDATE challenge_job SET lease_until=now() - interval '1 second'")
    run(worker)
    run(worker)
    published = [message["text"] for message in messages(client, chat) if "9,000.00" in message["text"]]
    assert len(published) == 1
    assert "no exclusivity" in published[0].lower()
    assert client.get("/creators/tomas/approvals", headers={"X-Dealroom-Actor": "tomas"}).json() == []


@pytest.mark.parametrize("change", ["new_message", "policy", "expiry"])
def test_stale_or_expired_decision_cannot_publish(approval_chat, change):
    from psycopg import connect

    client, source, worker, url = approval_chat
    chat = create_case(client, source)
    run(worker)
    approval = current_approval(client)
    if change == "new_message":
        approved = decide(client, approval)
        assert approved.status_code == 202
        updated = client.post(
            f"/conversations/{chat}/messages",
            json={"message": "Please pause the offer."},
            headers={"Idempotency-Key": str(uuid4())},
        )
        assert updated.status_code == 202
    else:
        query = {
            "policy": "UPDATE challenge_creator SET voice='New voice' WHERE id='tomas'",
            "expiry": "UPDATE challenge_approval SET expires_at=now() - interval '1 minute'",
        }[change]
        with connect(url) as connection:
            connection.execute(query)
        assert decide(client, approval).status_code == 409
        if change == "expiry":
            assert (
                client.get("/creators/tomas/approvals", headers={"X-Dealroom-Actor": "tomas"}).json()
                == []
            )
            snapshot = client.get(f"/conversations/{chat}").json()
            assert snapshot["approval_expired"] is True
            assert snapshot["waiting_for_creator"] is False
            assert snapshot["firm_offer_available"] is False
            fresh = client.post(
                f"/conversations/{chat}/messages",
                json={"message": "Please review the offer again."},
                headers={"Idempotency-Key": str(uuid4())},
            )
            assert fresh.status_code == 202
    run(worker, {"language": "en", "missing": ["date"]})
    assert all("9,000" not in message["text"] for message in messages(client, chat))


def test_guidance_creates_a_new_exact_request_and_reject_does_not_publish(approval_chat):
    client, source, worker, _ = approval_chat
    chat = create_case(client, source)
    run(worker)
    approval = current_approval(client)
    assert (
        decide(client, approval, "instruct", instruction="Maybe something a bit lower").status_code
        == 202
    )
    run(worker)
    clarified = current_approval(client)
    assert clarified["id"] != approval["id"]
    assert clarified["guidance_prompt"]
    assert decide(client, clarified, "instruct", instruction="Offer USD 8500").status_code == 202
    run(worker)
    revised = current_approval(client)
    assert revised["id"] != clarified["id"]
    assert revised["candidate"]["amount"] == "8500.00"
    assert decide(client, clarified).status_code == 409
    assert decide(client, revised, "reject").status_code == 202
    run(worker)
    assert all(
        "8,500" not in message["text"] and "9,000" not in message["text"]
        for message in messages(client, chat)
    )
    assert client.get("/creators/tomas/approvals", headers={"X-Dealroom-Actor": "tomas"}).json() == []


@pytest.mark.parametrize("suffix", [" Our sponsor is a casino.", " These are gaming headphones."])
def test_ambiguous_or_restricted_category_cannot_enter_approval(approval_chat, suffix):
    client, source, worker, _ = approval_chat
    chat = create_case(client, source + suffix)
    run(worker)
    assert client.get("/creators/tomas/approvals", headers={"X-Dealroom-Actor": "tomas"}).json() == []
    assert all("9,000" not in message["text"] for message in messages(client, chat))


def test_simultaneous_brand_update_and_creator_decision_cannot_publish_old_terms(approval_chat):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    client, source, worker, _ = approval_chat
    chat = create_case(client, source)
    run(worker)
    approval = current_approval(client)
    gate = Barrier(2)

    def approve():
        gate.wait(timeout=5)
        return decide(client, approval).status_code

    def update():
        gate.wait(timeout=5)
        return client.post(
            f"/conversations/{chat}/messages",
            json={"message": "We have changed the terms. Please hold."},
            headers={"Idempotency-Key": str(uuid4())},
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = pool.submit(approve), pool.submit(update)
        assert results[0].result() in {202, 409}
        assert results[1].result() == 202

    run(worker, {"language": "en", "missing": ["deliverables"]})
    assert all("9,000" not in item["text"] for item in messages(client, chat))
