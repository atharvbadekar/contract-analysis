from datetime import date, timedelta
import re
from typing import Optional
from dateutil import parser as date_parser


DATE_PATTERNS = [
    re.compile(r"\b\d{4}-\d{2}-\d{2}\b"),
    re.compile(r"\b(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},?\s+\d{4}\b", re.IGNORECASE),
    re.compile(r"\b\d{1,2}\s+(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{4}\b", re.IGNORECASE),
    re.compile(r"\b\d{1,2}/\d{1,2}/\d{2,4}\b"),
]

MONEY_PATTERN = re.compile(
    r"(?:USD|EUR|GBP|INR|CAD|AUD|\$|€|£|₹)\s?\d{1,3}(?:,\d{3})*(?:\.\d{1,2})?(?:\s?(?:million|billion|thousand|M|B|K))?",
    re.IGNORECASE,
)

PERCENT_PATTERN = re.compile(r"\b\d{1,3}(?:\.\d{1,2})?\s?%")

DURATION_PATTERN = re.compile(
    r"\b(\d+)\s+(business\s+days?|calendar\s+days?|days?|weeks?|months?|years?)\b",
    re.IGNORECASE,
)

EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
PHONE_RE = re.compile(r"\b(?:\+?\d{1,3}[\s.-]?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}\b")


def redact_pii_for_inference(text: str) -> str:
    """Optional client-requested redaction of personal emails/phone numbers before external inference."""
    text = EMAIL_RE.sub("[REDACTED_EMAIL]", text)
    text = PHONE_RE.sub("[REDACTED_PHONE]", text)
    return text


def parse_explicit_date(raw: Optional[str]) -> Optional[date]:
    if not raw or not isinstance(raw, str):
        return None
    cleaned = raw.strip()
    if not cleaned or len(cleaned) < 6:
        return None
    try:
        parsed = date_parser.parse(cleaned, fuzzy=True)
        # Guard against parsing single bare numbers as dates
        if not any(pat.search(cleaned) for pat in DATE_PATTERNS):
            return None
        return parsed.date()
    except (ValueError, OverflowError, TypeError):
        return None


def extract_deterministic_signals(text: str) -> dict[str, list[str]]:
    dates: list[str] = []
    for pat in DATE_PATTERNS:
        dates.extend(pat.findall(text))
    money = MONEY_PATTERN.findall(text)
    percentages = PERCENT_PATTERN.findall(text)
    durations = [" ".join(m) for m in DURATION_PATTERN.findall(text)]
    return {
        "dates": list(dict.fromkeys(dates))[:30],
        "monetary_amounts": list(dict.fromkeys(money))[:30],
        "percentages": list(dict.fromkeys(percentages))[:30],
        "durations": list(dict.fromkeys(durations))[:30],
    }


def validate_entity_deterministically(entity_type: str, entity_value: Optional[str], source_text: str) -> tuple[Optional[bool], Optional[str], Optional[str]]:
    """
    Returns (deterministic_valid, normalized_value, validation_notes).
    Returns None for deterministic_valid when entity_type is non-deterministic (e.g. party names).
    """
    if not entity_value:
        return None, None, None

    etype = entity_type.lower()
    if "date" in etype:
        d = parse_explicit_date(entity_value)
        if d:
            return True, d.isoformat(), "Parsed and validated as ISO calendar date."
        return False, None, "Could not parse a valid explicit calendar date."

    if etype in {"monetary_amounts", "amount", "fee", "liability_cap"}:
        matches = MONEY_PATTERN.findall(entity_value)
        if matches and any(m.lower().replace(" ", "") in source_text.lower().replace(" ", "") for m in matches):
            return True, matches[0], "Monetary amount verified in source text."
        return False, None, "Monetary value could not be deterministically matched in source text."

    if etype == "percentages":
        matches = PERCENT_PATTERN.findall(entity_value)
        if matches and matches[0].replace(" ", "") in source_text.replace(" ", ""):
            return True, matches[0], "Percentage verified in source text."
        return False, None, "Percentage not deterministically verified."

    if etype in {"notice_periods", "contract_duration"}:
        matches = DURATION_PATTERN.findall(entity_value)
        if matches:
            norm = f"{matches[0][0]} {matches[0][1].lower()}"
            return True, norm, "Duration/period syntax validated."
        return False, None, "No explicit numeric duration found."

    return None, None, None


def compute_relative_due_date(
    deadline_text: Optional[str],
    known_trigger_dates: dict[str, date],
) -> Optional[date]:
    """
    Deterministically compute calendar due_date ONLY when both the offset and trigger date are explicitly known.
    Never invents dates for unknown trigger events (e.g., 'within 30 days of invoice receipt').
    """
    if not deadline_text:
        return None
    m = DURATION_PATTERN.search(deadline_text)
    if not m:
        return None

    qty = int(m.group(1))
    unit = m.group(2).lower()
    low = deadline_text.lower()

    trigger_date: Optional[date] = None
    if any(k in low for k in ("effective date", "commencement", "execution")):
        trigger_date = known_trigger_dates.get("effective_date") or known_trigger_dates.get("execution_date")
    elif any(k in low for k in ("expir", "renewal")):
        trigger_date = known_trigger_dates.get("expiry_date")

    if not trigger_date:
        return None

    sign = -1 if any(k in low for k in ("before", "prior to")) else 1

    if "business day" in unit:
        # Step forward/backward skipping Sat/Sun
        cur = trigger_date
        steps = 0
        while steps < qty:
            cur += timedelta(days=sign)
            if cur.weekday() < 5:
                steps += 1
        return cur
    if "day" in unit:
        return trigger_date + timedelta(days=sign * qty)
    if "week" in unit:
        return trigger_date + timedelta(days=sign * qty * 7)
    if "month" in unit:
        return trigger_date + timedelta(days=sign * qty * 30)
    if "year" in unit:
        return trigger_date + timedelta(days=sign * qty * 365)
    return None
