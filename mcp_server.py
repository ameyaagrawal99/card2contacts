"""
mcp_server.py — card2contacts MCP server

Exposes a single tool, `save_contact`, that:
  1. Optionally enriches the contact's note with web research
     (domain-disambiguated so the right company and person are found).
  2. Saves the contact to the user's Google Contacts via the People API.
  3. Returns a WhatsApp click-to-chat link (wa.me) with a pre-filled message.

Run (from the project root, with venv active):

    python3 mcp_server.py

Register in Claude Code (see README: "MCP setup").
"""

from __future__ import annotations

import logging
import os
import urllib.parse
from typing import Optional

from dotenv import load_dotenv
load_dotenv()

from mcp.server.fastmcp import FastMCP

from google_contacts import build_service, save_contact
from researcher import research_contact

logging.basicConfig(
    format="%(asctime)s  %(levelname)-8s  %(name)s — %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

YOUR_NAME            = os.environ.get("YOUR_NAME", "")
YOUR_NUMBER          = os.environ.get("YOUR_NUMBER", "")
DEFAULT_COUNTRY_CODE = os.environ.get("DEFAULT_COUNTRY_CODE", "91")

mcp = FastMCP("card2contacts")


def _normalise_phone(phone: str) -> str:
    """Return a wa.me-compatible phone number (digits only, with country code)."""
    digits = "".join(c for c in phone if c.isdigit())
    if digits.startswith("0"):
        digits = digits[1:]
    if len(digits) > 10:
        return digits
    return DEFAULT_COUNTRY_CODE + digits


def _first_name(full_name: str) -> str:
    return full_name.strip().split()[0] if full_name and full_name.strip() else ""


def _render_wa_message(template: str, name: str, company: str, name_format: str) -> str:
    their = _first_name(name) if name_format == "first" else (name or "").strip()
    msg = template
    msg = msg.replace("{their_name}", their)
    msg = msg.replace("{name}",       their)
    msg = msg.replace("{company}",    company or "")
    msg = msg.replace("{your_name}",  YOUR_NAME)
    msg = msg.replace("{my_name}",    YOUR_NAME)
    msg = msg.replace("{your_number}", YOUR_NUMBER)
    msg = msg.replace("{my_number}",   YOUR_NUMBER)
    return msg.strip()


def _wa_link(phone: str, message: str) -> str:
    clean = _normalise_phone(phone)
    encoded = urllib.parse.quote(message, safe="")
    return f"https://wa.me/{clean}?text={encoded}"


@mcp.tool()
def save_contact_to_google(
    name: str,
    phone: Optional[list[str]] = None,
    email: Optional[list[str]] = None,
    company: Optional[str] = None,
    title: Optional[str] = None,
    address: Optional[str] = None,
    website: Optional[str] = None,
    note: Optional[str] = None,
    wa_message: Optional[str] = None,
    wa_name_format: str = "first",
    research: bool = True,
) -> dict:
    """
    Save a business contact to the user's Google Contacts and return a
    click-to-chat WhatsApp link.

    Args:
        name:             Full name of the contact. REQUIRED.
        phone:            List of phone numbers (e.g. ["+91 9158715200"]).
                          Required if you want a WhatsApp link.
        email:            List of email addresses.
        company:          Organisation / company name.
        title:            Job title / designation.
        address:          Postal address (one string).
        website:          Company / personal website URL.
        note:             User's own note (e.g. "Met at TechConf April 2026").
                          Appended *above* web-research findings.
        wa_message:       WhatsApp message template. Supports placeholders
                          {their_name}, {company}, {your_name}, {your_number}.
                          If omitted, no WhatsApp link is returned.
        wa_name_format:   "first" (default) or "full" — controls {their_name}.
        research:         If True (default), run web research to enrich the
                          note. Uses email/website domain for disambiguation
                          so the RIGHT company is found (not a similarly-named
                          one) and cross-verifies the person works there.

    Returns:
        A dict with keys:
          saved            : bool
          contact_name     : str
          google_resource  : str   (Google People API resource name)
          final_note       : str   (user note + research, what was saved)
          whatsapp_link    : str or None
          whatsapp_message : str or None
    """
    phones = [p.strip() for p in (phone or []) if p and p.strip()]
    emails = [e.strip() for e in (email or []) if e and e.strip()]

    # Step 1 — web research (optional)
    research_text = ""
    if research and (name or company):
        try:
            research_text = research_contact(
                name=name,
                company=company,
                email=emails[0] if emails else None,
                website=website,
            )
        except Exception as exc:
            logger.exception("Research failed (continuing without): %s", exc)

    # Step 2 — combine user note + research
    note_parts = []
    if note and note.strip():
        note_parts.append(note.strip())
    if research_text:
        note_parts.append(research_text)
    final_note = "\n\n".join(note_parts) if note_parts else None

    # Step 3 — save to Google Contacts
    contact = {
        "name":    name,
        "company": company,
        "title":   title,
        "phone":   phones,
        "email":   emails,
        "address": address,
        "website": website,
        "note":    final_note,
    }

    service = build_service()
    result = save_contact(service, contact)
    resource_name = result.get("resourceName", "")

    # Step 4 — WhatsApp link (if requested and phone available)
    wa_link_str = None
    wa_msg_rendered = None
    if wa_message and phones:
        wa_msg_rendered = _render_wa_message(
            template=wa_message,
            name=name,
            company=company or "",
            name_format=wa_name_format,
        )
        wa_link_str = _wa_link(phones[0], wa_msg_rendered)

    return {
        "saved":            True,
        "contact_name":     name,
        "google_resource":  resource_name,
        "final_note":       final_note or "",
        "whatsapp_link":    wa_link_str,
        "whatsapp_message": wa_msg_rendered,
    }


if __name__ == "__main__":
    mcp.run()
