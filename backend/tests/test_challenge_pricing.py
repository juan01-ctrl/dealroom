import json
from datetime import date
from pathlib import Path

import pytest

from app.challenge import negotiation

PROFILES = {
    row["id"]: row
    for row in json.loads((Path(__file__).parents[1] / "app/challenge/creators.json").read_text())
}


@pytest.mark.parametrize(
    ("creator", "codes", "usage", "exclusive", "stage", "content", "total"),
    [
        ("lucia", ["instagram_reel"], 31, 30, 0, "1200.00", "2220.00"),
        ("lucia", ["instagram_reel"], 31, 0, 0, "1200.00", "1920.00"),
        ("lucia", ["instagram_reel"], 30, 0, 0, "1200.00", "1560.00"),
        (
            "lucia",
            ["instagram_reel", "stories_set_of_three", "tiktok_video"],
            0,
            0,
            0,
            "2517.50",
            "2517.50",
        ),
        (
            "lucia",
            ["instagram_reel", "stories_set_of_three", "tiktok_video"],
            0,
            0,
            2,
            "2100.00",
            "2100.00",
        ),
        ("tomas", ["youtube_integration"], 30, 0, 0, "3500.00", "4200.00"),
    ],
)
def test_quote_uses_cents_inclusive_periods_and_per_item_floors(
    creator, codes, usage, exclusive, stage, content, total
):
    terms = negotiation.Terms(
        deliverables=[{"code": code, "quantity": 1} for code in codes],
        paid_usage_days=usage,
        exclusivity_days=exclusive,
    )
    quote = negotiation.compute_quote(terms, PROFILES[creator], stage)
    assert quote["content_subtotal"] == content
    assert quote["total"] == total


def test_date_and_rights_caps_are_inclusive():
    terms = negotiation.Terms(
        deliverables=[{"code": "instagram_reel", "quantity": 1}],
        publication_date=date(2027, 3, 15),
        category="fitness_apparel",
        content_language="es",
        paid_usage_days=90,
        exclusivity_days=60,
        payment_days=30,
    )
    assert negotiation.policy_result(terms, PROFILES["lucia"], date(2027, 2, 1)) == (None, [])
    over = terms.model_copy(update={"paid_usage_days": 91, "exclusivity_days": 61, "payment_days": 31})
    assert negotiation.policy_result(over, PROFILES["lucia"], date(2027, 2, 1)) == (
        None,
        ["paid_usage_limit", "exclusivity_limit", "payment_terms"],
    )


def test_approved_reply_keeps_the_discounted_rights_breakdown():
    terms = negotiation.Terms(
        deliverables=[{"code": "instagram_reel", "quantity": 1}],
        publication_date=date(2027, 3, 15),
        content_language="es",
        paid_usage_days=31,
        usage_territory="worldwide",
        usage_channel="direct",
        exclusivity_days=0,
        payment_days=30,
    )
    candidate = negotiation.ScopedOffer(terms=terms, amount="1500.00", reasons=["below_floor"])
    reply = negotiation.render_scoped_offer(candidate, "en", "lucia", PROFILES["lucia"], stage=1)
    assert "USD 645.00" in reply
    assert "USD 1,500.00" in reply


def test_bundle_percentage_uses_plain_decimal_on_the_wire():
    terms = negotiation.Terms(deliverables=[{"code": "instagram_reel", "quantity": 3}])
    quote = negotiation.compute_quote(terms, PROFILES["lucia"], stage=2)
    assert quote["bundle_discount_percentage"] == "10"


def test_creator_guidance_uses_localized_amount_and_one_story():
    from app.challenge.negotiation import ScopedOffer, scoped_guidance
    from app.challenge.terms import Terms

    day = date(2027, 2, 15)
    terms = Terms(
        deliverables=[{"code": "instagram_reel", "quantity": 1}],
        publication_date=day,
        category="fitness_apparel",
        content_language="es",
        paid_usage_days=0,
        exclusivity_days=0,
        payment_days=30,
    )
    original = ScopedOffer(terms=terms, amount="800.00", reasons=["below_floor"])
    proposal = scoped_guidance(original, "Ofrecé USD 1.000 si agregan una Story", PROFILES["lucia"], day)
    assert proposal is not None
    assert proposal.amount == "1000.00"
    assert proposal.terms.deliverables[-1].code == "instagram_story"
    assert "single_story" in proposal.reasons
    assert (
        scoped_guidance(
            original,
            "Ofrecé USD 1.000 si agregan una Story o cambian los derechos",
            PROFILES["lucia"],
            day,
        )
        is None
    )
