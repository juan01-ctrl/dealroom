import re
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .approval_policy import guidance_amount, voice_intro
from .terms import (
    CONDITIONAL,
    DELIVERABLES,
    SPAM,
    WITHDRAWAL,
    ScopeEdit,
    Terms,
    brand_reply_language,
    categories_in,
    detect_cash,
    detect_deliverables,
    first_match,
    grounded_category_hint,
    parse_scope_edit,
    publication_date_supported,
    term_patch,
)

CENT = Decimal("0.01")
ESSENTIAL = ("deliverables", "publication_date", "category", "content_language")
NEGOTIABLE = ("paid_usage_days", "exclusivity_days", "payment_days")
PAID_USAGE_FIELDS = {"paid_usage_days", "usage_territory", "usage_channel"}
QUESTIONS = {
    "deliverables": ("which deliverables you need", "qué entregables necesitan"),
    "publication_date": ("the publication date", "la fecha de publicación"),
    "category": ("the product category", "la categoría del producto"),
    "content_language": ("the content language", "el idioma del contenido"),
    "brand_amount": ("the exact USD budget", "el presupuesto exacto en USD"),
    "paid_usage_days": ("the paid usage duration", "la duración de la pauta"),
    "exclusivity_days": ("the exclusivity duration", "la duración de la exclusividad"),
    "payment_days": ("the net payment days", "el plazo neto de pago"),
    "usage_channel": ("the paid usage channel", "el canal de pauta"),
    "usage_territory": ("the paid usage territory", "el territorio de la pauta"),
}


class ScopedOffer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    terms: Terms
    amount: str = Field(pattern=r"^[0-9]{1,10}(?:\.[0-9]{1,2})?$")
    reasons: list[str]


def money(number: Decimal) -> str:
    return str(number.quantize(CENT, ROUND_HALF_UP))


def rate_for(policy: dict, code: str) -> tuple[Decimal, Decimal] | None:
    rates = policy["rates"]
    if code in rates:
        listed, floor = rates[code]
        return Decimal(listed), Decimal(floor)
    if code == "instagram_story" and "stories_set_of_three" in rates:
        listed, floor = rates["stories_set_of_three"]
        return Decimal(listed) / 3, Decimal(floor) / 3
    return None


def compute_quote(terms: Terms, policy: dict, stage: int) -> dict:
    stage = min(2, max(0, stage))
    bundle = policy.get("bundle")
    discount = Decimal(0)
    stories = sum(line.quantity for line in terms.deliverables if line.code == "instagram_story")
    bundle_units = (
        sum(line.quantity for line in terms.deliverables if line.code != "instagram_story")
        + stories // 3
    )
    if bundle and bundle_units >= bundle["minimum_units"]:
        discount = (
            min(
                Decimal(bundle["maximum_discount_percentage"]),
                (Decimal(5), Decimal("7.5"), Decimal(10))[stage],
            )
            / 100
        )
    content, listed = Decimal(0), Decimal(0)
    lines = []
    for line in terms.deliverables:
        rate = rate_for(policy, line.code)
        if rate is None:
            raise ValueError(f"No rate for {line.code}.")
        list_rate, floor = rate
        target = max(floor, (list_rate - (list_rate - floor) * stage / 2) * (1 - discount))
        item_total = Decimal(money(target * line.quantity))
        content += item_total
        listed += list_rate * line.quantity
        lines.append({"code": line.code, "quantity": line.quantity, "amount": money(item_total)})

    def surcharge(field, days):
        periods = ((days or 0) + 29) // 30
        return Decimal(money(content * Decimal(policy[field]["percentage"]) * periods / 100))

    paid_usage = surcharge("paid_usage", terms.paid_usage_days)
    exclusivity = surcharge("exclusivity", terms.exclusivity_days)
    return {
        "currency": "USD",
        "lines": lines,
        "content_subtotal": money(content),
        "list_subtotal": money(listed),
        "bundle_discount_percentage": format((discount * 100).normalize(), "f") if discount else "0",
        "paid_usage": money(paid_usage),
        "exclusivity": money(exclusivity),
        "total": money(content + paid_usage + exclusivity),
    }


def blocked_categories(policy):
    blocked = set(policy["blocked_categories"])
    if "betting" in blocked:
        blocked.add("betting_casinos")
    return blocked


def policy_result(terms: Terms, policy: dict, today: date, offered_amount: str | None = None):
    if terms.category in blocked_categories(policy):
        return "blocked_category", []
    active = policy.get("active_deal")
    reservations = policy.get("reservations", [active] if active else [])
    if terms.publication_date:
        if terms.publication_date < today:
            return "past_date", []
        exclusivity_offset = max((terms.exclusivity_days or 0) - 1, 0)
        if (
            not publication_date_supported(terms.publication_date, today)
            or (date.max - terms.publication_date).days < exclusivity_offset
        ):
            return "publication_out_of_range", []
        end = terms.publication_date + timedelta(days=exclusivity_offset)
        for reservation in reservations:
            if reservation["category"] != terms.category:
                continue
            start = (
                date.fromisoformat(reservation["start_date"])
                if reservation.get("start_date")
                else date.min
            )
            if terms.publication_date <= date.fromisoformat(reservation["end_date"]) and end >= start:
                return "active_conflict", []
    if any(rate_for(policy, line.code) is None for line in terms.deliverables):
        return "unsupported_scope", []
    reasons = []
    checks = (
        (
            "dedicated_video",
            "youtube_dedicated_video" in policy["needs_approval"]
            and any(line.code == "youtube_dedicated_video" for line in terms.deliverables),
        ),
        (
            "dietary_supplement",
            terms.category == "dietary_supplements" and "dietary_supplement" in policy["needs_approval"],
        ),
        ("product_only", bool(terms.noncash_description)),
        (
            "single_story",
            any(line.code == "instagram_story" for line in terms.deliverables)
            and "instagram_story" not in policy["rates"],
        ),
        (
            "short_lead_time",
            terms.publication_date
            and (terms.publication_date - today).days < policy.get("minimum_lead_days", 0),
        ),
        (
            "content_language",
            terms.content_language and terms.content_language not in policy["content_languages"],
        ),
        ("paid_usage_limit", (terms.paid_usage_days or 0) > policy["paid_usage"]["maximum_days"]),
        ("exclusivity_limit", (terms.exclusivity_days or 0) > policy["exclusivity"]["maximum_days"]),
        ("payment_terms", (terms.payment_days or 0) > policy["maximum_net_days"]),
    )
    reasons.extend(reason for reason, applies in checks if applies)
    if (
        offered_amount is not None
        and not terms.noncash_description
        and Decimal(offered_amount) < Decimal(compute_quote(terms, policy, 2)["total"])
    ):
        reasons.append("below_floor")
    return None, reasons


def complete(terms: Terms):
    return (
        all(getattr(terms, name) for name in ESSENTIAL)
        and all(getattr(terms, name) is not None for name in NEGOTIABLE)
        and (not terms.paid_usage_days or bool(terms.usage_channel and terms.usage_territory))
    )


def scoped_guidance(
    candidate: ScopedOffer, instruction: str, policy: dict, today: date
) -> ScopedOffer | None:
    price, *requirement = re.split(
        r"\s+(?:if they add|si agregan|si suman)\s+",
        instruction.strip(),
        maxsplit=1,
        flags=re.IGNORECASE,
    )
    amount = guidance_amount(price)
    if not amount:
        return None
    terms = candidate.terms.model_dump(mode="json")
    terms["noncash_description"] = None
    if requirement:
        requested = requirement[0].rstrip(".!").strip()
        added, span = detect_deliverables(requested)
        if re.fullmatch(r"(?:a|one|una|1) story|(?:una|1) historia", requested, re.IGNORECASE):
            added, span = [{"code": "instagram_story", "quantity": 1}], requested
        if len(added) != 1 or span != requested:
            return None
        quantities = {line["code"]: line["quantity"] for line in terms["deliverables"]}
        extra = added[0]
        quantities[extra["code"]] = quantities.get(extra["code"], 0) + extra["quantity"]
        terms["deliverables"] = [
            {"code": code, "quantity": quantity} for code, quantity in quantities.items()
        ]
    try:
        revised = Terms.model_validate(terms)
    except ValidationError:
        return None
    stop, reasons = policy_result(revised, policy, today, amount)
    if stop:
        return None
    return ScopedOffer(terms=revised, amount=amount, reasons=reasons)


def terms_for_offer(terms: Terms):
    defaults = {"paid_usage_days": 0, "exclusivity_days": 0, "payment_days": 30}
    proposed = [field for field, default in defaults.items() if getattr(terms, field) is None]
    return terms.model_copy(update={field: defaults[field] for field in proposed}), proposed


def price_stage(terms: Terms, previous: dict | None, changed: set[str]) -> int:
    if not previous or previous["status"] not in {"quoted", "awaiting_review"}:
        return 0
    old = Terms.model_validate(previous["terms"])
    original = {line.code: line.quantity for line in old.deliverables}
    updated = {line.code: line.quantity for line in terms.deliverables}
    rights = (terms.paid_usage_days or 0, terms.exclusivity_days or 0)
    old_rights = (old.paid_usage_days or 0, old.exclusivity_days or 0)
    increased = any(quantity > original.get(code, 0) for code, quantity in updated.items())
    decreased = any(quantity > updated.get(code, 0) for code, quantity in original.items())
    different_license = bool(
        terms.paid_usage_days
        and (terms.usage_territory != old.usage_territory or terms.usage_channel != old.usage_channel)
    )
    if (
        increased
        or any(new > prior for new, prior in zip(rights, old_rights, strict=True))
        or (terms.payment_days or 30) > (old.payment_days or 30)
        or different_license
        or any(getattr(old, field) != getattr(terms, field) for field in ESSENTIAL[1:])
    ):
        return 0
    relief = decreased or any(new < prior for new, prior in zip(rights, old_rights, strict=True))
    improvement = (
        "brand_amount" in changed
        and terms.brand_amount
        and Decimal(terms.brand_amount) > Decimal(old.brand_amount or "0")
    )
    return min(2, previous["stage"] + int(bool(relief or improvement)))


def score(terms: Terms) -> int:
    return (
        35 * bool(terms.deliverables)
        + 25 * bool(terms.brand_amount)
        + 15 * bool(terms.publication_date)
        + 15 * bool(terms.category)
        + 10 * (terms.paid_usage_days is not None and terms.exclusivity_days is not None)
    )


def render_quote(
    terms: Terms, quote: dict, language: str, creator: str, proposed=(), *, voice=None, follow_up=False
) -> str:
    labels = ", ".join(f"{line.quantity} × {DELIVERABLES[line.code]}" for line in terms.deliverables)
    amount = f"{Decimal(quote['total']):,.2f}"
    usage = f"USD {Decimal(quote['paid_usage']):,.2f}"
    exclusion = f"USD {Decimal(quote['exclusivity']):,.2f}"
    spanish = language == "es"
    concise = bool(voice and voice["length"] == "concise")
    rights = []
    if terms.paid_usage_days:
        rights.append(
            f"{terms.paid_usage_days} días de pauta ({terms.usage_territory}, {terms.usage_channel}) por {usage}"
            if spanish
            else f"{terms.paid_usage_days} days of paid usage ({terms.usage_territory}, {terms.usage_channel}) at {usage}"
        )
    else:
        rights.append("uso orgánico" if spanish else "organic use")
    if terms.exclusivity_days:
        rights.append(
            f"{terms.exclusivity_days} días de exclusividad por {exclusion}"
            if spanish
            else f"{terms.exclusivity_days} days of exclusivity at {exclusion}"
        )
    else:
        rights.append("sin exclusividad" if spanish else "no exclusivity")
    if spanish:
        intro = "¡Gracias por la propuesta!" if creator == "lucia" else "Gracias por el detalle."
        intro = "" if follow_up else (voice_intro(voice, language).strip() or intro) + " "
        speech = "español" if terms.content_language == "es" else "inglés"
        label = "Condiciones propuestas" if proposed else "Condiciones"
        if concise:
            return f"{intro}USD {amount} por {labels} en {speech} el {terms.publication_date}. {label}: {', '.join(rights)}, neto {terms.payment_days}."
        return (
            f"{intro}Para {labels} en {speech} el {terms.publication_date}, propongo USD {amount}. "
            f"{label}: {', '.join(rights)} y pago neto a {terms.payment_days} días."
        )
    intro = "Thanks for the details!" if creator == "lucia" else "Thanks for the brief."
    intro = "" if follow_up else (voice_intro(voice, language).strip() or intro) + " "
    speech = "Spanish" if terms.content_language == "es" else "English"
    label = "Proposed terms" if proposed else "Terms"
    if concise:
        return f"{intro}USD {amount} for {labels} in {speech} on {terms.publication_date}. {label}: {', '.join(rights)}, net {terms.payment_days}."
    return (
        f"{intro}For {labels} in {speech} on {terms.publication_date}, I can offer USD {amount}. "
        f"{label}: {', '.join(rights)}, net {terms.payment_days} payment."
    )


def quote_follow_up(quote: dict, previous: dict, language: str) -> str | None:
    old_terms = previous.get("offer_terms")
    if not old_terms:
        return None
    terms = quote["offer_terms"]
    changed = {key for key in terms if terms[key] != old_terms.get(key)} - {"brand_amount"}
    amount = f"USD {Decimal(quote['total']):,.2f}"
    es = language == "es"
    if not changed:
        if quote["total"] == previous["total"]:
            return f"La propuesta sigue en {amount}." if es else f"The quote is still {amount}."
        return (
            f"Puedo ofrecerles el mismo alcance por {amount}."
            if es
            else f"I can do the same scope for {amount}."
        )
    if not (
        changed <= PAID_USAGE_FIELDS
        and not old_terms.get("paid_usage_days")
        and terms["paid_usage_days"]
        and Decimal(quote["total"]) - Decimal(previous["total"]) == Decimal(quote["paid_usage"])
    ):
        return None
    fee = f"USD {Decimal(quote['paid_usage']):,.2f}"
    days = terms["paid_usage_days"]
    territory = terms["usage_territory"]
    whitelisted = terms["usage_channel"] == "whitelisted"
    if es:
        region = {"worldwide": "mundial", "US": "en EE. UU."}.get(territory, f"en {territory}")
        usage = "pauta con whitelisting" if whitelisted else "pauta"
        return f"Podemos sumar {days} días de {usage} {region} por {fee}. El total queda en {amount}."
    region = "US-only" if territory == "US" else territory
    usage = "whitelisted paid usage" if whitelisted else "paid usage"
    return f"We can add {days} days of {region} {usage} for {fee}. That brings the total to {amount}."


def render_scoped_offer(
    candidate: ScopedOffer, language: str, creator_id: str, policy: dict, *, stage: int
) -> str:
    if candidate.terms.noncash_description:
        detail = ", ".join(
            f"{line.quantity} × {DELIVERABLES[line.code]}" for line in candidate.terms.deliverables
        )
        return voice_intro(policy.get("voice_settings"), language) + (
            f"Podemos proponer {detail} el {candidate.terms.publication_date} a cambio del producto, "
            f"con uso orgánico y sin exclusividad."
            if language == "es"
            else f"We can offer {detail} on {candidate.terms.publication_date} in exchange for the product, "
            "with organic use and no exclusivity."
        )
    quote = compute_quote(candidate.terms, policy, stage)
    quote["total"] = candidate.amount
    return render_quote(candidate.terms, quote, language, creator_id, voice=policy.get("voice_settings"))


def result(sheet, status, reply, *, tier=0, candidate=None):
    return {
        "sheet": sheet | {"status": status, "tier": tier},
        "reply": reply,
        "candidate": candidate.model_dump(mode="json") if candidate else None,
    }


def negotiate(
    source: str,
    source_id: int,
    policy: dict,
    now: datetime,
    *,
    previous=None,
    language="en",
    category_hint=None,
    scope_request=None,
):
    previous = previous or {}
    language = brand_reply_language(source, language, previous.get("reply_language"))
    base = dict(previous.get("terms", {}))
    published = (previous.get("quote") or {}).get("offer_terms") or previous.get("last_published_terms")
    current_terms = Terms.model_validate(base) if base else None
    offer_terms = Terms.model_validate(published) if published else None
    original_items = (
        previous.get("original_deliverables")
        or ((previous.get("first_offer") or {}).get("terms") or {}).get("deliverables")
        or base.get("deliverables")
    )
    original_terms = Terms(deliverables=original_items) if original_items else None
    scope_edit = parse_scope_edit(source)
    patch, unresolved = term_patch(
        source,
        category_hint,
        current=current_terms,
        offer=offer_terms,
        original=original_terms,
        scope_edit=scope_edit,
    )
    if scope_request:
        selected = Terms.model_validate(scope_request["terms"]).model_dump(mode="json")
        patch = {field: (value, source) for field, value in selected.items() if base.get(field) != value}
        unresolved = set()
    pending_scope = previous.get("pending_scope")
    if isinstance(scope_edit, ScopeEdit) and first_match(CONDITIONAL, source):
        cash = {}
        detect_cash(source, cash, set())
        if "brand_amount" in cash:
            pending_scope = {
                "amount": cash["brand_amount"][0],
                "edit": scope_edit.model_dump(mode="json"),
                "base_revision_id": previous.get("offer_id") or previous.get("revision_id"),
                "message_id": source_id,
            }
    elif {"deliverables", "brand_amount"} <= patch.keys():
        pending_scope = None
    if pending_scope:
        for field in ("deliverables", "brand_amount"):
            patch.pop(field, None)
            unresolved.add(field)
    evidence = dict(previous.get("evidence", {}))
    for key, (value, span) in patch.items():
        base[key] = value
        evidence[key] = {"message_id": source_id, "text": span}
    unresolved = (set(previous.get("unresolved", [])) - patch.keys()) | unresolved
    terms = Terms.model_validate(base)
    if terms.publication_date and not publication_date_supported(terms.publication_date, now.date()):
        unresolved.add("publication_date")
    brand = {
        "first_amount": previous.get("brand", {}).get("first_amount") or terms.brand_amount,
        "latest_amount": terms.brand_amount,
        "product_only": bool(terms.noncash_description),
    }
    first_offer = previous.get("first_offer")
    if (
        first_offer is None
        and not previous.get("baseline_frozen")
        and not previous.get("brand", {}).get("first_amount")
        and patch.get("brand_amount")
        and terms.brand_amount
    ):
        first_offer = {
            "amount": terms.brand_amount,
            "terms": {
                key: value
                for key, value in terms.model_dump(mode="json").items()
                if key not in unresolved
            },
        }
    sheet = {
        "terms": terms.model_dump(mode="json"),
        "first_offer": first_offer,
        "baseline_frozen": previous.get("baseline_frozen", False),
        "reply_language": language,
        "brand": brand,
        "evidence": evidence,
        "stage": 0,
        "score": score(terms),
        "quote": None,
        "unresolved": sorted(unresolved),
        "defaults": [],
        "valid_until": None,
        "offer_id": None,
    }
    if pending_scope:
        sheet["pending_scope"] = pending_scope
    if original_items or terms.deliverables:
        sheet["original_deliverables"] = original_items or sheet["terms"]["deliverables"]
    if published:
        sheet["last_published_terms"] = published
    es = language == "es"
    if first_match(WITHDRAWAL, source):
        return result(sheet, "withdrawn", "Gracias por avisar." if es else "Thanks for letting me know.")
    if first_match(SPAM, source) and not patch and not unresolved:
        return result(sheet, "filtered", None)
    offered, defaults = terms_for_offer(terms)
    stop, reasons = policy_result(offered, policy, now.date())
    if (
        stop in {"active_conflict", "blocked_category"}
        or blocked_categories(policy)
        & (categories_in(source) | grounded_category_hint(source, category_hint)).keys()
    ):
        return result(
            sheet,
            "declined",
            "Gracias. No podemos trabajar en esta categoría en la fecha solicitada."
            if es
            else "Thanks for reaching out. We can’t take on this category for the requested campaign.",
        )
    missing = [key for key in ESSENTIAL if not getattr(terms, key)]
    if stop == "unsupported_scope":
        missing.append("deliverables")
    if stop in {"past_date", "publication_out_of_range"}:
        missing.append("publication_date")
    if offered.paid_usage_days:
        missing.extend(
            field for field in ("usage_territory", "usage_channel") if not getattr(offered, field)
        )
    if terms.noncash_description and (offered.paid_usage_days or offered.exclusivity_days):
        missing.extend(("paid_usage_days", "exclusivity_days"))
    missing = list(dict.fromkeys([*sorted(unresolved - {"noncash_description"}), *missing]))
    if missing:
        if pending_scope:
            return result(
                sheet,
                "clarifying",
                "¿Me confirman el paquete completo y el monto total en USD?"
                if es
                else "Could you confirm the full package and the total in USD?",
                tier=1,
            )
        details = [QUESTIONS[key][int(es)] for key in missing if key in QUESTIONS][:3]
        ask = (" y " if es else " and ").join(details) or (
            "las condiciones" if es else "the exact terms"
        )
        if len(details) == 3:
            conjunction = " y " if es else ", and "
            ask = ", ".join(details[:2]) + conjunction + details[2]
        greeting = "" if previous else ("Gracias por escribir. " if es else "Thanks for reaching out. ")
        question = f"¿Me pueden confirmar {ask}?" if es else f"Could you confirm {ask}?"
        message = greeting + question
        return result(sheet, "clarifying", message, tier=1)

    stage = price_stage(offered, previous or None, set(patch))
    quote = compute_quote(offered, policy, stage)
    priced_total = Decimal(quote["total"])
    previous_quote = previous.get("quote") or {}
    previous_terms = previous.get("terms") or {}
    same_work = all(previous_terms.get(field) == sheet["terms"][field] for field in ESSENTIAL)
    premium = Decimal(previous_quote.get("brand_offer_adjustment", "0")) if same_work else Decimal(0)
    amount = money(max(priced_total + premium, Decimal(terms.brand_amount or "0")))
    if Decimal(amount) > priced_total:
        quote["brand_offer_adjustment"] = money(Decimal(amount) - priced_total)
        quote["total"] = amount
    quote["offer_terms"] = offered.model_dump(mode="json")
    if terms.noncash_description:
        amount = "0.00"
    elif terms.brand_amount and first_match(
        r"\b(?:final budget|firm budget|take it or leave it|presupuesto final)\b", source
    ):
        floor = compute_quote(offered, policy, 2)["total"]
        if Decimal(terms.brand_amount) < Decimal(floor):
            amount = terms.brand_amount
            reasons.append("below_floor")
    if reasons:
        candidate = ScopedOffer(terms=offered, amount=amount, reasons=reasons)
        return result(
            sheet | {"defaults": defaults, "stage": stage},
            "awaiting_review",
            None,
            tier=3,
            candidate=candidate,
        )

    sheet.update(
        {
            "stage": stage,
            "quote": quote,
            "defaults": defaults,
            "valid_until": (now + timedelta(days=7)).isoformat(),
        }
    )
    reply = quote_follow_up(quote, previous_quote, language)
    budget = Decimal(terms.brand_amount or "0")
    is_counter = 0 < budget < Decimal(quote["total"])
    alternative = (
        scope_alternative(offered, policy, stage, budget, premium=premium) if is_counter else None
    )
    if alternative:
        sheet["scope_alternative"] = alternative
    if reply is None:
        if (
            not previous_quote
            and not defaults
            and not offered.paid_usage_days
            and not offered.exclusivity_days
            and len(offered.deliverables) == 1
            and offered.deliverables[0].code == "instagram_reel"
            and offered.deliverables[0].quantity == 1
        ):
            fee = f"USD {Decimal(quote['total']):,.2f}"
            reply = voice_intro(policy.get("voice_settings"), language) if not previous else ""
            reply += (
                f"Puedo hacer el Reel por {fee}, con uso orgánico."
                if es
                else f"I can do the Reel for {fee}, including organic use."
            )
            if alternative:
                reply += " " + render_alternative(offered, alternative, language)
            elif is_counter:
                reply += (
                    " ¿Tienen margen en el presupuesto?"
                    if es
                    else " Do you have any room in the budget?"
                )
        else:
            reply = render_quote(
                offered,
                quote,
                language,
                policy["id"],
                defaults,
                voice=policy.get("voice_settings"),
                follow_up=bool(previous),
            )
            reply += negotiation_note(
                offered, language, is_counter, alternative, follow_up=bool(previous_quote)
            )
    elif alternative and alternative != previous.get("scope_alternative"):
        reply += " " + render_alternative(offered, alternative, language)
    if scope_request and Decimal(scope_request["displayed_total"]) != Decimal(quote["total"]):
        reply += (
            " Actualicé el precio. Revisá el nuevo total antes de confirmar."
            if es
            else " The price has changed. Please review the new total before confirming."
        )
    return result(sheet, "quoted", reply, tier=3 if terms.brand_amount else 2)


def negotiation_note(
    terms: Terms, language: str, is_counter: bool, alternative: dict | None, *, follow_up: bool
) -> str:
    es = language == "es"
    notes = []
    if terms.paid_usage_days and not follow_up:
        notes.append(
            "La pauta es una licencia separada para usar el contenido como anuncio."
            if es
            else "Paid usage is a separate license to run the content as an ad."
        )
    if terms.exclusivity_days and not follow_up:
        notes.append(
            "La exclusividad reserva la categoría durante ese plazo."
            if es
            else "Exclusivity reserves the category for that period."
        )
    if is_counter and not notes and not follow_up:
        reel = (
            len(terms.deliverables) == 1
            and terms.deliverables[0].code == "instagram_reel"
            and terms.deliverables[0].quantity == 1
        )
        content = (
            ("el Reel" if reel else "el contenido solicitado")
            if es
            else ("the Reel" if reel else "the requested content")
        )
        notes.append(
            f"Ese precio cubre {content} y el uso orgánico."
            if es
            else f"That covers {content} and organic use."
        )
    if alternative:
        notes.append(render_alternative(terms, alternative, language))
    elif is_counter and not follow_up:
        notes.append(
            "¿Qué parte del alcance podrían ajustar?"
            if es
            else "Which part of the scope could you change?"
        )
    return " " + " ".join(notes) if notes else ""


def render_alternative(terms: Terms, alternative: dict, language: str) -> str:
    es = language == "es"
    scope = alternative["offer_terms"]
    amount = f"USD {Decimal(alternative['total']):,.2f}"
    days = scope["paid_usage_days"]
    if days == terms.paid_usage_days:
        detail = ", ".join(
            f"{line['quantity']} × {DELIVERABLES[line['code']]}" for line in scope["deliverables"]
        )
        return (
            f"Para ajustarnos al presupuesto, {detail} quedaría en {amount} con los mismos derechos."
            if es
            else f"To stay within your budget, {detail} would be {amount} with the same rights."
        )
    if not days:
        return (
            f"El mismo contenido con uso solo orgánico quedaría en {amount}."
            if es
            else f"The same content with organic use only would be {amount}."
        )
    region = scope["usage_territory"]
    if es:
        usage = "whitelisting" if scope["usage_channel"] == "whitelisted" else "pauta"
        region = {"worldwide": "mundial", "US": "solo en EE. UU."}.get(region, region)
        return f"El mismo contenido con {days} días de {usage} {region} quedaría en {amount}."
    usage = "whitelisting" if scope["usage_channel"] == "whitelisted" else "paid usage"
    region = "US-only" if region == "US" else region
    return f"The same content with {days} days of {region} {usage} would be {amount}."


def scope_alternative(terms: Terms, policy: dict, stage: int, budget: Decimal, *, premium=Decimal(0)):
    def priced(scope: Terms, *, retained_premium=Decimal(0)):
        quote = compute_quote(scope, policy, stage)
        if retained_premium:
            quote["total"] = money(Decimal(quote["total"]) + retained_premium)
            quote["brand_offer_adjustment"] = money(retained_premium)
        quote["offer_terms"] = scope.model_dump(mode="json")
        return quote

    def at_budget(quote):
        adjustment = budget - Decimal(quote["total"]) + Decimal(quote.get("brand_offer_adjustment", "0"))
        if adjustment:
            quote["brand_offer_adjustment"] = money(adjustment)
        quote["total"] = money(budget)
        return quote

    days = terms.paid_usage_days or 0
    if days:
        # Try the longest cheaper billing period first, then organic use.
        for reduced_days in range(((days - 1) // 30) * 30, -1, -30):
            updates = {"paid_usage_days": reduced_days}
            if not reduced_days:
                updates |= {"usage_channel": None, "usage_territory": None}
            quote = priced(terms.model_copy(update=updates), retained_premium=premium)
            if Decimal(quote["total"]) <= budget:
                return at_budget(quote)

    if sum(line.quantity for line in terms.deliverables) <= 1:
        return None
    candidates = []
    for index, line in enumerate(terms.deliverables):
        lines = list(terms.deliverables)
        if line.quantity > 1:
            lines[index] = line.model_copy(update={"quantity": line.quantity - 1})
        else:
            lines.pop(index)
        quote = priced(terms.model_copy(update={"deliverables": lines}))
        if Decimal(quote["total"]) <= budget:
            candidates.append(quote)
    choice = max(candidates, key=lambda quote: Decimal(quote["total"]), default=None)
    return at_budget(choice) if choice else None
