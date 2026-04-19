# card2contacts 📇

A Telegram bot that turns **business card photos** (or typed contact details) into **Google Contacts** — instantly, with optional AI-powered web research and WhatsApp follow-up links.

Send a photo → AI extracts the data → auto-researches the person/company → saves to your Google Contacts → generates a WhatsApp deep link to follow up.

---

## Features

- 📸 **Photo or text input** — send a card photo or paste text
- 🤖 **GPT-4o Vision extraction** — handles logos, unusual layouts, multi-language cards
- 🔍 **Tesseract OCR fallback** — works offline when no OpenAI key is provided
- 🌐 **Auto web research** — appends 1-2 lines about the company and person to the Notes field
- ✏️ **Inline editing** — tap any field (name, phone, email, company…) to correct it before saving
- 💬 **WhatsApp deep links** — one tap opens a pre-filled WhatsApp message to the new contact
- 📦 **Bulk mode** — drop many card photos at once; all processed in the background
- 📋 **Session global instructions** — set a note/prefix/tag applied to every card in a session
- 👤 **Name format** — choose first name only or full name in WhatsApp messages
- 🏢 **Company inference** — falls back to email domain if company is not on the card
- ☁️ **Google Contacts** — saved via the Google People API (name, org, phones, emails, address, website, notes)

---

## How it works

```
You → Telegram (photo or text)
        │
        ▼
  GPT-4o Vision  ──or──  Tesseract OCR
        │
        ▼
  Web research (GPT-4o + live web search)
        │
        ▼
  Preview → [✅ Save] [✏️ Edit] [❌ Discard]
        │
        ▼
  Google People API → saved to Google Contacts
        │
        ▼
  📲 WhatsApp deep link  (optional)
```

---

## Prerequisites

| Tool | Notes |
|------|-------|
| **Python 3.10+** | https://python.org |
| **Tesseract OCR** *(optional)* | Only needed as offline fallback. macOS: `brew install tesseract` |

You will also need accounts/credentials for:
- A **Telegram bot** (free, via @BotFather)
- An **OpenAI API key** (optional but strongly recommended — free tier works for low volume)
- A **Google Cloud project** with the People API enabled (free)

---

## Step-by-step setup

### Step 1 — Get the code

```bash
git clone https://github.com/YOUR_USERNAME/card2contacts.git
cd card2contacts
```

### Step 2 — Create a Python virtual environment

```bash
python3 -m venv venv
source venv/bin/activate        # macOS / Linux
# Windows: venv\Scripts\activate
```

### Step 3 — Install dependencies

```bash
pip install -r requirements.txt
```

---

### Step 4 — Create your Telegram Bot

1. Open Telegram and search for **@BotFather**
2. Send `/newbot`
3. Choose a name (e.g. `My Card Scanner`) and a username (must end in `bot`, e.g. `mycardscanner_bot`)
4. BotFather will reply with your **bot token** — copy it, you'll need it in Step 6

---

### Step 5 — Get an OpenAI API key *(optional but recommended)*

> Skip this step if you want to use the free Tesseract OCR fallback only.

1. Go to https://platform.openai.com/api-keys
2. Click **Create new secret key**
3. Copy the key — it starts with `sk-`

> ⚠️ **Important:** Each person who uses this bot uses their **own** OpenAI key. The key is stored only in your local `.env` file and is never shared or committed to GitHub. You are only charged for your own usage.

---

### Step 6 — Configure your environment file

```bash
cp .env.example .env
```

Now open `.env` in any text editor and fill in your values:

```
TELEGRAM_BOT_TOKEN=paste-your-telegram-bot-token-here

OPENAI_API_KEY=sk-paste-your-openai-key-here

YOUR_NAME=Alice
YOUR_NUMBER=+1XXXXXXXXXX
DEFAULT_COUNTRY_CODE=1
```

| Variable | What to put |
|---|---|
| `TELEGRAM_BOT_TOKEN` | The token from BotFather |
| `OPENAI_API_KEY` | Your OpenAI key (or leave blank for OCR-only mode) |
| `YOUR_NAME` | Your first name — used in WhatsApp message templates |
| `YOUR_NUMBER` | Your WhatsApp number in international format, e.g. `+14155551234` |
| `DEFAULT_COUNTRY_CODE` | Digits only, e.g. `1` for USA, `44` for UK, `91` for India — used to auto-complete short phone numbers |

> ⚠️ **Never share your `.env` file.** It is listed in `.gitignore` and will never be committed to git.

---

### Step 7 — Set up Google Contacts access

This is a one-time setup. You need to create a Google Cloud project and grant the bot permission to add contacts to **your** Google account.

#### 7a — Create a Google Cloud project

1. Go to https://console.cloud.google.com/
2. Click the project dropdown at the top → **New Project**
3. Give it any name (e.g. `card2contacts`) → **Create**

#### 7b — Enable the People API

1. In the left menu go to **APIs & Services → Library**
2. Search for **People API**
3. Click on it → click **Enable**

#### 7c — Create OAuth credentials

1. Go to **APIs & Services → Credentials**
2. Click **+ Create Credentials → OAuth client ID**
3. If prompted to configure the consent screen first:
   - Click **Configure Consent Screen**
   - Choose **External** → **Create**
   - Fill in App name (anything, e.g. `card2contacts`) and your email for support
   - Leave everything else default → **Save and Continue** through all screens
4. Back on the Credentials page, click **+ Create Credentials → OAuth client ID** again
5. Application type: **Desktop app**
6. Name: anything (e.g. `card2contacts desktop`)
7. Click **Create**
8. A dialog shows your credentials → click **Download JSON**
9. Rename the downloaded file to exactly `credentials.json`
10. Move it into the `card2contacts/` folder (same folder as `bot.py`)

#### 7d — Add yourself as a test user

> This step lets you use the bot without going through Google's app verification process (which is only needed for public apps).

1. Go to **APIs & Services → OAuth consent screen**
2. Scroll down to **Test users**
3. Click **+ Add Users**
4. Enter your Gmail address → **Save**

---

### Step 8 — Run the bot

```bash
source venv/bin/activate        # if not already activated
python3 bot.py
```

**First run only:** A browser window will open asking you to sign in with Google and grant permission to manage your contacts. Click **Allow**. This creates a `token.json` file — future runs won't need the browser.

You'll see this in the terminal when the bot is ready:
```
✅ Bot is running (PID 12345). Press Ctrl+C to stop.
```

> To keep the bot running in the background (macOS/Linux):
> ```bash
> nohup python3 bot.py &
> ```

---

## Using the bot — step by step

### Starting a session

1. Open Telegram and find your bot (search for the username you gave it)
2. Send: `start`

The bot will guide you through a short setup:

---

#### Setup Step 1 — Choose scan mode

The bot asks:
> *How would you like to scan cards?*
> `[📸 One-by-one]` `[⚡ Bulk]`

| Mode | How it works |
|------|-------------|
| **One-by-one** | Send one card photo, wait for the preview, then save/edit/discard before sending the next |
| **Bulk** | Send any number of card photos at once — the bot processes them all in parallel and shows each result as it's ready |

---

#### Setup Step 2 — Global instructions *(optional)*

The bot asks if you want to add a note, prefix, or tag to **every** contact saved in this session.

Useful if you're scanning cards from a specific event, meeting, or group.

Examples of what to type:
```
note: Met at TechConf Mumbai 2026
```
```
tag: Investor
```
```
prefix: [SaaS Summit]
```
```
note: Met at AWS Summit  tag: Partner
```

Or just type `skip` to continue without any global instructions.

> **What each does:**
> - `note:` — text appended to every contact's Notes field in Google Contacts
> - `tag:` — appended to the company name in square brackets, e.g. `Acme Corp [Investor]`
> - `prefix:` — prepended to the company name, e.g. `[SaaS Summit] Acme Corp`

---

#### Setup Step 3 — WhatsApp mode

The bot asks how (or whether) you want to follow up via WhatsApp after saving each contact.

> `[📨 Same to all]` `[✍️ Individual]` `[⏭ Skip]`

| Option | What it does |
|--------|-------------|
| **Same to all** | You write one message template once; the bot generates a ready-to-tap WhatsApp link for every contact |
| **Individual** | After saving each contact, the bot shows the pre-filled message and lets you edit it before opening WhatsApp |
| **Skip** | No WhatsApp links generated |

---

#### Setup Step 4 — WhatsApp message template *(if you chose Same to all or Individual)*

Type your message template. You can use these placeholders — the bot fills them in automatically for each contact:

| Placeholder | Replaced with |
|---|---|
| `{their_name}` | The contact's name (first or full — chosen in next step) |
| `{company}` | The contact's company |
| `{your_name}` | Your name (from `YOUR_NAME` in `.env`) |
| `{your_number}` | Your WhatsApp number (from `YOUR_NUMBER` in `.env`) |

**Example template:**
```
Hi {their_name}! Great meeting you at the conference. This is {your_name} — please save my number {your_number}. Looking forward to staying in touch! 😊
```

The bot will also show you a default template you can copy and use as-is.

---

#### Setup Step 5 — Name format for WhatsApp

> `[👤 First name only]` `[👥 Full name]`

This controls how `{their_name}` is filled in your WhatsApp messages.

- **First name only** → `Hi Ameya`
- **Full name** → `Hi Ameya Agrawal`

---

### Scanning cards

Once setup is complete, you're ready. The bot confirms:
> *📷 All set! Send card photos now. I'll scan & research each one.*

**Send a photo** — just take a photo of a business card and send it in the chat (or attach an image file).

You can also **send plain text** with contact details if you don't have a photo.

The bot will:
1. Show `🔍 Scanning card…`
2. Extract all contact details using GPT-4o Vision (or Tesseract if no OpenAI key)
3. Auto-research the person and company on the web and add brief notes
4. Show you a preview of everything it found

---

### Review and save

For each card the bot shows a preview like:

```
Contact details:

👤 Name: Ameya Agrawal
🏢 Company: MIT University
💼 Title: Strategy Manager
📞 Phone: +91 9158715200
📧 Email: ameyabhusawal99@gmail.com
🌐 Website: www.ameya.page
📝 Note: 🏢 Company: Private University in Maharashtra
         👤 Person: Ameya Agrawal works in the Chief of Staff function at the intersection of strategy and execution. He is also the author of book A Leap Within

What would you like to do?
[✅ Save] [✏️ Edit] [❌ Discard]
```

#### ✅ Save
Saves the contact directly to your Google Contacts. If WhatsApp mode is enabled, the bot then shows the follow-up message and link.

#### ✏️ Edit
Opens a field editor. Tap any field to correct it:

```
[👤 Name: Ameya Agrawal]  [🏢 Company: MIT]
[💼 Title: Strategy Manager…] [📞 Phone: +919158715200…]
[📧 Email: Ameya@mit…]  [🌐 Website: www.mit…]
[📝 Note: 🏢 Company: …]
[✅ Done editing]
```

Tap a field → type the corrected value → send it. Repeat for any other fields. Tap **Done editing** when finished → you'll be back at the Save/Edit/Discard screen.

> For **phone** and **email** fields with multiple values, separate them with commas:
> `+91 98765 43210, +91 87654 32109`

#### ❌ Discard
Discards this card without saving anything.

---

### WhatsApp follow-up

After saving (if WhatsApp mode is enabled), the bot shows:

```
✅ Ameya Agrawal saved to Google Contacts!

📱 Send WhatsApp intro?

Hi Ameya! Great meeting you at the conference. This is Alice...

[✏️ Edit message]   (Individual mode only)
[💬 Open WhatsApp]  [⏭ Skip]
```

- Tap **Open WhatsApp** → WhatsApp opens with the message pre-filled, ready to send
- Tap **Skip** → move on without sending
- Tap **Edit message** *(Individual mode only)* → type a custom message for this contact, then get a new link

---

### Ending a session

Send: `stop`

The bot confirms how many contacts were saved:
```
🛑 Session ended.
✅ 7 contacts saved.

Send start to begin again.
```

---

## Tips and tricks

**Bulk scanning at a conference:** Use Bulk mode + a global note like `note: Met at DemoDay June 2026` so every contact is automatically tagged with where you met them.

**Bad photo quality?** The bot will warn you if extraction fails. Try again with better lighting or a flatter angle.

**Company missing?** The bot tries to infer the company from the email domain (e.g. `Ameya@acmecorp.com` → `Acmecorp`). You can always edit it manually.

**Multiple phone numbers or emails?** The bot handles them — they'll all be saved to Google Contacts.

**Running multiple instances?** The bot uses a lockfile to ensure only one instance runs at a time. Starting a new instance automatically stops the old one.

---

## File structure

```
card2contacts/
├── bot.py                ← Telegram bot (main entry point)
├── mcp_server.py         ← MCP server — use from Claude Code directly
├── extractor.py          ← GPT-4o Vision / Tesseract OCR extraction
├── google_contacts.py    ← Google People API integration
├── researcher.py         ← Web research via GPT-4o + live web search
├── requirements.txt      ← Python dependencies
├── .env.example          ← Template — copy to .env and fill in your keys
├── .gitignore            ← Keeps secrets out of git
├── credentials.json      ← YOU add this (Google OAuth) — never committed
└── token.json            ← Auto-generated after first Google auth — never committed
```

---

## Using as a Claude Code MCP server

Instead of (or alongside) the Telegram bot, you can call card2contacts directly from Claude Code. Paste contact details into chat and Claude will save them to your Google Contacts and hand you back a WhatsApp link.

### One-time setup

1. Install the MCP dependency:
   ```bash
   source venv/bin/activate
   pip install -r requirements.txt        # picks up mcp>=1.0
   ```

2. Register the server with Claude Code. From the project folder:
   ```bash
   claude mcp add card2contacts \
       --scope user \
       -- /Users/Ameya/Desktop/card2contacts/venv/bin/python3 \
          /Users/Ameya/Desktop/card2contacts/mcp_server.py
   ```
   (Adjust the paths if your project lives elsewhere.)

3. Restart Claude Code. You should now see the `save_contact_to_google` tool available.

### The tool

`save_contact_to_google(name, phone, email, company, title, address, website, note, wa_message, wa_name_format, research)`

What it does:
1. Runs web research on the person + company, **disambiguated by email/website domain** so the right company is found (and the person is cross-verified as working there).
2. Combines your note with the research and saves to Google Contacts.
3. Returns a `wa.me` click-to-chat link with your pre-filled WhatsApp message.

Placeholders inside `wa_message`: `{their_name}`, `{company}`, `{your_name}`, `{your_number}`.

---

## Security and privacy

- **Your `.env`, `credentials.json`, and `token.json` never leave your machine.** They are listed in `.gitignore` and will never be committed to git.
- **Everyone who uses this bot uses their own API keys.** Your OpenAI key, Telegram token, and Google credentials are yours alone — not shared with anyone.
- **The bot runs locally on your machine** (or your own server). It is not a public web server.
- **Google OAuth is per-user.** Each person sets up their own Google Cloud project and grants the bot access to their own Google Contacts. No one else can access your contacts.
- To restrict the bot to only respond to yourself, find the `cmd_start` function in `bot.py` and uncomment the user ID check (see the inline comment).

---

## Troubleshooting

| Problem | Fix |
|---------|-----|
| `TELEGRAM_BOT_TOKEN not set` | Make sure `.env` exists and has the token. Run `source venv/bin/activate` first. |
| `credentials.json not found` | Download it from Google Cloud Console and place it in the project folder |
| `Access blocked` on Google sign-in | Add your Gmail as a test user in Google Cloud → OAuth consent screen → Test users |
| Bot not responding | Make sure `python3 bot.py` is running in the terminal. Check for error messages. |
| Multiple bot instances conflict | Send `stop` to the old session or kill the old process: `pkill -f bot.py` |
| Tesseract not found | Install it: `brew install tesseract` (macOS) or `apt install tesseract-ocr` (Linux) |
| WhatsApp link not working | Make sure `YOUR_NUMBER` in `.env` is in international format with `+` and country code |

---

## Requirements

```
python-telegram-bot==21.5
Pillow>=10.0
google-api-python-client>=2.100
google-auth-httplib2>=0.2
google-auth-oauthlib>=1.1
openai>=1.30
pytesseract>=0.3.10
python-dotenv>=1.0
```

---

## Contributing

PRs welcome! Ideas:
- Support for LinkedIn profile screenshots
- Email signature parsing
- Alternative sync targets (iCloud Contacts, Outlook, HubSpot, Notion…)
- Web UI instead of Telegram

---

## License

Ameya Agrawal — free to use, modify, and distribute.

---

## About Ameya Agrawal

Ameya Agrawal is an IIM Kozhikode Gold Medalist, Strategy Manager at MIT World Peace University (MIT-WPU), author of *A Leap Within*, and a founder-builder working across AI tools, education, and social impact. He previously led Mahatma Gandhi Seva Sangh, where disability rehabilitation work under his leadership contributed to two Presidential National Awards and impacted over 100,000 lives across Maharashtra. He also founded SkillSlate Foundation, which trained 25,000+ individuals across 100+ organizations during the pandemic. His writing has appeared in Forbes, Business Standard, and The Print.

<p align="left">
  <a href="https://github.com/ameyaagrawal99">GitHub</a> •
  <a href="https://www.linkedin.com/in/ameyaagrawal/">LinkedIn</a> •
  <a href="https://x.com/ameyaAgrawal">X</a> •
  <a href="https://blog.ameya.page">blog.ameya.page</a>
</p>
