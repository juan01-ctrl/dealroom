from decimal import ROUND_HALF_UP, Decimal

from pydantic import BaseModel

SCOPE_FIELDS = (
    "deliverables",
    "publication_date",
    "category",
    "content_language",
    "paid_usage_days",
    "usage_channel",
    "usage_territory",
    "exclusivity_days",
    "payment_days",
)


class ScopeChange(BaseModel):
    field: str
    before: str | int | list[dict] | None
    after: str | int | list[dict] | None


class Comparison(BaseModel):
    status: str
    first_amount: str | None
    current_amount: str | None
    delta: str | None
    ratio: str | None
    changes: list[ScopeChange]
    unknown_fields: list[str]


class OutcomeSummary(BaseModel):
    contracted_cash: str
    comparable_count: int
    excluded_count: int
    weighted_ratio: str | None


def decimal_text(value: Decimal) -> str:
    return f"{value.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):.2f}"


def scope_value(terms, field):
    value = terms.get(field)
    if field == "deliverables" and value:
        return sorted(value, key=lambda item: item["code"])
    return value


def compare_offer(baseline, current_terms, current_amount):
    first = baseline["amount"] if baseline else None
    initial = baseline["terms"] if baseline else {}
    changes, unknown = [], []
    if baseline:
        for field in SCOPE_FIELDS:
            before, after = scope_value(initial, field), scope_value(current_terms, field)
            if field in {"usage_channel", "usage_territory"}:
                before_days, after_days = (
                    initial.get("paid_usage_days"),
                    current_terms.get("paid_usage_days"),
                )
                if before_days == after_days == 0:
                    continue
                before = "not_applicable" if before_days == 0 else before
                after = "not_applicable" if after_days == 0 else after
            if before is None or after is None or before == [] or after == []:
                unknown.append(field)
            elif before != after:
                changes.append({"field": field, "before": before, "after": after})
    delta = ratio = None
    if current_terms.get("noncash_description"):
        status = "product_only"
    elif first is None or Decimal(first) <= 0:
        status = "missing_baseline"
    elif current_amount is None:
        status = "pending"
    else:
        initial_cash, final_cash = Decimal(first), Decimal(current_amount)
        delta = decimal_text(final_cash - initial_cash)
        ratio = decimal_text(final_cash / initial_cash)
        status = "changed_scope" if changes else "unknown_scope" if unknown else "comparable"
    return {
        "status": status,
        "first_amount": first,
        "current_amount": current_amount,
        "delta": delta,
        "ratio": ratio,
        "changes": changes,
        "unknown_fields": unknown,
    }


def summarize(comparisons):
    comparable = [part for part in comparisons if part["status"] == "comparable"]
    first_total = sum((Decimal(part["first_amount"]) for part in comparable), Decimal(0))
    final_total = sum((Decimal(part["current_amount"]) for part in comparable), Decimal(0))
    contracted = sum((Decimal(part["current_amount"] or "0") for part in comparisons), Decimal(0))
    return {
        "contracted_cash": decimal_text(contracted),
        "comparable_count": len(comparable),
        "excluded_count": len(comparisons) - len(comparable),
        "weighted_ratio": decimal_text(final_total / first_total) if first_total else None,
    }


def comparison_for_sheet(sheet):
    quote = sheet.get("quote")
    current_terms = quote["offer_terms"] if quote and quote.get("offer_terms") else sheet["terms"]
    return compare_offer(sheet.get("first_offer"), current_terms, quote["total"] if quote else None)
