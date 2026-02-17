"""
card2contacts — Telegram Bot  (single-instance, clean rewrite)

SESSION FLOW
============
User: start
  → Bot asks: One-by-one or Bulk?
  → Bot asks: Global instructions (note / prefix / tag) or skip
  → Bot asks: WhatsApp mode? (Same / Individual / Skip)
  → If WhatsApp: ask for message template

ONE-BY-ONE MODE
  User sends photo → scan + research → preview → [Save][Edit][Discard]
  After Save → WhatsApp button (if enabled) → next card

BULK MODE
  User keeps sending photos without waiting.
  Bot processes each card in the background and posts results as it goes.
  Each result has [Save][Edit][Discard] + WhatsApp button after Save.
  User sends 'stop' to end session.

NOTES
  - Research (company + person bio) is appended to the Notes field.
  - Notes field → Google Contacts biographies (NOT address).
  - WhatsApp uses wa.me deep links (pre-filled message).
  - Single instance enforced via PID lockfile.
"""

import asyncio
import logging
import os
import urllib.parse
from dotenv import load_dotenv

load_dotenv()  # Must be first

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    ApplicationBuilder,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from extractor import extract_contact_from_image, extract_contact_from_text
from google_contacts import build_service, save_contact
from researcher import research_contact

logging.basicConfig(
    format="%(asctime)s  %(levelname)-8s  %(name)s — %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

YOUR_NAME   = os.environ.get("YOUR_NAME",   "")           # set in .env
YOUR_NUMBER = os.environ.get("YOUR_NUMBER", "")          # e.g. +919876543210
DEFAULT_COUNTRY_CODE = os.environ.get("DEFAULT_COUNTRY_CODE", "91")  # India

DEFAULT_WA_TEMPLATE = (
    f"Hi {{their_name}}, this is {YOUR_NAME}. "
    "Great meeting you! Please save my number"
    + (f": {YOUR_NUMBER}" if YOUR_NUMBER and "XXXX" not in YOUR_NUMBER else "")
    + ". 😊"
)

# ── Field config ──────────────────────────────────────────────────────────────

EDITABLE_FIELDS = ["name", "company", "title", "phone", "email", "address", "website", "note"]
FIELD_LABELS = {
    "name":    "👤 Name",
    "company": "🏢 Company",
    "title":   "💼 Title",
    "phone":   "📞 Phone",
    "email":   "📧 Email",
    "address": "📍 Address",
    "website": "🌐 Website",
    "note":    "📝 Note",
}

# ── Session state keys (context.user_data) ────────────────────────────────────
#
#   session_active        bool
#   scan_mode             str   "one" | "bulk"
#   awaiting_mode         bool  waiting for one-by-one vs bulk choice
#   awaiting_global       bool  waiting for global instructions
#   awaiting_wa_mode      bool  waiting for WA mode buttons
#   awaiting_wa_template  bool  waiting for WA template text
#   awaiting_wa_edit      bool  waiting for edited WA message (individual)
#   awaiting_edit_field   str   field currently being edited
#   global_instructions   dict  {note, prefix, tag}
#   wa_mode               str   "same"|"individual"|"skip"
#   wa_template           str   base WA template
#   wa_pending_phone      str   phone for pending WA
#   wa_pending_message    str   message for pending WA
#   pending_contact       dict  contact under review (one-by-one)
#   name_format           str   "first" | "full"  (how {their_name} is resolved)
#   awaiting_name_fmt     bool  waiting for name format choice
#   saved_count           int


# ── Keyboards ─────────────────────────────────────────────────────────────────

def mode_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("📸 One-by-one", callback_data="mode:one"),
        InlineKeyboardButton("⚡ Bulk",        callback_data="mode:bulk"),
    ]])


def name_format_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("👤 First name only", callback_data="name_fmt:first"),
        InlineKeyboardButton("👥 Full name",        callback_data="name_fmt:full"),
    ]])


def wa_mode_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("📨 Same to all",  callback_data="wa_mode:same"),
        InlineKeyboardButton("✍️ Individual",    callback_data="wa_mode:individual"),
        InlineKeyboardButton("⏭ Skip",          callback_data="wa_mode:skip"),
    ]])


def action_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Save",    callback_data="action:save"),
        InlineKeyboardButton("✏️ Edit",    callback_data="action:edit"),
        InlineKeyboardButton("❌ Discard", callback_data="action:discard"),
    ]])


def edit_field_keyboard(contact: dict) -> InlineKeyboardMarkup:
    buttons = []
    for field in EDITABLE_FIELDS:
        val = contact.get(field)
        if isinstance(val, list):
            val = ", ".join(val) if val else None
        label   = FIELD_LABELS[field]
        display = f"{val[:20]}…" if val and len(str(val)) > 20 else (val or "—")
        buttons.append(InlineKeyboardButton(f"{label}: {display}", callback_data=f"edit:{field}"))
    rows = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    rows.append([InlineKeyboardButton("✅ Done editing", callback_data="action:done_edit")])
    return InlineKeyboardMarkup(rows)


def normalise_phone(phone: str) -> str:
    """
    Return a wa.me-compatible phone number (digits only, with country code).
    - Strips spaces, dashes, parentheses, dots
    - If number starts with 0, replaces leading 0 with country code
    - If number has no country code (≤10 digits for India), prepends DEFAULT_COUNTRY_CODE
    """
    # Keep only digits and leading +
    digits = "".join(c for c in phone if c.isdigit())

    # Remove leading 0 (trunk prefix used in India: 098xxx → 98xxx)
    if digits.startswith("0"):
        digits = digits[1:]

    # If already has country code (>10 digits), use as-is
    if len(digits) > 10:
        return digits  # e.g. 919876543210

    # Prepend default country code (91 for India)
    return DEFAULT_COUNTRY_CODE + digits


def wa_send_keyboard(phone: str, message: str, mode: str) -> InlineKeyboardMarkup:
    clean   = normalise_phone(phone)
    # Use quote with safe='' to encode everything including emoji properly
    encoded = urllib.parse.quote(message, safe="")
    url     = f"https://wa.me/{clean}?text={encoded}"
    rows    = []
    if mode == "individual":
        rows.append([InlineKeyboardButton("✏️ Edit message", callback_data="wa:edit")])
    rows.append([
        InlineKeyboardButton("💬 Open WhatsApp", url=url),
        InlineKeyboardButton("⏭ Skip",           callback_data="wa:skip"),
    ])
    return InlineKeyboardMarkup(rows)


# ── Helpers ───────────────────────────────────────────────────────────────────

def format_contact(contact: dict, gi: dict = None) -> str:
    lines = ["*Contact details:*\n"]
    for field in EDITABLE_FIELDS:
        val = contact.get(field)
        if isinstance(val, list):
            val = ", ".join(val) if val else None
        if val:
            lines.append(f"{FIELD_LABELS[field]}: {val}")
    if gi:
        extras = []
        if gi.get("note"):   extras.append(f"📝 Session note: {gi['note']}")
        if gi.get("prefix"): extras.append(f"🏷 Prefix: {gi['prefix']}")
        if gi.get("tag"):    extras.append(f"🔖 Tag: {gi['tag']}")
        if extras:
            lines.append("\n*Session additions:*")
            lines.extend(extras)
    return "\n".join(lines) if len(lines) > 1 else "_(No details extracted)_"


def apply_gi(contact: dict, gi: dict) -> dict:
    """Apply global instructions to contact before saving."""
    c = contact.copy()
    if gi.get("note"):
        existing  = c.get("note") or ""
        c["note"] = (existing + ("\n" if existing else "") + gi["note"]).strip()
    if gi.get("prefix") and c.get("company"):
        c["company"] = f"{gi['prefix']} {c['company']}"
    if gi.get("tag"):
        c["company"] = f"{(c.get('company') or '')} [{gi['tag']}]".strip()
    return c


def parse_gi(text: str) -> dict:
    import re
    gi = {"note": None, "prefix": None, "tag": None}
    t  = text.strip()
    m_note   = re.search(r"note[:\s]+(.+?)(?=\n|prefix|tag|$)",   t, re.I)
    m_prefix = re.search(r"prefix[:\s]+(.+?)(?=\n|note|tag|$)",   t, re.I)
    m_tag    = re.search(r"tag[:\s]+(.+?)(?=\n|note|prefix|$)",   t, re.I)
    if m_note:   gi["note"]   = m_note.group(1).strip()
    if m_prefix: gi["prefix"] = m_prefix.group(1).strip()
    if m_tag:    gi["tag"]    = m_tag.group(1).strip()
    if not any(gi.values()):
        gi["note"] = t   # treat whole text as a note
    return gi


def resolve_their_name(contact: dict, name_format: str) -> str:
    """Return first name only or full name depending on session setting."""
    full = (contact.get("name") or "").strip()
    if not full:
        return ""
    if name_format == "first":
        return full.split()[0]   # just the first word
    return full                  # full name


def build_wa_msg(template: str, contact: dict, name_format: str = "first") -> str:
    their_name = resolve_their_name(contact, name_format)
    msg = template
    msg = msg.replace("{their_name}", their_name)
    msg = msg.replace("{name}",       their_name)
    msg = msg.replace("{company}",    contact.get("company") or "")
    msg = msg.replace("{your_name}",  YOUR_NAME)
    msg = msg.replace("{my_name}",    YOUR_NAME)
    msg = msg.replace("{your_number}", YOUR_NUMBER)
    msg = msg.replace("{my_number}",   YOUR_NUMBER)
    return msg.strip()


def first_phone(contact: dict):
    phones = contact.get("phone") or []
    return phones[0] if phones else None


def gi_summary(gi: dict) -> str:
    parts = []
    if gi.get("note"):   parts.append(f"📝 Note: _{gi['note']}_")
    if gi.get("prefix"): parts.append(f"🏷 Prefix: _{gi['prefix']}_")
    if gi.get("tag"):    parts.append(f"🔖 Tag: _{gi['tag']}_")
    return "\n".join(parts) if parts else "_(none)_"


async def ask_global_instructions(target, context):
    """Send the global-instructions prompt to a message or query target."""
    text = (
        "Any *global instructions* for all cards this session?\n\n"
        "Examples:\n"
        "• `note: Met at TechConf Mumbai 2026`\n"
        "• `prefix: [TechConf]`\n"
        "• `tag: Investor`\n"
        "• Combine: `note: SaaS Summit  tag: Partner`\n\n"
        "Or send *skip* to continue without global instructions."
    )
    if hasattr(target, "edit_message_text"):
        await target.edit_message_text(text, parse_mode="Markdown")
    else:
        await target.reply_text(text, parse_mode="Markdown")


async def ask_wa_mode(target, gi: dict):
    summary = gi_summary(gi)
    text = (
        f"Global instructions set:\n{summary}\n\n"
        "📱 *WhatsApp intro message mode?*\n"
        "After saving each contact, send them a WhatsApp message?"
    )
    if hasattr(target, "edit_message_text"):
        await target.edit_message_text(text, parse_mode="Markdown", reply_markup=wa_mode_keyboard())
    else:
        await target.reply_text(text, parse_mode="Markdown", reply_markup=wa_mode_keyboard())


async def scan_and_post(msg, context: ContextTypes.DEFAULT_TYPE, file_bytes: bytes):
    """
    Core pipeline: extract → research → store → post preview.
    Used by both one-by-one and bulk modes.
    """
    ud = context.user_data

    contact = extract_contact_from_image(file_bytes)
    if not contact:
        await msg.reply_text("⚠️ Could not extract details from this card. Try a clearer photo.")
        return

    # Research
    name    = contact.get("name")
    company = contact.get("company")
    if name or company:
        research = await asyncio.get_event_loop().run_in_executor(
            None, research_contact, name, company
        )
        if research:
            existing      = contact.get("note") or ""
            contact["note"] = (existing + ("\n" if existing else "") + research).strip()

    # In one-by-one mode store as pending so edit callbacks can access it
    if ud.get("scan_mode") == "one":
        ud["pending_contact"] = contact

    preview = format_contact(contact, ud.get("global_instructions"))
    sent = await msg.reply_text(
        f"{preview}\n\nWhat would you like to do?",
        parse_mode="Markdown",
        reply_markup=action_keyboard(),
    )
    # Tag the message so the callback knows which contact it belongs to
    # We store contacts by message_id for bulk mode
    if "bulk_contacts" not in ud:
        ud["bulk_contacts"] = {}
    ud["bulk_contacts"][sent.message_id] = contact


async def _do_save(query, context: ContextTypes.DEFAULT_TYPE, contact: dict):
    """Save contact to Google, then offer WhatsApp button."""
    ud      = context.user_data
    gi      = ud.get("global_instructions") or {}
    to_save = apply_gi(contact, gi)

    try:
        service = build_service()
        save_contact(service, to_save)
    except Exception as exc:
        logger.exception("Save failed")
        await query.edit_message_text(f"❌ Failed to save contact: {exc}")
        return

    ud["saved_count"] = ud.get("saved_count", 0) + 1
    name  = to_save.get("name") or "Contact"
    phone = first_phone(to_save)

    wa_mode     = ud.get("wa_mode", "skip")
    wa_template = ud.get("wa_template")

    if wa_mode != "skip" and wa_template and phone:
        message = build_wa_msg(wa_template, to_save, ud.get("name_format", "first"))
        ud["wa_pending_phone"]   = phone
        ud["wa_pending_message"] = message
        caption = (
            f"✅ *{name}* saved to Google Contacts!\n\n"
            f"📱 *Send WhatsApp intro?*\n\n_{message}_"
        )
        if wa_mode == "individual":
            caption += "\n\n_(Tap ✏️ Edit to customise before sending)_"
        await query.edit_message_text(
            caption,
            parse_mode="Markdown",
            reply_markup=wa_send_keyboard(phone, message, wa_mode),
        )
    elif wa_mode != "skip" and wa_template and not phone:
        await query.edit_message_text(
            f"✅ *{name}* saved!\n_(No phone number found — WhatsApp skipped)_\n\n"
            f"📷 Send the next card, or send *stop* to end.",
            parse_mode="Markdown",
        )
    else:
        await query.edit_message_text(
            f"✅ *{name}* saved to Google Contacts!\n\n"
            f"📷 Send the next card, or send *stop* to end.",
            parse_mode="Markdown",
        )


# ── Command handlers ──────────────────────────────────────────────────────────

async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    await update.message.reply_text(
        "👋 *card2contacts*\n\n"
        "Send *start* to begin a scanning session.\n"
        "Send *stop* to end.\n"
        "Send */help* for usage guide.",
        parse_mode="Markdown",
    )


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "*card2contacts — How to use*\n\n"
        "1️⃣ Send *start*\n"
        "2️⃣ Choose *One-by-one* or *Bulk*\n"
        "   • One-by-one: wait for each result before sending next card\n"
        "   • Bulk: send all photos at once; bot processes in parallel\n"
        "3️⃣ Set global instructions (optional):\n"
        "   `note: Met at TechConf` | `tag: Investor` | `prefix: [Event]`\n"
        "4️⃣ Choose WhatsApp mode:\n"
        "   • *Same to all* — one template, auto-sent link per contact\n"
        "   • *Individual* — edit message per contact before sending\n"
        "   • *Skip* — no WhatsApp\n"
        "5️⃣ Send photos — auto-scanned + web-researched\n"
        "6️⃣ Review → *Save / Edit / Discard*\n"
        "7️⃣ Tap WhatsApp link → pre-filled message opens in WhatsApp\n"
        "8️⃣ Send *stop* to end session\n\n"
        "*WA template placeholders:*\n"
        "`{their_name}` `{company}` `{your_name}` `{your_number}`",
        parse_mode="Markdown",
    )


# ── Text handler ──────────────────────────────────────────────────────────────

async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text  = update.message.text.strip()
    lower = text.lower()
    ud    = context.user_data

    # STOP
    if lower == "stop":
        count = ud.get("saved_count", 0)
        ud.clear()
        await update.message.reply_text(
            f"🛑 *Session ended.*\n\n"
            f"✅ {count} contact{'s' if count != 1 else ''} saved.\n\n"
            f"Send *start* to begin again.",
            parse_mode="Markdown",
        )
        return

    # START
    if lower == "start":
        ud.clear()
        ud["session_active"]  = True
        ud["awaiting_mode"]   = True
        ud["saved_count"]     = 0
        ud["bulk_contacts"]   = {}
        await update.message.reply_text(
            "✅ *Session started!*\n\n"
            "How would you like to scan cards?",
            parse_mode="Markdown",
            reply_markup=mode_keyboard(),
        )
        return

    # GLOBAL INSTRUCTIONS TEXT
    if ud.get("awaiting_global"):
        gi = {} if lower in ("skip", "none", "no", "na") else parse_gi(text)
        ud["global_instructions"] = gi
        ud["awaiting_global"]     = False
        ud["awaiting_wa_mode"]    = True
        await ask_wa_mode(update.message, gi)
        return

    # WHATSAPP TEMPLATE TEXT
    if ud.get("awaiting_wa_template"):
        ud["wa_template"]          = text
        ud["awaiting_wa_template"] = False
        ud["awaiting_name_fmt"]    = True
        await update.message.reply_text(
            f"✅ Template saved!\n\n"
            f"👤 *How should the contact's name appear in WhatsApp messages?*\n\n"
            f"e.g. 'Hi *Rahul*' vs 'Hi *Rahul Sharma*'",
            parse_mode="Markdown",
            reply_markup=name_format_keyboard(),
        )
        return

    # WHATSAPP MESSAGE EDIT (individual mode)
    if ud.get("awaiting_wa_edit"):
        ud["awaiting_wa_edit"]   = False
        message = text
        phone   = ud.get("wa_pending_phone", "")
        ud["wa_pending_message"] = message
        if not phone:
            await update.message.reply_text("⚠️ No phone number — cannot open WhatsApp.")
            return
        await update.message.reply_text(
            f"📱 *Send this WhatsApp message?*\n\n_{message}_",
            parse_mode="Markdown",
            reply_markup=wa_send_keyboard(phone, message, "individual"),
        )
        return

    # FIELD EDIT VALUE
    if ud.get("awaiting_edit_field"):
        field   = ud.pop("awaiting_edit_field")
        contact = ud.get("pending_contact", {})
        if field in ("phone", "email"):
            contact[field] = [v.strip() for v in text.split(",")]
        else:
            contact[field] = text.strip()
        ud["pending_contact"] = contact
        preview = format_contact(contact, ud.get("global_instructions"))
        await update.message.reply_text(
            f"{preview}\n\n_Field updated. Tap another to edit, or tap ✅ Done._",
            parse_mode="Markdown",
            reply_markup=edit_field_keyboard(contact),
        )
        return

    # SESSION NOT ACTIVE
    if not ud.get("session_active"):
        await update.message.reply_text("Send *start* to begin.", parse_mode="Markdown")
        return

    # PLAIN TEXT CARD
    contact = extract_contact_from_text(text)
    if contact:
        if ud.get("scan_mode") == "one":
            ud["pending_contact"] = contact
        preview = format_contact(contact, ud.get("global_instructions"))
        sent = await update.message.reply_text(
            f"{preview}\n\nWhat would you like to do?",
            parse_mode="Markdown",
            reply_markup=action_keyboard(),
        )
        ud["bulk_contacts"][sent.message_id] = contact
    else:
        await update.message.reply_text(
            "⚠️ No contact details found.\n"
            "Send a card photo or typed contact info.\nSend *stop* to end.",
            parse_mode="Markdown",
        )


# ── Photo handler ─────────────────────────────────────────────────────────────

async def handle_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    ud  = context.user_data
    msg = update.message

    if not ud.get("session_active"):
        await msg.reply_text("Send *start* first.", parse_mode="Markdown")
        return

    if any(ud.get(k) for k in ("awaiting_mode", "awaiting_global", "awaiting_wa_mode", "awaiting_wa_template", "awaiting_name_fmt")):
        await msg.reply_text(
            "⚙️ Please finish the setup steps first, then send photos.",
            parse_mode="Markdown",
        )
        return

    status = await msg.reply_text("🔍 Scanning card…")

    if msg.photo:
        file_obj = await msg.photo[-1].get_file()
    else:
        file_obj = await msg.document.get_file()

    file_bytes = bytes(await file_obj.download_as_bytearray())
    await status.delete()
    await scan_and_post(msg, context, file_bytes)


# ── Callback handler ──────────────────────────────────────────────────────────

async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    ud   = context.user_data
    kind, _, value = query.data.partition(":")

    # ── SCAN MODE ─────────────────────────────────────────────────────────────
    if kind == "mode":
        ud["scan_mode"]      = value
        ud["awaiting_mode"]  = False
        ud["awaiting_global"] = True
        mode_label = "📸 One-by-one" if value == "one" else "⚡ Bulk"
        await query.edit_message_text(
            f"Mode: *{mode_label}*\n\n"
            + (
                "You can send photos one at a time and review each before sending the next.\n\n"
                if value == "one" else
                "Send as many card photos as you like at once — I'll process them all!\n\n"
            ),
            parse_mode="Markdown",
        )
        await ask_global_instructions(query, context)
        return

    # ── WHATSAPP MODE ─────────────────────────────────────────────────────────
    if kind == "wa_mode":
        ud["awaiting_wa_mode"] = False
        ud["wa_mode"]          = value

        if value == "skip":
            ud["wa_template"]       = None
            ud["awaiting_name_fmt"] = True
            await query.edit_message_text(
                "⏭ WhatsApp skipped.\n\n"
                "👤 *One last thing — how should the contact's name appear in WhatsApp messages?*\n\n"
                "e.g. 'Hi *Rahul*' vs 'Hi *Rahul Sharma*'",
                parse_mode="Markdown",
                reply_markup=name_format_keyboard(),
            )
        else:
            ud["awaiting_wa_template"] = True
            mode_label = "same to everyone" if value == "same" else "individual (editable per contact)"
            await query.edit_message_text(
                f"✅ Mode: *{mode_label}*\n\n"
                f"Send your WhatsApp message template.\n\n"
                f"*Placeholders:*\n"
                f"`{{their_name}}` → contact's name\n"
                f"`{{company}}` → their company\n"
                f"`{{your_name}}` → your name ({YOUR_NAME})\n"
                f"`{{your_number}}` → your number ({YOUR_NUMBER or 'set YOUR_NUMBER in .env'})\n\n"
                f"*Default (copy or customise):*\n"
                f"`{DEFAULT_WA_TEMPLATE}`",
                parse_mode="Markdown",
            )
        return

    # ── NAME FORMAT CHOICE ────────────────────────────────────────────────────
    if kind == "name_fmt":
        ud["name_format"]       = value   # "first" or "full"
        ud["awaiting_name_fmt"] = False
        label = "first name only" if value == "first" else "full name"
        await query.edit_message_text(
            f"✅ Name format: *{label}*\n\n"
            f"📷 All set! Send card photos now. I'll scan & research each one.\n"
            f"Send *stop* when done.",
            parse_mode="Markdown",
        )
        return

    # ── WHATSAPP SEND / SKIP / EDIT ───────────────────────────────────────────
    if kind == "wa":
        if value == "skip":
            await query.edit_message_text(
                "⏭ WhatsApp skipped for this contact.\n\n"
                "📷 Send the next card, or send *stop* to end.",
                parse_mode="Markdown",
            )
        elif value == "edit":
            ud["awaiting_wa_edit"] = True
            current = ud.get("wa_pending_message", "")
            await query.edit_message_text(
                f"✏️ *Edit your WhatsApp message:*\n\nCurrent:\n_{current}_\n\n"
                f"Type your new message and send it.",
                parse_mode="Markdown",
            )
        return

    # ── CONTACT ACTIONS ───────────────────────────────────────────────────────
    if kind == "action":

        # Resolve which contact this action applies to
        msg_id  = query.message.message_id
        contact = (
            ud.get("pending_contact")                              # one-by-one
            or (ud.get("bulk_contacts") or {}).get(msg_id)        # bulk
        )

        if value == "save":
            if not contact:
                await query.edit_message_text("⚠️ Contact not found. Please resend the card.")
                return
            await _do_save(query, context, contact)
            # Clean up
            if ud.get("scan_mode") == "one":
                ud.pop("pending_contact", None)
            (ud.get("bulk_contacts") or {}).pop(msg_id, None)

        elif value == "edit":
            if not contact:
                await query.edit_message_text("⚠️ Contact not found.")
                return
            # In bulk mode, promote this contact to pending so field-edit callbacks work
            ud["pending_contact"] = contact
            await query.edit_message_text(
                "✏️ *Which field would you like to edit?*\n"
                "_Tap a field, then type the new value._",
                parse_mode="Markdown",
                reply_markup=edit_field_keyboard(contact),
            )

        elif value == "discard":
            if ud.get("scan_mode") == "one":
                ud.pop("pending_contact", None)
            (ud.get("bulk_contacts") or {}).pop(msg_id, None)
            await query.edit_message_text(
                "🗑️ Discarded.\n\n📷 Send the next card, or send *stop* to end.",
                parse_mode="Markdown",
            )

        elif value == "done_edit":
            contact = ud.get("pending_contact")
            if not contact:
                await query.edit_message_text("⚠️ Contact not found.")
                return
            # Put it back in bulk_contacts under this message_id
            if "bulk_contacts" not in ud:
                ud["bulk_contacts"] = {}
            ud["bulk_contacts"][msg_id] = contact
            preview = format_contact(contact, ud.get("global_instructions"))
            await query.edit_message_text(
                f"{preview}\n\nWhat would you like to do?",
                parse_mode="Markdown",
                reply_markup=action_keyboard(),
            )
        return

    # ── FIELD SELECTION ───────────────────────────────────────────────────────
    if kind == "edit":
        ud["awaiting_edit_field"] = value
        contact = ud.get("pending_contact", {})
        current = contact.get(value)
        if isinstance(current, list):
            current = ", ".join(current)
        cur_str = f"\nCurrent: `{current}`" if current else ""
        await query.edit_message_text(
            f"✏️ *Editing: {FIELD_LABELS.get(value, value)}*{cur_str}\n\n"
            f"Type the new value and send it.\n"
            f"_(For phone/email, separate multiple with commas)_",
            parse_mode="Markdown",
        )


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN not set in .env")

    # ── Single-instance lockfile ──────────────────────────────────────────────
    lockfile = "/tmp/card2contacts.lock"
    import atexit, signal

    def remove_lock(*_):
        try:
            os.remove(lockfile)
        except FileNotFoundError:
            pass

    if os.path.exists(lockfile):
        old_pid = open(lockfile).read().strip()
        try:
            os.kill(int(old_pid), signal.SIGTERM)
            import time; time.sleep(1)
        except (ProcessLookupError, ValueError):
            pass
        os.remove(lockfile)

    with open(lockfile, "w") as f:
        f.write(str(os.getpid()))
    atexit.register(remove_lock)
    signal.signal(signal.SIGTERM, remove_lock)

    # ── Build and run ─────────────────────────────────────────────────────────
    app = ApplicationBuilder().token(token).build()

    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help",  cmd_help))
    app.add_handler(MessageHandler(filters.PHOTO,           handle_photo))
    app.add_handler(MessageHandler(filters.Document.IMAGE,  handle_photo))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))
    app.add_handler(CallbackQueryHandler(handle_callback))

    logger.info("✅ Bot is running (PID %s). Press Ctrl+C to stop.", os.getpid())
    asyncio.set_event_loop(asyncio.new_event_loop())
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
