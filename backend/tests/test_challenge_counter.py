import pytest
from test_challenge_qualification import BASE, decide


@pytest.mark.parametrize(
    ("message", "codes", "total"),
    [
        ("Add one set of three Stories.", ["instagram_reel", "stories_set_of_three"], "1650.00"),
        ("Replace the Reel with one set of three Stories.", ["stories_set_of_three"], "800.00"),
        ("Sumemos tres historias.", ["instagram_reel", "stories_set_of_three"], "1650.00"),
    ],
)
def test_explicit_scope_operations_reprice_the_correct_package(message, codes, total):
    original = decide(BASE + " USD 800.")["sheet"]
    revised = decide(message, previous=original)["sheet"]
    assert [line["code"] for line in revised["terms"]["deliverables"]] == codes
    assert revised["quote"]["total"] == total
    assert revised["first_offer"] == original["first_offer"]


def test_scope_removal_requires_an_existing_item_and_leaves_at_least_one():
    original = decide(BASE.replace("One Instagram Reel", "Two Instagram Reels") + " USD 800.")["sheet"]
    reduced = decide("Remove one Reel.", previous=original)["sheet"]
    assert reduced["terms"]["deliverables"] == [{"code": "instagram_reel", "quantity": 1}]
    for message in (
        "Remove one Reel.",
        "Replace the TikTok video with three Stories.",
        "Add 20 Reels.",
        "Add a Story and remove a Reel.",
    ):
        revised = decide(message, previous=reduced)["sheet"]
        assert revised["status"] == "clarifying"
        assert revised["quote"] is None
        assert revised["terms"]["deliverables"] == reduced["terms"]["deliverables"]


def test_conditional_budget_waits_for_explicit_scope_and_amount():
    original = decide(BASE + " USD 800.")["sheet"] | {"revision_id": "open-offer"}
    pending = decide("We can do USD 1,000 if you can add a Story.", previous=original)["sheet"]
    assert pending["quote"] is None
    assert pending["terms"]["brand_amount"] == "800.00"
    assert pending["pending_scope"]["amount"] == "1000.00"
    assert pending["pending_scope"]["base_revision_id"] == "open-offer"
    assert pending["pending_scope"]["edit"]["items"][0]["code"] == "instagram_story"
    wait = decide("Our team is still discussing.", previous=pending)["sheet"]
    assert wait["quote"] is None
    assert wait["pending_scope"] == pending["pending_scope"]
    settled = decide("One Reel and one Instagram Story for USD 1000 total.", previous=wait)["sheet"]
    assert not settled.get("pending_scope")
    assert [line["code"] for line in settled["terms"]["deliverables"]] == [
        "instagram_reel",
        "instagram_story",
    ]
    assert settled["status"] == "awaiting_review"


def test_explicit_scope_reference_uses_the_published_counter():
    original = decide(BASE + " USD 800.")["sheet"]
    original["quote"]["offer_terms"]["deliverables"].append({"code": "instagram_story", "quantity": 1})
    result = decide("Add another Reel to your offer.", previous=original)["sheet"]
    assert result["terms"]["deliverables"] == [
        {"code": "instagram_reel", "quantity": 2},
        {"code": "instagram_story", "quantity": 1},
    ]
    assert result["first_offer"] == original["first_offer"]
    unclear = decide("Add another Reel.", previous=original)["sheet"]
    assert unclear["status"] == "clarifying"
    answered = decide("Add another Reel to your offer.", previous=unclear)["sheet"]
    assert answered["terms"]["deliverables"] == result["terms"]["deliverables"]


def test_original_brief_reference_keeps_the_first_package():
    original = decide(BASE + " USD 800.")["sheet"]
    expanded = decide("Add one Reel.", previous=original)["sheet"]
    revised = decide("Add one Reel to our original brief.", previous=expanded)["sheet"]
    assert revised["terms"]["deliverables"] == [{"code": "instagram_reel", "quantity": 2}]


@pytest.mark.parametrize(
    "message",
    ["Don't add another Reel.", "Add 1000 Reels.", "Add one Reel and a podcast episode."],
)
def test_ambiguous_or_rejected_scope_edits_cannot_change_the_package(message):
    original = decide(BASE + " USD 800.")["sheet"]
    revised = decide(message, previous=original)["sheet"]
    assert revised["quote"] is None
    assert revised["terms"]["deliverables"] == original["terms"]["deliverables"]


def test_written_quantity_and_package_condition_are_parsed_exactly():
    original = decide(BASE + " USD 800.")["sheet"]
    expanded = decide("Add four Reels.", previous=original)["sheet"]
    assert expanded["terms"]["deliverables"] == [{"code": "instagram_reel", "quantity": 5}]
    pending = decide("We can do USD 1,000 if the package includes another Reel.", previous=original)[
        "sheet"
    ]
    assert pending["quote"] is None
    assert pending["terms"]["brand_amount"] == "800.00"
    assert pending["pending_scope"]["edit"]["operation"] == "add"


def test_counter_carries_evidence_reprices_and_preserves_first_offer():
    opened = decide(BASE + " Our budget is USD 800.")
    assert opened["sheet"]["quote"]["total"] == "1200.00"
    assert opened["sheet"]["brand"]["first_amount"] == "800.00"
    extended = decide("Add 31 days of worldwide paid usage.", previous=opened["sheet"])
    assert extended["sheet"]["quote"]["total"] == "1920.00"
    assert extended["sheet"]["quote"]["paid_usage"] == "720.00"
    assert extended["sheet"]["brand"]["first_amount"] == "800.00"
    assert extended["sheet"]["terms"]["publication_date"] == "2026-12-18"
    assert extended["sheet"]["evidence"]["paid_usage_days"]["text"] == "31 days of worldwide paid usage"
    assert extended["reply"].startswith(
        "We can add 31 days of worldwide paid usage for USD 720.00. That brings the total to USD 1,920.00."
    )
    assert "2026-12-18" not in extended["reply"]
    repeated = decide("We can offer USD 800.", previous=extended["sheet"])
    assert repeated["sheet"]["quote"]["total"] == "1920.00"
    assert "The quote is still USD 1,920.00" in repeated["reply"]
    improved = decide("We can offer USD 1000.", previous=repeated["sheet"])
    assert improved["sheet"]["stage"] == 1
    assert improved["sheet"]["quote"]["total"] == "1720.00"


def test_clarification_followup_skips_the_opening_greeting():
    initial = decide("Hi, we'd like a Reel for our running apparel launch.")
    followup = decide("It should be in Spanish.", previous=initial["sheet"])
    assert followup["sheet"]["status"] == "clarifying"
    assert followup["reply"] == "Could you confirm the publication date?"


def test_multiple_clarification_questions_read_as_a_single_list():
    opening = decide("Hi, we'd like to work on something together.")
    assert opening["reply"] == (
        "Thanks for reaching out. Could you confirm which deliverables you need, "
        "the publication date, and the product category?"
    )


def test_paid_usage_followup_uses_the_language_of_the_new_request():
    opened = decide(BASE + " Our budget is USD 800.")
    revised = decide("¿Podemos sumar 31 días de pauta mundial?", previous=opened["sheet"])
    assert revised["reply"] == (
        "Podemos sumar 31 días de pauta mundial por USD 720.00. El total queda en USD 1,920.00."
    )


def test_paid_usage_followup_still_mentions_other_changed_terms():
    opened = decide(BASE + " Our budget is USD 800.")
    revised = decide(
        "Add 31 days of worldwide paid usage and change payment to net 15.",
        previous=opened["sheet"],
    )
    assert revised["sheet"]["quote"]["offer_terms"]["payment_days"] == 15
    assert "net 15" in revised["reply"]


def test_conditional_counter_clears_the_quote_and_preserves_known_amount():
    initial = decide(BASE + " Our budget is USD 800.")
    revised = decide(
        "If we can get 31 days paid usage, we might offer USD 1000.", previous=initial["sheet"]
    )
    assert revised["sheet"]["quote"] is None
    assert revised["sheet"]["status"] == "clarifying"
    assert revised["sheet"]["brand"]["latest_amount"] == "800.00"


def test_real_store_exposes_live_deal_revisions_and_inbox_filters(approval_chat):
    import json
    from datetime import UTC, datetime, timedelta
    from uuid import uuid4

    from test_challenge_approval import run

    client, _, worker, _ = approval_chat
    extraction = {"language": "en", "missing": []}
    future = (datetime.now(UTC).date() + timedelta(days=60)).isoformat()
    source = BASE.replace("2026-12-18", future)

    def start(name, message):
        response = client.post(
            "/conversations",
            json={"creator_id": "lucia", "brand_name": name, "message": message},
            headers={"Idempotency-Key": str(uuid4())},
        )
        assert response.status_code == 202
        run(worker, extraction)
        return response.json()

    first = start("Real", source + " USD 800.")
    start("Incomplete", "Hi, we'd like to do something together.")
    start("Spam", "Click here to claim your marketing prize.")
    url = f"/conversations/{first['conversation_id']}"
    first_deal = client.get(url).json()["deal"]
    assert first_deal["quote"]["total"] == "1200.00"
    assert first_deal["offer_id"] == first["action_id"]
    change = client.post(
        url + "/messages",
        json={"message": "Add 31 days of worldwide paid usage."},
        headers={"Idempotency-Key": str(uuid4())},
    )
    run(worker, extraction)
    with client.stream(
        "GET", url + "/events", params={"action_id": change.json()["action_id"]}
    ) as stream:
        frames = [json.loads(line[6:]) for line in stream.iter_lines() if line.startswith("data: ")]
    revisions = [frame["data"] for frame in frames if frame["type"] == "deal.updated"]
    assert [deal["quote"]["total"] for deal in revisions] == ["1200.00", "1920.00"]
    assert client.get(url).json()["deal"] == revisions[-1]
    assert [row["brand_name"] for row in client.get("/creators/lucia/inbox").json()] == [
        "Real",
        "Incomplete",
    ]
    assert [row["brand_name"] for row in client.get("/creators/lucia/inbox?filtered=true").json()] == [
        "Spam"
    ]


def test_product_only_requires_and_resumes_exact_approval(approval_chat):
    from datetime import UTC, datetime, timedelta
    from uuid import uuid4

    from test_challenge_approval import decide, messages, run

    client, _, worker, _ = approval_chat
    future = (datetime.now(UTC).date() + timedelta(days=60)).isoformat()
    body = {
        "creator_id": "lucia",
        "brand_name": "Gift",
        "message": BASE.replace("2026-12-18", future) + " Product only.",
    }
    response = client.post("/conversations", json=body, headers={"Idempotency-Key": str(uuid4())})
    chat = response.json()["conversation_id"]
    run(worker, {"language": "en", "missing": []})
    queue = client.get("/creators/lucia/approvals", headers={"X-Dealroom-Actor": "lucia"}).json()
    assert len(queue) == 1
    request = queue[0]
    assert request["reasons"] == ["product_only"]
    assert not client.get(f"/conversations/{chat}").json()["deal"]["quote"]
    assert decide(client, request, actor="lucia", owner="lucia").status_code == 202
    run(worker)
    assert sum("in exchange for the product" in item["text"] for item in messages(client, chat)) == 1
    assert client.get(f"/conversations/{chat}").json()["deal"]["quote"]["total"] == "0.00"


def test_negation_and_competing_rights_do_not_publish_ambiguous_terms():
    initial = decide(BASE + " USD 800.")
    remove = decide("We no longer want the Instagram Reel.", previous=initial["sheet"])
    assert remove["sheet"]["quote"] is None
    assert remove["sheet"]["status"] == "clarifying"
    options = decide(
        "Either 30 days of worldwide paid usage or 60 days of worldwide paid usage.",
        previous=initial["sheet"],
    )
    assert options["sheet"]["quote"] is None
    assert "paid_usage_days" in options["sheet"]["unresolved"]


def test_offer_accepts_postfixed_usd_and_dates_written_in_english():
    source = BASE.replace("2026-12-18", "December 18, 2026")
    offer = decide(source + " Our budget is 800 USD.")
    assert offer["sheet"]["status"] == "quoted"
    assert offer["sheet"]["brand"]["first_amount"] == "800.00"


def test_blocked_sponsor_cannot_be_overridden_by_a_second_category():
    outcome = decide(BASE + " The sponsor is a betting company. USD 800.")
    assert outcome["sheet"]["status"] == "declined"


def test_creator_can_turn_a_gifting_request_into_a_compliant_cash_offer(approval_chat):
    from datetime import UTC, datetime, timedelta
    from uuid import uuid4

    from test_challenge_approval import decide, messages, run

    client, _, worker, _ = approval_chat
    future = (datetime.now(UTC).date() + timedelta(days=60)).isoformat()
    result = client.post(
        "/conversations",
        json={
            "creator_id": "lucia",
            "brand_name": "Gift until budget",
            "message": BASE.replace("2026-12-18", future) + " Product only.",
        },
        headers={"Idempotency-Key": str(uuid4())},
    )
    run(worker, {"language": "en", "missing": []})
    chat = result.json()["conversation_id"]
    headers = {"X-Dealroom-Actor": "lucia"}
    [approval] = client.get("/creators/lucia/approvals", headers=headers).json()
    response = decide(
        client, approval, "instruct", actor="lucia", owner="lucia", instruction="Offer USD 1300"
    )
    assert response.status_code == 202
    run(worker)
    assert sum("USD 1,300.00" in item["text"] for item in messages(client, chat)) == 1
    assert client.get("/creators/lucia/approvals", headers=headers).json() == []


def test_counter_never_reduces_an_already_higher_explicit_brand_offer():
    opened = decide(BASE + " Our budget is USD 1800.")
    assert opened["sheet"]["quote"]["total"] == "1800.00"
    assert opened["sheet"]["quote"]["brand_offer_adjustment"] == "600.00"
    assert "1,800.00" in opened["reply"]


def test_paid_rights_are_still_charged_when_the_brand_initially_offers_above_list():
    opened = decide(BASE + " USD 1800.")
    rights = decide("Add 31 days of worldwide paid usage.", previous=opened["sheet"])
    assert rights["sheet"]["quote"]["total"] == "2520.00"
    assert rights["sheet"]["quote"]["paid_usage"] == "720.00"
    repeated = decide("Our budget remains USD 1800.", previous=rights["sheet"])
    assert repeated["sheet"]["quote"]["total"] == "2520.00"


def test_reply_language_uses_brand_message_and_not_the_content_language():
    offer = decide(BASE + " Our budget is USD 800.")
    assert offer["sheet"]["terms"]["content_language"] == "es"
    from test_challenge_qualification import NOW, PROFILES

    from app.challenge import negotiation

    wrong_model_language = negotiation.negotiate(
        BASE + " Our budget is USD 800.",
        15,
        PROFILES["lucia"],
        NOW,
        language="es",
    )
    assert "I can do the Reel for USD 1,200.00" in wrong_model_language["reply"]


def test_usd_amount_followed_by_sentence_punctuation_is_preserved():
    outcome = decide(BASE + " Our budget is USD 1,800, with the terms above.")
    assert outcome["sheet"]["brand"]["first_amount"] == "1800.00"
    assert outcome["sheet"]["quote"]["total"] == "1800.00"


def test_low_budget_counter_explains_the_current_scope_without_private_rates():
    outcome = decide(BASE + " Our budget is USD 800.")
    assert outcome["sheet"]["quote"]["total"] == "1200.00"
    assert outcome["reply"] == (
        "I can do the Reel for USD 1,200.00, including organic use. Do you have any room in the budget?"
    )
    assert "950" not in outcome["reply"]


def test_paid_usage_trade_keeps_the_primary_quote_and_shortens_only_the_license():
    outcome = decide(
        BASE.replace("organic only", "61 days of worldwide paid usage") + " Our budget is USD 2000."
    )
    quote = outcome["sheet"]["quote"]
    trade = outcome["sheet"]["scope_alternative"]
    assert quote["total"] == "2280.00"
    assert quote["offer_terms"]["paid_usage_days"] == 61
    assert trade["total"] == "2000.00"
    assert trade["offer_terms"] == quote["offer_terms"] | {"paid_usage_days": 60}
    assert "Paid usage is a separate license" in outcome["reply"]
    assert "60 days of worldwide paid usage would be USD 2,000.00" in outcome["reply"]
    requested = decide("We need 60 days of worldwide paid usage.", previous=outcome["sheet"])
    assert requested["sheet"]["quote"]["total"] == trade["total"]
    assert requested["sheet"]["quote"]["offer_terms"] == trade["offer_terms"]


def test_scope_trade_can_remove_a_different_line_while_keeping_rights():
    outcome = decide(
        BASE.replace("One Instagram Reel", "One Instagram Reel and three Stories")
        + " Our budget is USD 500."
    )
    trade = outcome["sheet"]["scope_alternative"]
    assert trade["total"] == "500.00"
    assert trade["offer_terms"]["deliverables"] == [{"code": "stories_set_of_three", "quantity": 1}]
    assert trade["offer_terms"]["paid_usage_days"] == 0
    assert trade["offer_terms"]["exclusivity_days"] == 0


def test_license_trade_preserves_a_previously_offered_content_premium():
    opened = decide(BASE + " Our budget is USD 1800.")
    outcome = decide(
        "We need 31 days of worldwide paid usage. USD 2000 is our budget.",
        previous=opened["sheet"],
    )
    trade = outcome["sheet"]["scope_alternative"]
    assert trade["total"] == "2000.00"
    assert trade["offer_terms"]["paid_usage_days"] == 0
    assert trade["offer_terms"]["usage_channel"] is None
    assert trade["offer_terms"]["usage_territory"] is None
    too_low = decide(
        "We need 31 days of worldwide paid usage. USD 1740 is our budget.",
        previous=opened["sheet"],
    )
    assert "scope_alternative" not in too_low["sheet"]
