"""
extractor.py — Business card data extraction

Two strategies (tried in order):
  1. OpenAI GPT-4o Vision  (best accuracy, needs OPENAI_API_KEY)
  2. Tesseract OCR + regex  (offline fallback, needs tesseract installed)

Each strategy returns a dict with keys:
  name, company, title, phone (list), email (list), address, website
"""

import os
import re
import io
import base64
import json
import logging
from typing import Optional

from PIL import Image

logger = logging.getLogger(__name__)

# ── Utility ───────────────────────────────────────────────────────────────────

def _image_to_base64(image_bytes: bytes) -> str:
    """Encode raw image bytes as a base64 data-URI for the OpenAI API."""
    img = Image.open(io.BytesIO(image_bytes))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()


# ── Strategy 1: GPT-4o Vision ─────────────────────────────────────────────────

_SYSTEM_PROMPT = """You are an expert at reading business cards.
Extract ALL contact information from the image and return it as JSON with exactly these keys
(use null for missing fields, arrays for multiple values):

{
  "name":    "Full Name",
  "company": "Company / Organisation",
  "title":   "Job title / designation",
  "phone":   ["number1", "number2"],
  "email":   ["email1@example.com"],
  "address": "Full postal address as one string",
  "website": "https://..."
}

IMPORTANT rules for "company":
- Look for the LARGEST or most prominent text on the card — this is usually the company/brand name.
- Look for logos, taglines, or bold branding text — extract the brand name.
- If company is not explicitly labelled, infer it from prominent design elements or branding.
- If there is an email like john@acmecorp.com and no other company info, use "acmecorp" as company.
- Never leave company null if ANY branding, logo text, or non-gmail/non-outlook email domain exists.

Return ONLY the JSON object, no markdown fences, no extra text."""


def _extract_via_openai(image_bytes: bytes) -> Optional[dict]:
    try:
        from openai import OpenAI  # lazy import — only needed if key is set
    except ImportError:
        logger.warning("openai package not installed; skipping GPT-4o strategy.")
        return None

    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        logger.info("OPENAI_API_KEY not set; skipping GPT-4o strategy.")
        return None

    client = OpenAI(api_key=api_key)
    b64 = _image_to_base64(image_bytes)

    try:
        response = client.chat.completions.create(
            model="gpt-4o",
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:image/png;base64,{b64}"},
                        }
                    ],
                },
            ],
            max_tokens=512,
            temperature=0,
        )
        raw = response.choices[0].message.content.strip()
        # Strip markdown fences if model adds them anyway
        raw = re.sub(r"^```[a-z]*\n?", "", raw)
        raw = re.sub(r"\n?```$", "", raw)
        contact = json.loads(raw)
        return _normalise(contact)
    except Exception as exc:
        logger.error("GPT-4o extraction failed: %s", exc)
        return None


# ── Strategy 2: Tesseract OCR + regex ────────────────────────────────────────

_EMAIL_RE  = re.compile(r"[\w.+-]+@[\w-]+\.[a-z]{2,}", re.I)
_PHONE_RE  = re.compile(
    r"""(?:(?:\+|00)\d{1,3}[\s\-]?)?          # country code
        (?:\(?\d{1,4}\)?[\s\-]?){1,3}          # area / trunk
        \d{3,4}[\s\-]?\d{3,4}                  # subscriber
    """,
    re.VERBOSE,
)
_URL_RE    = re.compile(r"(?:https?://)?(?:www\.)\S+\.\S+", re.I)


def _extract_via_tesseract(image_bytes: bytes) -> Optional[dict]:
    try:
        import pytesseract  # type: ignore
    except ImportError:
        logger.warning("pytesseract not installed; OCR fallback unavailable.")
        return None

    img = Image.open(io.BytesIO(image_bytes))
    try:
        text = pytesseract.image_to_string(img, config="--psm 6")
    except Exception as exc:
        logger.error("Tesseract OCR failed: %s", exc)
        return None

    return extract_contact_from_text(text)


# ── Text-based extraction (regex) ─────────────────────────────────────────────

def extract_contact_from_text(text: str) -> Optional[dict]:
    """Parse plain text for contact fields using heuristics."""
    if not text or not text.strip():
        return None

    lines  = [l.strip() for l in text.splitlines() if l.strip()]
    emails = _EMAIL_RE.findall(text)
    phones = _PHONE_RE.findall(text)
    urls   = _URL_RE.findall(text)

    # Best-guess: the longest non-email, non-phone, non-URL line ≈ name
    name = None
    for line in lines:
        if (not _EMAIL_RE.search(line)
                and not _PHONE_RE.search(line)
                and not _URL_RE.search(line)
                and len(line) > 3):
            name = line
            break

    contact = {
        "name":    name,
        "company": None,
        "title":   None,
        "phone":   phones if phones else None,
        "email":   emails if emails else None,
        "address": None,
        "website": urls[0] if urls else None,
    }

    if not any([emails, phones]):
        return None  # not a contact

    return _normalise(contact)


# ── Common email domains to ignore for company extraction ─────────────────────

_GENERIC_DOMAINS = {
    "gmail", "yahoo", "hotmail", "outlook", "icloud", "live", "me",
    "aol", "protonmail", "zoho", "ymail", "rediffmail", "msn",
    "googlemail", "mail", "inbox", "fastmail",
}


def _company_from_email(emails: list) -> Optional[str]:
    """
    Extract a company name from an email domain if it's not a generic provider.
    e.g. john@acmecorp.com → 'Acmecorp'
         jane@techstartup.io → 'Techstartup'
         bob@gmail.com → None
    """
    for email in emails:
        if "@" not in email:
            continue
        domain = email.split("@")[1].lower()
        # Remove TLD (.com, .in, .io, .co.in, etc.)
        base = domain.split(".")[0]
        if base not in _GENERIC_DOMAINS and len(base) > 2:
            # Capitalise nicely: acmecorp → Acmecorp
            return base.capitalize()
    return None


# ── Normalise output ──────────────────────────────────────────────────────────

def _normalise(contact: dict) -> dict:
    """Ensure phone/email are always lists; strip whitespace; fill company fallback."""
    for key in ("phone", "email"):
        val = contact.get(key)
        if val is None:
            contact[key] = []
        elif isinstance(val, str):
            contact[key] = [val.strip()] if val.strip() else []
        else:
            contact[key] = [v.strip() for v in val if v and v.strip()]

    for key in ("name", "company", "title", "address", "website"):
        val = contact.get(key)
        if val:
            contact[key] = str(val).strip() or None
        else:
            contact[key] = None

    # Company fallback: try to infer from email domain if still missing
    if not contact.get("company") and contact.get("email"):
        inferred = _company_from_email(contact["email"])
        if inferred:
            contact["company"] = inferred
            logger.info("Company inferred from email domain: %s", inferred)

    return contact


# ── Public API ────────────────────────────────────────────────────────────────

def extract_contact_from_image(image_bytes: bytes) -> Optional[dict]:
    """
    Try GPT-4o Vision first; fall back to Tesseract OCR.
    Returns a contact dict or None.
    """
    contact = _extract_via_openai(image_bytes)
    if contact:
        logger.info("Contact extracted via GPT-4o Vision.")
        return contact

    contact = _extract_via_tesseract(image_bytes)
    if contact:
        logger.info("Contact extracted via Tesseract OCR.")
        return contact

    logger.warning("Both extraction strategies failed.")
    return None
