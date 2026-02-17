"""
google_contacts.py — Google People API integration

Handles OAuth 2.0 flow (first run opens a browser) and saves contacts.

Scopes required:
  https://www.googleapis.com/auth/contacts

Setup:
  1. Go to https://console.cloud.google.com/
  2. Create a project → Enable "People API"
  3. Create OAuth 2.0 credentials (Desktop app)
  4. Download as credentials.json → place in this directory
"""

import os
import json
import logging
from typing import Optional

from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request
from googleapiclient.discovery import build as google_build

logger = logging.getLogger(__name__)

SCOPES = ["https://www.googleapis.com/auth/contacts"]
CREDS_FILE  = os.path.join(os.path.dirname(__file__), "credentials.json")
TOKEN_FILE  = os.path.join(os.path.dirname(__file__), "token.json")


# ── OAuth / service construction ──────────────────────────────────────────────

def build_service():
    """
    Return an authorised Google People API service object.
    On first run this opens a browser for the OAuth consent screen.
    Subsequent runs use the cached token.json.
    """
    creds: Optional[Credentials] = None

    if os.path.exists(TOKEN_FILE):
        creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not os.path.exists(CREDS_FILE):
                raise FileNotFoundError(
                    "credentials.json not found.\n"
                    "Download it from Google Cloud Console → APIs & Services → Credentials\n"
                    "and place it in the card2contacts directory."
                )
            flow = InstalledAppFlow.from_client_secrets_file(CREDS_FILE, SCOPES)
            creds = flow.run_local_server(port=0)

        with open(TOKEN_FILE, "w") as fh:
            fh.write(creds.to_json())
        logger.info("OAuth token saved to %s", TOKEN_FILE)

    return google_build("people", "v1", credentials=creds)


# ── Contact builder ───────────────────────────────────────────────────────────

def _build_person_body(contact: dict) -> dict:
    """Convert our flat contact dict into a Google People API person resource."""
    body: dict = {}

    # Name
    if contact.get("name"):
        # Try to split into given / family
        parts = contact["name"].strip().split(None, 1)
        given  = parts[0] if parts else ""
        family = parts[1] if len(parts) > 1 else ""
        body["names"] = [
            {
                "givenName":  given,
                "familyName": family,
                "displayName": contact["name"],
            }
        ]

    # Organisation
    org: dict = {}
    if contact.get("company"):
        org["name"] = contact["company"]
    if contact.get("title"):
        org["title"] = contact["title"]
    if org:
        body["organizations"] = [org]

    # Phone numbers
    phones = contact.get("phone") or []
    if phones:
        body["phoneNumbers"] = [
            {"value": p, "type": "work"} for p in phones
        ]

    # Email addresses
    emails = contact.get("email") or []
    if emails:
        body["emailAddresses"] = [
            {"value": e, "type": "work"} for e in emails
        ]

    # Address
    if contact.get("address"):
        body["addresses"] = [
            {"formattedValue": contact["address"], "type": "work"}
        ]

    # Website / URL
    if contact.get("website"):
        body["urls"] = [
            {"value": contact["website"], "type": "work"}
        ]

    # Notes — saved to the dedicated biographies field in Google Contacts
    if contact.get("note"):
        body["biographies"] = [
            {"value": contact["note"], "contentType": "TEXT_PLAIN"}
        ]

    return body


# ── Public API ────────────────────────────────────────────────────────────────

def save_contact(service, contact: dict) -> dict:
    """
    Save *contact* to Google Contacts.
    Returns the created person resource.
    """
    body = _build_person_body(contact)
    if not body:
        raise ValueError("No usable fields found in contact data.")

    result = (
        service.people()
        .createContact(body=body)
        .execute()
    )
    logger.info(
        "Contact saved: %s",
        result.get("resourceName", "(unknown resource)"),
    )
    return result
