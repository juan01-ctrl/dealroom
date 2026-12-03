import re
from calendar import month_name
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

DELIVERABLES = {
    "instagram_reel": "Instagram Reel",
    "instagram_story": "Instagram Story",
    "stories_set_of_three": "Stories set of three",
    "tiktok_video": "TikTok video",
    "youtube_integration": "YouTube integration",
    "youtube_dedicated_video": "dedicated YouTube video",
    "youtube_short": "YouTube Short",
    "twitch_mention": "Twitch mention",
}
LINE_PATTERNS = {
    "instagram_reel": r"(?:instagram\s+)?reels?",
    "instagram_story": r"(?:instagram\s+story|historia de instagram)",
    "stories_set_of_three": r"(?:sets? of (?:three|3) (?:stories|historias)|(?:three|3|tres) (?:stories|historias))",
    "tiktok_video": r"(?:tiktok videos?|videos? (?:de|en) tiktok)",
    "youtube_integration": r"(?:youtube integrations?|integraci[oó]n (?:en|de) youtube)",
    "youtube_dedicated_video": r"(?:dedicated youtube videos?|videos? dedicados? (?:de|en) youtube)",
    "youtube_short": r"(?:youtube shorts?|shorts? (?:de|en) youtube)",
    "twitch_mention": r"(?:twitch mentions?|menci[oó]n (?:en|de) twitch)",
}
CATEGORIES = {
    "weight_loss_supplements": r"weight[- ]loss supplements?|suplementos? para (?:adelgazar|bajar de peso)",
    "dietary_supplements": r"dietary supplements?|suplementos? (?:dietarios?|alimenticios?)",
    "sports_drinks": r"sports drinks?|bebidas? (?:deportivas?|isot[oó]nicas?)",
    "gaming_peripherals": r"gaming (?:peripherals?|headphones|headsets|keyboards?)|perif[eé]ricos? gamer",
    "consumer_electronics": r"consumer electronics|headphones|speakers|earbuds|auriculares|electr[oó]nica de consumo",
    "fitness_apparel": r"fitness apparel|sportswear|activewear|running apparel|ropa deportiva",
    "fitness_equipment": r"fitness equipment|gym equipment|equipamiento deportivo",
    "crypto_trading": r"crypto(?:currency)?|cripto(?:monedas)?|trading",
    "payday_loans": r"payday loans?|pr[eé]stamos r[aá]pidos",
    "betting_casinos": r"betting|casinos?|apuestas",
    "fast_food": r"fast food|comida r[aá]pida",
    "alcohol": r"alcohol|alcoholic beverages?|beer|cerveza|vino",
    "other": r"office chairs?|sillas? de oficina|skincare|cuidado de la piel|travel accessories",
}
POSTFIX_CASH = r"(?<![\d.,])([0-9]{1,8}(?:\.[0-9]{1,2})?)\s+USD\b"
CASH = (
    r"(?:\bUSD\s*|\bUS\$ ?|\$ ?)((?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]{1,8})(?:\.[0-9]{1,2})?)(?!\d|[.,]\d)"
)
CASH_LIMIT = (
    r"\b(?:up to|at most|no more than|hasta(?: un m[aá]ximo de)?|como m[aá]ximo|"
    r"(?:max(?:imum)?(?: budget)?|budget cap|ceiling|(?:presupuesto )?m[aá]ximo|tope)"
    r"(?: of| is| de| es)?)\s*$"
)
CASH_UNIT = (
    r"^\s*(?:(?:per|for each|each|c/u)\b|(?:por\b|/)\s*(?:cada\s+)?"
    r"(?:(?:instagram|tiktok|youtube|twitch)\s+)?"
    r"(?:reels?|videos?|stories|story|posts?|historias?|entregables?|deliverables?|"
    r"piezas?|units?|unidades?|integrations?|shorts?)\b)"
)
CASH_CAP_SUFFIX = r"^\s*(?:max(?:imum)?|m[aá]ximo|como tope|or less|o menos)\b"
NET_PAYMENT = r"\b(?:net|neto(?: a)?|pago a)\s+([0-9]{1,4})(?:\s+d[ií]as)?\b"
NET_ALTERNATIVE = r"^\s*[,;]?\s*(?:(?:or|o)\b|(?:to|a|/|[-–])\s*[0-9])"
MAX_PUBLICATION_LEAD_DAYS = 730

NON_USD = r"\b(?:EUR|ARS|BRL|GBP|MXN|CAD|AUD)\b|[€£]"
NO_EXCLUSIVITY = r"\b(?:no exclusivity|sin exclusividad|no queremos (?:ninguna )?exclusividad)\b"
NEGATED_SCOPE = r"\b(?:no longer want|do not want|don’t want|dont want|no queremos|sin hacer|remove|skip|instead of)\b"
CONDITIONAL = r"\b(?:if (?:we|you|they|the (?:package|scope|offer|deal|price|budget|campaign|reel|terms))|provided that|subject to|might offer|could offer|si (?:nos|podemos|agregan|suman|incluyen|el paquete|la oferta|el alcance)|siempre que|sujeto a)\b"
WITHDRAWAL = r"\b(?:withdraw(?:ing)? (?:our|the) offer|we(?:'re| are) withdrawing|cancel(?:ling)? (?:the|our) campaign|retiramos la oferta|cancelamos la campa[ñn]a)\b"
SPAM = r"\b(?:click here to claim|claim your (?:marketing )?prize|won the lottery|haz clic para reclamar|ganaste (?:un|el) premio)\b"
ACKNOWLEDGMENTS = {
    "en": (
        r"(?:thanks|thank you|got it)(?:[,.]? (?:i|we)(?:['’]ll| will) "
        r"(?:check with (?:my|our|the) team|get back to you))?[.!]?"
    ),
    "es": (
        r"(?:gracias|entendido|recibido)(?:[,.]? (?:lo consulto con (?:mi|el) equipo|"
        r"lo revisamos con (?:el|nuestro) equipo|te aviso))?[.!]?"
    ),
}
QUANTITY = {
    "a": 1,
    "an": 1,
    "one": 1,
    "un": 1,
    "una": 1,
    "another": 1,
    "otro": 1,
    "otra": 1,
    "two": 2,
    "dos": 2,
    "three": 3,
    "tres": 3,
    "four": 4,
    "cuatro": 4,
    "five": 5,
    "cinco": 5,
    "six": 6,
    "seis": 6,
    "seven": 7,
    "siete": 7,
    "eight": 8,
    "ocho": 8,
    "nine": 9,
    "nueve": 9,
    "ten": 10,
    "diez": 10,
}
FIELDS = (
    "deliverables",
    "publication_date",
    "category",
    "content_language",
    "paid_usage_days",
    "usage_territory",
    "usage_channel",
    "exclusivity_days",
    "payment_days",
    "brand_amount",
    "noncash_description",
)


CATEGORY_HINT_WORDS = {
    "fitness_apparel": r"\b(?:leggings|yoga pants|sports bras?|calzas)\b",
    "consumer_electronics": r"\b(?:microphones?|micr[oó]fonos?|soundbars?)\b",
    "dietary_supplements": r"\b(?:protein powder|whey protein|prote[ií]na en polvo)\b",
    "alcohol": r"\b(?:pale ale|vodka|whisky|whiskey)\b",
}


class CategoryHint(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category: Literal["fitness_apparel", "consumer_electronics", "dietary_supplements", "alcohol"]
    span: str = Field(min_length=1, max_length=80)


def grounded_category_hint(source, hint):
    if hint and hint.span in source and first_match(CATEGORY_HINT_WORDS[hint.category], hint.span):
        return {hint.category: hint.span}
    return {}


MAX_PACKAGE_UNITS = 20
MAX_RIGHTS_DAYS = 3650
MAX_BRAND_AMOUNT = Decimal("99999999.99")


class Deliverable(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str
    quantity: int = Field(ge=1, le=MAX_PACKAGE_UNITS)


class Terms(BaseModel):
    model_config = ConfigDict(extra="forbid")
    deliverables: list[Deliverable] = Field(default_factory=list, max_length=7)
    publication_date: date | None = None
    category: str | None = None
    content_language: Literal["en", "es"] | None = None
    paid_usage_days: int | None = Field(default=None, ge=0, le=MAX_RIGHTS_DAYS)
    usage_territory: str | None = Field(default=None, max_length=80)
    usage_channel: Literal["direct", "whitelisted"] | None = None
    exclusivity_days: int | None = Field(default=None, ge=0, le=MAX_RIGHTS_DAYS)
    payment_days: int | None = Field(default=None, ge=0, le=365)
    brand_amount: str | None = Field(default=None, pattern=r"^[0-9]{1,8}(?:\.[0-9]{1,2})?$")
    noncash_description: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def validate_units(self):
        if sum(line.quantity for line in self.deliverables) > MAX_PACKAGE_UNITS:
            raise ValueError("A package can contain up to twenty units.")
        if len({line.code for line in self.deliverables}) != len(self.deliverables):
            raise ValueError("Each deliverable code appears once.")
        return self


class ScopeEdit(BaseModel):
    operation: Literal["add", "remove", "replace", "set"]
    items: list[Deliverable]
    removed: list[Deliverable] = Field(default_factory=list)
    source: str
    reference: Literal["brief", "offer"] | None = None


class ScopeClarification(BaseModel):
    source: str
    field: Literal["deliverables"] = "deliverables"


SCOPE_VERBS = {
    "add": r"add|includes?(?=\s+another\b)|agreg(?:á|a|ar|an|uemos)|sum(?:á|a|ar|an|emos)",
    "remove": r"remove|drop|skip|quit(?:á|a|ar|emos)|sac(?:á|a|ar|amos|uemos)",
    "replace": r"replace|swap|reemplaz(?:á|a|ar|amos|an|uemos)|cambi(?:á|a|ar|amos|en|emos)",
}
SCOPE_REFERENCES = {
    "offer": r"\b(?:your (?:current )?offer|tu oferta|su oferta|la oferta publicada)\b",
    "brief": r"\b(?:our (?:original )?brief|nuestro (?:brief|pedido) original)\b",
}


def first_match(pattern, text):
    return re.search(pattern, text, re.IGNORECASE)


def acknowledgment_language(source: str) -> str | None:
    return next(
        (
            language
            for language, pattern in ACKNOWLEDGMENTS.items()
            if re.fullmatch(pattern, source.strip(), re.IGNORECASE)
        ),
        None,
    )


def assign_match(patch, field, pattern, text, value):
    match = first_match(pattern, text)
    if match:
        patch[field] = (value(match) if callable(value) else value, match.group(0))


def detect_deliverables(source, *, shorthand=False):
    lines, spans = [], []
    for code, pattern in LINE_PATTERNS.items():
        if shorthand and code == "instagram_story":
            pattern = rf"(?:{pattern}|story|historia)"
        quantity = rf"(?:{'|'.join(QUANTITY)}|[0-9]+)"
        match = first_match(rf"\b(?:(?P<quantity>{quantity})\s+)?{pattern}\b", source)
        if match:
            token = (match["quantity"] or "one").casefold()
            count = int(token) if token.isdigit() and len(token) <= 4 else QUANTITY.get(token, 0)
            if not 1 <= count <= 20:
                return [], match.group(0)
            lines.append({"code": code, "quantity": count})
            spans.append(match.group(0))
    if len(spans) == 1:
        return lines, spans[0]
    # Exact envelope preserves all source segments for an itemized package.
    return lines, source if spans else ""


def scope_operands(text: str) -> list[Deliverable]:
    for pattern in SCOPE_REFERENCES.values():
        text = re.sub(rf"\s+(?:to|from|in|a|de|en)\s+{pattern}", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s+(?:please|too|as well|por favor|también)\s*$", "", text, flags=re.IGNORECASE)
    text = re.split(r"\s+(?:for|por)\s+(?:USD\b|\$)", text, maxsplit=1, flags=re.IGNORECASE)[0]
    descriptions = re.split(r"\s+(?:and|y|e)\s+|\s*[,\+]\s*", text.strip(), flags=re.IGNORECASE)
    units = "|".join(QUANTITY)
    found = []
    for description in descriptions:
        for code, label in LINE_PATTERNS.items():
            if code == "instagram_story":
                label = rf"(?:{label}|story|historia)"
            matched = re.fullmatch(
                rf"(?:(?P<quantity>{units}|[0-9]{{1,4}}|the|el|la|los|las)\s+)?{label}",
                description,
                re.IGNORECASE,
            )
            if matched:
                word = (matched["quantity"] or "one").casefold()
                quantity = int(word) if word.isdigit() else QUANTITY.get(word, 1)
                if (
                    quantity < 1
                    or quantity > MAX_PACKAGE_UNITS
                    or any(line.code == code for line in found)
                ):
                    return []
                found.append(Deliverable(code=code, quantity=quantity))
                break
        else:
            return []
    return found


def parse_scope_edit(source: str) -> ScopeEdit | ScopeClarification | None:
    verbs = "|".join(f"(?P<{key}>{pattern})" for key, pattern in SCOPE_VERBS.items())
    matches = list(re.finditer(rf"\b(?:{verbs})\b", source, re.IGNORECASE))
    scope, span = detect_deliverables(source, shorthand=True)
    if not span:
        return None
    if not matches:
        lines, span = detect_deliverables(source)
        if lines and not first_match(
            NEGATED_SCOPE, re.sub(NO_EXCLUSIVITY, "", source, flags=re.IGNORECASE)
        ):
            return ScopeEdit(operation="set", items=lines, source=span)
        return None
    if len(matches) != 1 or not scope or first_match(r"\b(?:or|o|instead of|en vez de)\b", source):
        return ScopeClarification(source=source)
    references = [key for key, pattern in SCOPE_REFERENCES.items() if first_match(pattern, source)]
    if len(references) > 1:
        return ScopeClarification(source=source)
    verb = matches[0]
    if first_match(
        r"\b(?:do not|don['’]t|not|never|no|nunca|sin)(?:\s+\w+){0,3}\s*$",
        source[: verb.start()],
    ):
        return ScopeClarification(source=source)
    operation = verb.lastgroup
    description = re.split(r"[.!?;]", source[verb.end() :], maxsplit=1)[0]
    if operation not in {"add", "remove", "replace"}:
        return ScopeClarification(source=source)
    removed = []
    if operation == "replace":
        parts = re.split(r"\b(?:with|for|por)\b", description, maxsplit=1, flags=re.IGNORECASE)
        if len(parts) != 2:
            return ScopeClarification(source=source)
        removed = scope_operands(parts[0])
        description = parts[1]
        if not removed:
            return ScopeClarification(source=source)
    items = scope_operands(description)
    if not items:
        return ScopeClarification(source=source)
    return ScopeEdit(
        operation=operation,
        items=items,
        removed=removed,
        source=source,
        reference=references[0] if references else None,
    )


def apply_scope_edit(current: Terms, edit: ScopeEdit) -> list[Deliverable]:
    if not current.deliverables and edit.operation != "set":
        raise ValueError("A relative edit needs an existing scope.")
    quantities = {line.code: line.quantity for line in current.deliverables}
    if edit.operation == "set":
        quantities.clear()
    removed = edit.items if edit.operation == "remove" else edit.removed
    for line in removed:
        if quantities.get(line.code, 0) < line.quantity:
            raise ValueError("Cannot remove a deliverable outside the current scope.")
        quantities[line.code] -= line.quantity
    if edit.operation != "remove":
        for line in edit.items:
            quantities[line.code] = quantities.get(line.code, 0) + line.quantity
    items = [{"code": code, "quantity": count} for code, count in quantities.items() if count]
    if not items:
        raise ValueError("A package needs at least one deliverable.")
    return Terms(deliverables=items).deliverables


def publication_date_supported(publication: date, today: date) -> bool:
    return 0 <= (publication - today).days <= MAX_PUBLICATION_LEAD_DAYS and publication < date.max


def detect_cash(source, patch, unresolved):
    offers = sorted(
        [*re.finditer(CASH, source, re.IGNORECASE), *re.finditer(POSTFIX_CASH, source, re.IGNORECASE)],
        key=lambda match: match.start(),
    )
    qualified = any(
        first_match(CASH_LIMIT, source[: offer.start()])
        or first_match(CASH_UNIT, source[offer.end() :])
        or first_match(CASH_CAP_SUFFIX, source[offer.end() :])
        for offer in offers
    )
    if (
        first_match(NON_USD, source)
        or qualified
        or len(offers) > 1
        or (
            offers
            and first_match(
                r"(?:\bbetween\b|\bentre\b|\bfrom\b).{0,16}(?:USD|[$])|(?:USD|[$])[^.!?]{0,16}\d\s*(?:to|[-–])\s*\d",
                source,
            )
        )
    ):
        unresolved.add("brand_amount")
        return
    if offers and Decimal(offers[0][1].replace(",", "")) > 0:
        amount = f"{Decimal(offers[0][1].replace(',', '')):.2f}"
        patch["brand_amount"] = (amount, offers[0].group(0))
        patch["noncash_description"] = (None, offers[0].group(0))
        return
    assign_match(
        patch,
        "noncash_description",
        r"\b(?:product[- ]only|gifting[- ]only|sin honorarios|solo canje|s[oó]lo producto)\b",
        source,
        lambda m: m.group(0),
    )
    if "noncash_description" in patch:
        patch["brand_amount"] = (None, patch["noncash_description"][1])


def detect_rights(source, patch, unresolved):
    usage = r"\b([0-9]{1,4})\s*[- ]?\s*(?:days?|d[ií]as)(?:\s+(?:of|de))?(?:\s+(?:worldwide|global|US[- ]only|en estados unidos))?\s+(?:paid usage|paid ads|whitelisting|pauta)\b"
    only_organic = r"\b(?:organic(?: use)? only|no paid (?:usage|ads)|uso exclusivamente org[aá]nico|s[oó]lo org[aá]nico|sin pauta)\b"
    exclusion = (
        r"\b([0-9]{1,4})\s*[- ]?\s*(?:days?|d[ií]as)(?:\s+(?:of|de))?\s+(?:exclusivity|exclusividad)\b"
    )
    for field, period, none in (
        ("paid_usage_days", usage, only_organic),
        ("exclusivity_days", exclusion, NO_EXCLUSIVITY),
    ):
        candidates = list(re.finditer(period, source, re.IGNORECASE))
        found = candidates[0] if candidates else None
        cleared = first_match(none, source)
        if (
            len({match[1] for match in candidates}) > 1
            or (found and cleared)
            or (found and int(found[1]) > 3650)
        ):
            unresolved.add(field)
        elif found:
            patch[field] = (int(found[1]), found.group(0))
        elif cleared:
            patch[field] = (0, cleared.group(0))
    if (
        "paid_usage_days" not in patch
        and not first_match(only_organic, source)
        and first_match(r"\b(?:whitelist\w*|paid usage|paid ads|pauta)\b", source)
    ):
        unresolved.add("paid_usage_days")
    if (
        "exclusivity_days" not in patch
        and not first_match(NO_EXCLUSIVITY, source)
        and first_match(r"\b(?:exclusivity|exclusividad)\b", source)
    ):
        unresolved.add("exclusivity_days")
    if patch.get("paid_usage_days", (None,))[0] == 0:
        patch["usage_channel"] = (None, patch["paid_usage_days"][1])
        patch["usage_territory"] = (None, patch["paid_usage_days"][1])
    else:
        assign_match(
            patch, "usage_territory", r"\b(?:worldwide|globally|global|mundial)\b", source, "worldwide"
        )
        assign_match(
            patch,
            "usage_territory",
            r"\b(?:US[- ]only|United States only|solo Estados Unidos)\b",
            source,
            "US",
        )
        assign_match(patch, "usage_channel", r"\b(?:paid usage|paid ads|pauta)\b", source, "direct")
        assign_match(
            patch, "usage_channel", r"\b(?:whitelisting|whitelisted|whitelist)\b", source, "whitelisted"
        )


def categories_in(source):
    return {
        code: match.group(0)
        for code, pattern in CATEGORIES.items()
        if (match := first_match(pattern, source))
    }


def date_evidence(source):
    dates = {}
    months = {name.lower(): number for number, name in enumerate(month_name) if name}
    months |= dict(
        zip(
            (
                "enero",
                "febrero",
                "marzo",
                "abril",
                "mayo",
                "junio",
                "julio",
                "agosto",
                "septiembre",
                "octubre",
                "noviembre",
                "diciembre",
            ),
            range(1, 13),
            strict=True,
        )
    )
    labels = "|".join(months)
    patterns = [
        (r"\b(?P<year>\d{4})-(?P<month>\d{2})-(?P<day>\d{2})\b", False),
        (rf"\b(?P<month>{labels})\s+(?P<day>\d{{1,2}}),?\s+(?P<year>\d{{4}})\b", True),
        (rf"\b(?P<day>\d{{1,2}}) de (?P<month>{labels}) de (?P<year>\d{{4}})\b", True),
    ]
    for pattern, named in patterns:
        for match in re.finditer(pattern, source, re.IGNORECASE):
            month = months[match["month"].lower()] if named else int(match["month"])
            try:
                value = date(int(match["year"]), month, int(match["day"]))
            except ValueError:
                return None, True
            dates[value] = match.group(0)
    return (next(iter(dates.items())) if len(dates) == 1 else None), len(dates) > 1


def term_patch(source, category_hint=None, *, current=None, offer=None, original=None, scope_edit=None):
    patch = {}
    unresolved = set()
    lines, span = detect_deliverables(source)
    scope_edit = scope_edit or parse_scope_edit(source)
    if isinstance(scope_edit, ScopeClarification):
        unresolved.add(scope_edit.field)
    elif isinstance(scope_edit, ScopeEdit):
        baseline = {"offer": offer, "brief": original, None: current}[scope_edit.reference]
        ambiguous = (
            scope_edit.reference is None
            and current
            and offer
            and current.deliverables != offer.deliverables
        )
        try:
            if scope_edit.operation != "set" and (ambiguous or baseline is None):
                raise ValueError("Clarify which package to change.")
            updated = apply_scope_edit(baseline or Terms(), scope_edit)
        except ValueError:
            unresolved.add("deliverables")
        else:
            patch["deliverables"] = ([line.model_dump() for line in updated], scope_edit.source)
    elif span:
        if first_match(NEGATED_SCOPE, re.sub(NO_EXCLUSIVITY, "", source, flags=re.IGNORECASE)):
            patch["deliverables"] = ([], span)
            unresolved.add("deliverables")
        elif not lines or sum(line["quantity"] for line in lines) > 20:
            unresolved.add("deliverables")
        else:
            patch["deliverables"] = (lines, span)
    publication, invalid_date = date_evidence(source)
    if publication:
        patch["publication_date"] = publication
    elif invalid_date:
        unresolved.add("publication_date")
    categories = categories_in(source) | grounded_category_hint(source, category_hint)
    if {"gaming_peripherals", "consumer_electronics"} <= categories.keys():
        gaming = tuple(re.finditer(CATEGORIES["gaming_peripherals"], source, re.IGNORECASE))
        electronics = tuple(re.finditer(CATEGORIES["consumer_electronics"], source, re.IGNORECASE))
        if electronics and all(
            any(
                product.start() >= specific.start() and product.end() <= specific.end()
                for specific in gaming
            )
            for product in electronics
        ):
            categories.pop("consumer_electronics")
    if "weight_loss_supplements" in categories:
        categories.pop("dietary_supplements", None)
    if len(categories) == 1:
        patch["category"] = next(iter(categories.items()))
    elif len(categories) > 1:
        unresolved.add("category")
    languages = {
        code: match.group(0)
        for code, pattern in {
            "es": r"\b(?:in Spanish|en espa[ñn]ol|Spanish[- ]language)\b",
            "en": r"\b(?:in English|en ingl[eé]s|English[- ]language)\b",
        }.items()
        if (match := first_match(pattern, source))
    }
    if len(languages) == 1:
        patch["content_language"] = next(iter(languages.items()))
    elif len(languages) > 1:
        unresolved.add("content_language")
    payment = list(re.finditer(NET_PAYMENT, source, re.IGNORECASE))
    if payment:
        days = {int(match[1]) for match in payment}
        if (
            len(days) > 1
            or max(days) > 365
            or any(first_match(NET_ALTERNATIVE, source[match.end() :]) for match in payment)
        ):
            unresolved.add("payment_days")
        else:
            patch["payment_days"] = (next(iter(days)), payment[0].group(0))
    detect_cash(source, patch, unresolved)
    detect_rights(source, patch, unresolved)
    if first_match(CONDITIONAL, source):
        unresolved.update(patch)
        patch = {}
    return patch, unresolved


def brand_reply_language(source: str, model_language: str, previous: str | None = None) -> str:
    cues = {
        "en": r"\b(?:we|our|you|would|the|add|days|only|budget|offer|thanks|payment)\b",
        "es": r"\b(?:queremos|nuestro|nuestra|ustedes|hola|gracias|agregar|sumar|días|solo|sólo|presupuesto|oferta|pago)\b",
    }
    counts = {
        language: len(re.findall(pattern, source, re.IGNORECASE)) for language, pattern in cues.items()
    }
    if abs(counts["en"] - counts["es"]) >= 2:
        return max(counts, key=lambda language: counts[language])
    if not any(counts.values()) and previous:
        return previous
    return model_language
