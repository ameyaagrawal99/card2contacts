"""
researcher.py — Auto-research company and person using OpenAI web search.

Uses GPT-4o with web_search_preview tool to find:
  - 1-2 lines about what the company does
  - 1-2 lines about the person (role, background, notable facts)

Returns a formatted string ready to append to the contact's note field.
"""

import os
import logging
from dotenv import load_dotenv
load_dotenv()   # ensure .env is loaded even when imported before bot.py sets it up

logger = logging.getLogger(__name__)


def research_contact(name: str = None, company: str = None) -> str:
    """
    Search the web for brief info about the person and/or company.
    Returns a 2-4 line string, or empty string if nothing found.
    """
    if not name and not company:
        return ""

    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        logger.warning("OPENAI_API_KEY not set — skipping research.")
        return ""

    try:
        from openai import OpenAI
        client = OpenAI(api_key=api_key)

        # Build a focused prompt
        parts = []
        if company:
            parts.append(f"Company: {company}")
        if name:
            parts.append(f"Person: {name}")
        subject = " | ".join(parts)

        prompt = (
            f"Give me very brief background (1-2 sentences each) on:\n"
            f"{subject}\n\n"
            f"Format your response EXACTLY like this (skip a section if no info found):\n"
            f"Company: <what the company does in simple language>\n"
            f"Person: <who this person is, their role or background>\n\n"
            f"Keep it factual, simple, and under 30 words per section. "
            f"If you cannot find reliable info, write 'Not found' for that section."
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
            if line.lower().startswith("company:") and "not found" not in line.lower():
                lines.append(f"🏢 {line}")
            elif line.lower().startswith("person:") and "not found" not in line.lower():
                lines.append(f"👤 {line}")

        result = "\n".join(lines)
        if result:
            logger.info("Research completed for: %s", subject)
        return result

    except Exception as exc:
        logger.error("Research failed: %s", exc)
        return ""
