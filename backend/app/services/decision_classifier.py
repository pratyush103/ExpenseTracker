"""Calibrated expense category classifier powered by gemini-decision-2 (Decisions API v1beta).

Uses client.decisions.create(...) with mutually exclusive `choice` options over
a shared numbered batch prefix ($0.10 / 1M input tokens, 0 output tokens).
Exact user-learned merchant rules in 07_Categories_And_Rules always take top priority.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from app.models.schemas import CategoryRecord

_DECISION_INPUT_COST_PER_M = 0.10
_MIN_CONFIDENCE = 0.45
_MAX_QUESTIONS_PER_CALL = 40
_MISC_CATEGORY = "Misc / Uncategorized"

_NON_PROPAGATABLE_MERCHANTS = {
    "unknown merchant",
    "cash expense",
    "toll plaza",
    "credit card bill payment",
    "merchant",
    "upi",
    "bank",
    "transfer",
    "payment",
    "a/c",
    "account",
    "card",
}

_CATEGORY_RUBRICS: dict[str, str] = {
    "transport": (
        "Local transit, metro, suburban rail, IRCTC train tickets, bus, Uber/Ola/Rapido cabs, "
        "auto, FASTag, highway toll, parking, fuel/petrol/diesel, Paytm Travel, flights, "
        "airlines, RedBus, MakeMyTrip/Goibibo/Yatra/Cleartrip travel bookings."
    ),
    "dining": (
        "Restaurants, cafes, fast food, McDonald's, KFC, Taco Bell, Domino's, pizza, bakeries, "
        "sweets shops, caterers, catering, tea/coffee/chai, Zomato, Swiggy, canteens, snacks, meals."
    ),
    "groceries": (
        "Supermarkets, kirana, provision/general stores, Instant Retail, DMart, Blinkit, Zepto, "
        "BigBasket, Instamart, dairy, fruits/vegetables, pantry essentials, household groceries."
    ),
    "utilities": (
        "Electricity, water, gas, mobile/broadband recharge, Airtel, Jio, internet, rent, PPF, "
        "bank charges/fees, cloud/SaaS/software subscriptions (Google Cloud, Google Play, Netflix, "
        "Spotify, YouTube), insurance, taxes, government fees, BillDesk/BBPS bills."
    ),
    "shopping": (
        "Amazon, Flipkart, retail apparel, electronics, hardware, stationery, office supplies, "
        "books, furniture, equipment, general merchandise shopping."
    ),
    "health": (
        "Pharmacy, chemist, medicines, Apollo, MedPlus, medical stores, clinics, hospitals, "
        "doctors, diagnostics, pathology labs, dental/healthcare services."
    ),
    "lodging": (
        "Hotels, overnight stays, lodging, resorts, homestays, hostels, guest houses, inns, "
        "OYO, Airbnb, Marriott, Taj, Hyatt, Hilton, Radisson."
    ),
    "misc": (
        "Uncategorized items, ambiguous merchants, peer-to-peer transfers to private individuals "
        "(plain human names like 'Rahul Sharma' or personal UPI handles with no business context), "
        "or anything that does not clearly fit another category."
    ),
}


def normalize_merchant_key(merchant: str) -> str:
    """Collapse whitespace and lowercase a merchant string for exact matching/propagation."""
    return " ".join((merchant or "").strip().lower().split())


def is_propagatable_merchant(merchant: str) -> bool:
    """Return True only when a merchant name is specific enough for past+future rule propagation."""
    key = normalize_merchant_key(merchant)
    if len(key) < 3:
        return False
    if not any(ch.isalpha() for ch in key):
        return False
    if key.startswith(("your account ", "not u?")):
        return False
    if key in _NON_PROPAGATABLE_MERCHANTS:
        return False
    return True


def match_exact_merchant_rule(merchant: str, categories: list[CategoryRecord]) -> str | None:
    """Return category_name if merchant matches an exact user-learned rule in merchant_keywords."""
    key = normalize_merchant_key(merchant)
    if not key:
        return None
    for cat in categories:
        for kw in cat.merchant_keywords:
            if normalize_merchant_key(kw) == key:
                return cat.category_name
    return None


@dataclass
class ClassificationItem:
    key: str
    merchant: str
    amount_inr: float = 0.0
    context: str = ""


@dataclass
class ClassificationOutcome:
    categories: dict[str, str] = field(default_factory=dict)
    confidences: dict[str, float] = field(default_factory=dict)
    tokens_in: int = 0
    est_cost_usd: float = 0.0
    engine: str = "gemini-decision-2"


class CategoryClassifierProtocol(Protocol):
    def classify_batch(
        self,
        items: list[ClassificationItem],
        categories: list[CategoryRecord],
    ) -> ClassificationOutcome: ...


def _build_criteria_map(categories: list[CategoryRecord]) -> tuple[dict[str, str], dict[str, str]]:
    """Build mutually exclusive choice criteria keyed by category_id and reverse id->name map."""
    criteria: dict[str, str] = {}
    id_to_name: dict[str, str] = {}
    for cat in categories:
        cid = cat.category_id.strip()
        if not cid:
            continue
        id_to_name[cid] = cat.category_name
        base_rubric = _CATEGORY_RUBRICS.get(cid.lower())
        if base_rubric:
            criteria[cid] = base_rubric
        else:
            kws = ", ".join(cat.merchant_keywords[:20])
            criteria[cid] = (
                f"{cat.category_name}. Keywords/examples: {kws}."
                if kws
                else cat.category_name
            )
    if "misc" not in criteria:
        criteria["misc"] = _CATEGORY_RUBRICS["misc"]
        id_to_name["misc"] = _MISC_CATEGORY
    return criteria, id_to_name


class GeminiDecisionClassifier:
    """Production category classifier backed by google-genai client.decisions.create (v1beta)."""

    def __init__(
        self,
        api_key: str,
        model: str = "gemini-decision-2",
        min_confidence: float = _MIN_CONFIDENCE,
        client: Any | None = None,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.min_confidence = min_confidence
        self._client = client

    def _get_client(self) -> Any:
        if self._client is None:
            from google import genai

            self._client = genai.Client(
                api_key=self.api_key,
                http_options={"api_version": "v1beta"},
            )
        return self._client

    def classify_batch(
        self,
        items: list[ClassificationItem],
        categories: list[CategoryRecord],
    ) -> ClassificationOutcome:
        if not items:
            return ClassificationOutcome(engine=self.model)
        if self._client is None and not self.api_key:
            raise RuntimeError("GEMINI_API_KEY is not configured for gemini-decision-2.")

        client = self._get_client()
        criteria_map, id_to_name = _build_criteria_map(categories)
        misc_name = id_to_name.get("misc", _MISC_CATEGORY)

        out_categories: dict[str, str] = {}
        out_confidences: dict[str, float] = {}
        total_tokens_in = 0

        for start in range(0, len(items), _MAX_QUESTIONS_PER_CALL):
            chunk = items[start : start + _MAX_QUESTIONS_PER_CALL]
            input_lines = []
            questions: dict[str, dict[str, Any]] = {}

            for idx, item in enumerate(chunk, start=1):
                ctx = " ".join((item.context or "").strip().split())[:180]
                input_lines.append(
                    f"[#{idx}] Merchant: {item.merchant} | Amount: INR {item.amount_inr:.2f}"
                    + (f" | Context: {ctx}" if ctx else "")
                )
                questions[f"q{idx}"] = {
                    "type": "choice",
                    "instructions": (
                        f"Select the single best Indian business expense category for item [#{idx}] "
                        f"(Merchant: {item.merchant}, Amount: INR {item.amount_inr:.2f}). "
                        "Choose 'misc' if the merchant looks like a private individual's personal name "
                        "with no business clue."
                    ),
                    "criteria": criteria_map,
                }

            result = client.decisions.create(
                model=self.model,
                input="\n".join(input_lines),
                questions=questions,
            )

            answers = getattr(result, "answers", None) or {}
            for idx, item in enumerate(chunk, start=1):
                ans = answers.get(f"q{idx}")
                if ans is None:
                    out_categories[item.key] = misc_name
                    out_confidences[item.key] = 0.0
                    continue
                choice = getattr(ans, "choice", None)
                if choice is None and isinstance(ans, dict):
                    choice = ans.get("choice")
                conf_raw = getattr(ans, "confidence", None)
                if conf_raw is None and isinstance(ans, dict):
                    conf_raw = ans.get("confidence", 0.0)
                confidence = float(conf_raw or 0.0)
                out_confidences[item.key] = round(confidence, 4)
                if choice and choice in id_to_name and confidence >= self.min_confidence:
                    out_categories[item.key] = id_to_name[choice]
                else:
                    out_categories[item.key] = misc_name

            usage = getattr(result, "usage", None)
            if usage is not None:
                tokens = getattr(usage, "total_input_tokens", None) or getattr(
                    usage, "input_tokens", 0
                )
                total_tokens_in += int(tokens or 0)

        cost = round((total_tokens_in / 1_000_000) * _DECISION_INPUT_COST_PER_M, 6)
        return ClassificationOutcome(
            categories=out_categories,
            confidences=out_confidences,
            tokens_in=total_tokens_in,
            est_cost_usd=cost,
            engine=self.model,
        )
