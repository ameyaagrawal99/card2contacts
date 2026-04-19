"""
researcher.py — Auto-research company and person using OpenAI web search.

Uses GPT-4o with web_search_preview tool to find:
  - 1-2 lines about what the company does (disambiguated via domain when provided)
  - 1-2 lines about the person (role, background, notable facts)
  - Cross-verifies the person actually works at the given company

Returns a formatted string ready to append to the contact's note field.
"""

import os
import logging
import re
from urllib.parse import urlparse
from dotenv import load_dotenv
load_dotenv()   # ensure .env is loaded even when imported before bot.py sets it up

logger = logging.getLogger(__name__)


_GENERIC_DOMAINS = {
    "gmail.com", "yahoo.com", "hotmail.com", "outlook.com", "icloud.com",
    "live.com", "me.com", "aol.com", "protonmail.com", "zoho.com",
    "ymail.com", "rediffmail.com", "msn.com", "googlemail.com",
    "mail.com", "inbox.com", "fastmail.com",
}


def _extract_domain(email: str = None, website: str = None) -> str | None:
    """Return a canonical company domain (e.g. 'acmecorp.com') from email or website.
    Returns None for generic providers (gmail, yahoo, etc.)."""
    if website:
        try:
            url = website if "://" in website else f"https://{website}"
            host = urlparse(url).hostname or ""
            host = host.lower().lstrip("www.")
            if host and host not in _GENERIC_DOMAINS:
                return host
        except Exception:
            pass
    if email and "@" in email:
        domain = email.split("@", 1)[1].strip().lower()
        if domain and domain not in _GENERIC_DOMAINS:
            return domain
    return None


def research_contact(
    name: str = None,
    company: str = None,
    email: str = None,
    website: str = None,
) -> str:
    """
    Search the web for brief info about the person and/or company.

    Uses the email/website domain to disambiguate between same-named companies
    and to cross-verify that the person actually works at that company.

    Returns a 2-4 line string, or empty string if nothing found.
    """
    if not name and not company:
        return ""

    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        logger.warning("OPENAI_API_KEY not set — skipping research.")
        return ""

    domain = _extract_domain(email=email, website=website)

    try:
        from openai import OpenAI
        client = OpenAI(api_key=api_key)

        # Build disambiguation context
        disambig_lines = []
        if domain:
            disambig_lines.append(
                f"The company's official domain is: {domain}. "
                f"Use this domain to identify the EXACT company (do not return info "
                f"for a different company that happens to share the name)."
            )
        else:
            disambig_lines.append(
                "No company domain is provided. If multiple well-known companies "
                "share this name, write 'Ambiguous — multiple companies share this "
                "name' instead of guessing."
            )

        # Subject block
        subject_parts = []
        if company:
            subject_parts.append(f"Company: {company}")
        if domain:
            subject_parts.append(f"Domain: {domain}")
        if name:
            subject_parts.append(f"Person: {name}")
        if website:
            subject_parts.append(f"Website: {website}")
        subject = "\n".join(subject_parts)

        prompt = (
            f"I need a brief background on this business contact.\n\n"
            f"{subject}\n\n"
            f"Disambiguation rules:\n"
            + "\n".join(f"- {l}" for l in disambig_lines)
            + "\n- For the person: only return info if you can verify they are "
              "associated with the specific company above (via LinkedIn, the "
              "company website, or a reliable source). If you find a different "
              "person with the same name, write 'Not verified'.\n"
              "- Do NOT fabricate. If uncertain, write 'Not found' or "
              "'Not verified'.\n\n"
            f"Format your response EXACTLY like this (skip a section if "
            f"no reliable info):\n"
            f"Company: <what the company does in simple language, under 30 words>\n"
            f"Person: <who this person is, their role or background, under 30 words>\n"
        )

        response = client.responses.create(
            model="gpt-4o",
            tools=[{"type": "web_search_preview"}],
            input=prompt,
        )

        raw = response.output_text.strip()

        # Parse and clean the response
        lines = []
        for line in raw.splitlines():
            line = line.strip()
            if not line:
                continue
            low = line.lower()
            skip_markers = ("not found", "not verified", "ambiguous")
            if low.startswith("company:") and not any(m in low for m in skip_markers):
                lines.append(f"🏢 {line}")
            elif low.startswith("person:") and not any(m in low for m in skip_markers):
                lines.append(f"👤 {line}")

        result = "\n".join(lines)
        if result:
            logger.info("Research completed for: %s (domain=%s)", name or company, domain)
        else:
            logger.info("Research returned no verified info for: %s", name or company)
        return result

    except Exception as exc:
        logger.error("Research failed: %s", exc)
        return ""
