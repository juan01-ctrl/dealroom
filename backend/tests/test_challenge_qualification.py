from datetime import UTC, datetime

from test_challenge_pricing import PROFILES

from app.challenge import negotiation

NOW = datetime(2026, 12, 2, tzinfo=UTC)
BASE = "We are a fitness apparel brand. One Instagram Reel in Spanish on 2026-12-18, organic only, no exclusivity, net 30."


def decide(source, profile="lucia", previous=None):
    return negotiation.negotiate(source, 15, PROFILES[profile], NOW, previous=previous, language="en")


def test_complete_real_offers_rank_ahead_of_incomplete_and_filtered():
    real = decide(BASE + " Our budget is USD 800.")
    incomplete = decide("Hi, we'd like to do something together.")
    spam = decide("Click here to claim your marketing prize.")
    assert real["sheet"]["score"] == 100
    assert real["sheet"]["tier"] > incomplete["sheet"]["tier"]
    assert spam["sheet"]["status"] == "filtered"
    assert spam["reply"] is None
    revived = decide(BASE + " Our budget is USD 800.", previous=spam["sheet"])
    assert revived["sheet"]["status"] == "quoted"


def test_active_conflict_and_product_only_are_distinct():
    conflict = decide(BASE.replace("fitness apparel", "sports drinks") + " Our budget is USD 800.")
    gifting = decide(BASE + " Product only, no fee.")
    blocked = decide(BASE.replace("fitness apparel", "betting") + " Our budget is USD 800.")
    assert conflict["sheet"]["status"] == "declined"
    assert blocked["sheet"]["status"] == "declined"
    assert gifting["sheet"]["status"] == "awaiting_review"
    assert gifting["candidate"]["reasons"] == ["product_only"]


def test_category_hint_requires_a_verbatim_span_and_supported_mapping():
    from app.challenge.terms import CategoryHint

    source = BASE.replace("fitness apparel brand", "leggings brand") + " USD 800."
    grounded = negotiation.negotiate(
        source,
        15,
        PROFILES["lucia"],
        NOW,
        category_hint=CategoryHint(category="fitness_apparel", span="leggings"),
    )
    hallucinated = negotiation.negotiate(
        source,
        15,
        PROFILES["lucia"],
        NOW,
        category_hint=CategoryHint(category="fitness_apparel", span="yoga pants"),
    )
    mislabeled = negotiation.negotiate(
        source,
        15,
        PROFILES["lucia"],
        NOW,
        category_hint=CategoryHint(category="consumer_electronics", span="leggings"),
    )
    assert grounded["sheet"]["status"] == "quoted"
    assert grounded["sheet"]["evidence"]["category"]["text"] == "leggings"
    assert hallucinated["sheet"]["status"] == mislabeled["sheet"]["status"] == "clarifying"


def test_spanish_no_exclusivity_preserves_the_requested_reel():
    from app.challenge.terms import term_patch

    source = (
        "Hola, somos una marca de ropa deportiva. Queremos un Reel en español, "
        "no queremos exclusividad y todavía no sabemos la fecha."
    )
    patch, unresolved = term_patch(source)
    assert patch["deliverables"][0] == [{"code": "instagram_reel", "quantity": 1}]
    assert patch["exclusivity_days"][0] == 0
    assert "publication_date" not in patch
    assert not unresolved


def test_per_unit_price_requires_total_before_counting_the_opening_offer():
    source = BASE.replace("One Instagram Reel", "Two Instagram Reels") + " USD 1200 per Reel."
    opening = decide(source)["sheet"]
    assert opening["status"] == "clarifying"
    assert opening["brand"]["first_amount"] is None
    assert "brand_amount" in opening["unresolved"]
    confirmed = decide("The full package totals USD 2400.", previous=opening)["sheet"]
    assert confirmed["status"] == "quoted"
    assert confirmed["brand"]["first_amount"] == "2400.00"
    assert confirmed["terms"]["deliverables"][0]["quantity"] == 2


def test_price_ceiling_and_payment_alternatives_need_explicit_terms():
    for phrase in (
        "Our budget is up to USD 1200.",
        "Our maximum budget is USD 1200.",
        "Nuestro presupuesto es USD 1200 por Reel.",
        "Nuestro presupuesto es 1200 USD por Instagram Reel.",
        "We can pay USD 1200 for each of the requested Reels.",
    ):
        outcome = decide(BASE + " " + phrase)["sheet"]
        assert outcome["status"] == "clarifying"
        assert outcome["brand"]["first_amount"] is None

    for payment in (
        "net 30 or net 90",
        "net 30 or 90",
        "neto 30 o 90",
        "net 30, or payment on publication",
    ):
        opening = decide(BASE.replace("net 30", payment) + " USD 1200.")["sheet"]
        assert opening["status"] == "clarifying"
        assert "payment_days" in opening["unresolved"]
        resolved = decide("Net 30 works for us.", previous=opening)["sheet"]
        assert resolved["status"] == "quoted"
        assert resolved["terms"]["payment_days"] == 30


def test_publication_beyond_horizon_clarifies_and_a_new_date_can_recover():
    source = BASE.replace("2026-12-18", "9999-12-20").replace("no exclusivity", "60 days of exclusivity")
    opening = decide(source + " USD 1500.")["sheet"]
    assert opening["status"] == "clarifying"
    assert opening["quote"] is None
    revised = decide("Let's use 2027-02-15 instead.", previous=opening)["sheet"]
    assert revised["status"] == "quoted"
    assert revised["terms"]["publication_date"] == "2027-02-15"
