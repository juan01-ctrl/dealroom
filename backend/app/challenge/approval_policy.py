import hashlib
import json
import re
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .terms import publication_date_supported

USD = re.compile(r"[0-9]{1,8}(?:\.[0-9]{1,2})?")


class DedicatedOffer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    publication_date: date
    content_language: Literal["es", "en"]
    category: Literal["consumer_electronics", "gaming_peripherals"]
    product: str = Field(min_length=1, max_length=80)
    amount: str = Field(pattern=r"^[0-9]{1,8}(?:\.[0-9]{1,2})?$")
    payment_days: int = Field(ge=0, le=365, strict=True)
    organic_only: Literal[True]
    no_exclusivity: Literal[True]


def fingerprint(value: dict) -> str:
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


def creator_fingerprint(creator: dict) -> str:
    # Version one retains the authority stamp used by offers already published before settings were editable.
    policy = dict(creator)
    if policy.get("policy_version", 1) == 1:
        policy.pop("policy_version", None)
    return fingerprint(policy)


def evaluate_policy(candidate: DedicatedOffer, creator: dict, today: date) -> list[str] | None:
    policy = creator["profile"]
    reserved = policy.get("active_deal")
    if (
        not publication_date_supported(candidate.publication_date, today)
        or candidate.category in policy["blocked_categories"]
        or (
            reserved
            and candidate.category == reserved["category"]
            and candidate.publication_date <= date.fromisoformat(reserved["end_date"])
        )
        or Decimal(candidate.amount) <= 0
    ):
        return None
    reasons = []
    if "youtube_dedicated_video" in policy["needs_approval"]:
        reasons.append("dedicated_video")
    if Decimal(candidate.amount) < Decimal(policy["rates"]["youtube_dedicated_video"][1]):
        reasons.append("below_floor")
    if (candidate.publication_date - today).days < policy.get("minimum_lead_days", 0):
        reasons.append("short_lead_time")
    if candidate.content_language not in policy["content_languages"]:
        reasons.append("content_language")
    if candidate.payment_days > policy["maximum_net_days"]:
        reasons.append("payment_terms")
    return reasons


def guidance_amount(instruction: str) -> str | None:
    match = re.fullmatch(
        r"(offer(?: them)?|ofrec[eé](?:les)?)\s+(?:usd\s+)?([0-9,.]+)[.!]?",
        instruction.strip().lower(),
    )
    if match:
        raw = match[2].removesuffix(".")
        if match[1].startswith("ofrec") and re.fullmatch(
            r"(?:[0-9]{1,3}(?:\.[0-9]{3})+(?:,[0-9]{1,2})?|[0-9]+,[0-9]{1,2})", raw
        ):
            raw = raw.replace(".", "").replace(",", ".")
        elif "," in raw:
            if not re.fullmatch(r"[0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]{1,2})?", raw):
                return None
            raw = raw.replace(",", "")
        if USD.fullmatch(raw) and Decimal(raw) > 0:
            return f"{Decimal(raw):.2f}"
    return None


def apply_guidance(candidate: DedicatedOffer, instruction: str) -> DedicatedOffer | None:
    amount = guidance_amount(instruction)
    return candidate.model_copy(update={"amount": amount}) if amount else None


def voice_intro(voice, language):
    if not voice:
        return ""
    if language == "es":
        text = "Esta es la propuesta:" if voice["tone"] == "direct" else "¡Gracias por la propuesta!"
    else:
        text = "Here’s the offer:" if voice["tone"] == "direct" else "Thanks for the details!"
    return text + (" ✨" if voice["emoji"] else "") + " "


def render_offer(candidate: DedicatedOffer, language: str, *, voice=None) -> str:
    amount = f"{Decimal(candidate.amount):,.2f}"
    prefix = voice_intro(voice, language)
    concise = voice and voice["length"] == "concise"
    if language == "es":
        content = "español" if candidate.content_language == "es" else "inglés"
        return (
            f"{prefix}Podemos ofrecer un video dedicado en YouTube en {content} para el "
            f"{candidate.publication_date} por USD {amount}, solo orgánico, sin exclusividad, "
            f"con pago neto a {candidate.payment_days} días."
            + ("" if concise else " ¿Les sirve esa propuesta?")
        )
    content = "Spanish" if candidate.content_language == "es" else "English"
    return (
        f"{prefix}We can offer one dedicated YouTube video in {content} on {candidate.publication_date} "
        f"for USD {amount}, organic use only, no exclusivity, and net {candidate.payment_days} payment."
        + ("" if concise else " Does that work for you?")
    )
