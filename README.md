<div align="center">

# 🚨 Quote Rescue 💸

### *The Closer — Your Human-in-the-Loop AI Revenue Agent*

**Stop leaving money in "Read" emails — and stop letting rogue AI hand out imaginary discounts.** 🤖🛑

Sync stalled quotes, kick inbox noise out before spending a single AI token, lock every price in SQLite, verify replies against your real policy docs, and approve every single email before it flies.

<p>
  <img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python" />
  <img src="https://img.shields.io/badge/uv-Blazing%20Fast-DE5FE9?style=flat-square&logo=uv&logoColor=white" alt="uv" />
  <img src="https://img.shields.io/badge/FastAPI-Backend-009688?style=flat-square&logo=fastapi&logoColor=white" alt="FastAPI" />
  <img src="https://img.shields.io/badge/SQLite-Price%20Lock-003B57?style=flat-square&logo=sqlite&logoColor=white" alt="SQLite" />
  <img src="https://img.shields.io/badge/ChromaDB-Local%20RAG-FF6F00?style=flat-square" alt="ChromaDB" />
  <img src="https://img.shields.io/badge/Gemini%20API-AI%20Pipeline-4285F4?style=flat-square&logo=googlegemini&logoColor=white" alt="Gemini API" />
  <img src="https://img.shields.io/badge/Alpine.js%20%2B%20Tailwind-UI-38B2AC?style=flat-square&logo=tailwindcss&logoColor=white" alt="Tailwind CSS" />
</p>

[✨ Core Features](#-core-features) · [🗺️ How It Works](#️-how-it-works) · [🚀 Quick Start](#-quick-start) · [🎮 60-Second Demo](#-try-it-in-60-seconds-demo-mode) · [📧 Gmail Setup](#-connecting-gmail-path-a) · [🛣️ Routes](#️-application-routes)

</div>

---

## 🤔 Why Quote Rescue?

Ever sent a great quote and then heard... *crickets*? 🦗  
Or worse—replied in a rush and accidentally shaved off margin you didn't mean to lose?

Most AI inbox tools try to be cowboys 🤠 and auto-reply with hallucinated numbers. **Quote Rescue** puts **two human checkpoints** between your inbox and your customer:

| 😱 The Usual Way | 😎 The Quote Rescue Way |
| --- | --- |
| AI reads your whole inbox (including pizza polls) | **Single-label isolation** + local noise filter = **0 tokens wasted** on junk |
| LLM guesses prices & "helpfully" offers discounts | **SQLite minor-unit price locks** (`locked_price_minor`) — zero AI math |
| Mystery replies with made-up terms | **Evidence cards + page-numbered ChromaDB RAG** citations |
| Sends emails while you aren't looking | **Approve button stays locked** until you acknowledge any policy warning |

---

## ✨ Core Features

### 📥 3 Flexible Intake Paths
- **Path A — Gmail Label Sync (IMAP) 📧:** Connects strictly to **one** Gmail label using a 16-character Google App Password. Skip already-imported emails, discover existing labels, and create new labels right from the UI.
- **Path B — 12-Case Founder Demo 🎮:** One-click playground that seeds **4 Solar/Battery SKUs**, indexes `Commercial_Terms_2026.pdf` into Local RAG, and stages **12 realistic test emails** (discount asks, expired quotes, below-cost requests, prompt injections, and inbox noise).
- **Path C — Offline Upload & Catalog URL 📂:** Drop quote `.pdf` and `.eml` files, import emails/catalogs via `.csv` / `.xlsx` / `.xls`, or pull rows from a public supplier URL. Edit everything inline before saving to SQLite.

### 🛡️ Human Gate #1 — The Bouncer (Pre-AI Triage)
- Inspect every staged email **locally** before anything touches an LLM.
- Automatically flags and unchecks likely noise (`newsletter`, `lunch`, `unsubscribe` in the subject or body) with a `noise?` badge.
- Unchecked emails **never leave your computer** and burn **zero AI tokens**. 🪙
- Collapsible **Runs** history drawer logs analyzed vs. excluded counts plus exact item snapshots for each run.

### ⚖️ Human Gate #2 — Business Ground (Review Queue)
- Every analyzed quote shows its **SQLite-locked price**, issue date, expiry date, and status bucket.
- **🧾 Extracted Evidence Card:** Source excerpt, buyer objection/ask, and anchored PDF filename + version note.
- **📚 Matched Local RAG Policies Card:** Relevant policy excerpts from offline ChromaDB with doc name and page number.
- **🚨 Warning Acknowledgment Lock:** If a `policy_warning` fires, the **Approve** button refuses to unlock until you check `I acknowledge warning (...)`.
- **Full Control:** Edit drafts inline, then **Save Edit**, **Snooze 3d**, **Delete**, or **Approve** (with an optional **Send reply via Gmail SMTP on Approve** toggle).

### 🗄️ Master Price Catalog, Rules & Local RAG Vault
- **Master Price Catalog (SQLite):** Add, update, and archive SKUs (`item_code`, `name`, `base_cost`, `selling_price`, `currency`, `reason`) with automatic price snapshot logging.
- **Deterministic Numeric Rules:** Tune thresholds like `expiry_warning_days` (default: `25` on a 30-day quote baseline).
- **Offline Policy RAG Vault:** Upload `.pdf`, `.txt`, or `.md` policy docs straight into local ChromaDB, track chunk counts, and remove outdated docs anytime.

### 🧾 Immutable Audit Ledger & CSV Export
- Every edit, rule tweak, approval, and action is logged with UTC timestamp, actor, action, entity type/ID, and reason/detail.
- Hit **Export CSV** (`/api/history/export.csv`) whenever you need a clean spreadsheet trail.

### ⚙️ Built-In `.env` Manager & Light/Dark Theme
- **Account & `.env` View (`/#account`):** Verify Gmail IMAP credentials, manage labels, and save `GEMINI_API_KEY` + `GEMINI_MODEL` directly into `.env` — no manual dotfile gymnastics required.
- **🌓 Light / Dark Mode:** Persistent theme switcher (`localStorage`) powered by CSS variables, Tailwind CSS, and Alpine.js v3.

---

## 🗺️ How It Works

```mermaid
flowchart LR
    subgraph Intake["📥 3 Intake Paths"]
        A["Path A: Single Gmail Label (IMAP)"]
        B["Path B: 12-Case Founder Demo"]
        C["Path C: PDF / EML / CSV / XLSX / URL"]
    end

    A --> G1["🛡️ Human Gate #1<br/>Noise Filter Checklist"]
    B --> G1
    C --> G1

    G1 -->|"Unchecked (noise)"| X["🗑️ Stays Local<br/>0 AI Tokens Spent"]
    G1 -->|"Checked quotes"| AI["🤖 AI Pipeline<br/>OpenAI Agents SDK + Gemini"]

    AI --> DB[("🗄️ SQLite<br/>Price Lock & Rules")]
    AI --> RAG[("📚 ChromaDB<br/>Local Policy RAG")]

    DB --> G2["⚖️ Human Gate #2<br/>Business Ground Review"]
    RAG --> G2

    G2 -->|"Policy warning?"| ACK["☑️ Explicit Warning<br/>Acknowledgment"]
    ACK --> APPR["✍️ Edit & Approve"]
    G2 -->|"All clear"| APPR

    APPR -->|"Optional toggle"| SMTP["📤 Gmail SMTP Reply"]
    APPR --> AUD[("🧾 Immutable Audit Ledger<br/>+ CSV Export")]
```

### 🏷️ Quote Status Buckets

| Bucket | Emoji | What It Means |
| --- | :---: | --- |
| `Discount Requested` | 💸 | Buyer is angling for a price cut or concession |
| `Expired - Renewal Needed` | ⌛ | Quote is past its validity window and needs refreshing |
| `Margin Review Needed` | 📉 | Quote or ask puts your cost/margin floor in danger |
| `Expiring Soon` | ⏰ | Crossed your configured `expiry_warning_days` threshold |
| `No Response Found` | 👻 | Buyer has gone quiet after receiving the quote |
| `Needs Nudge` | 👋 | Active quote stalled and ready for a polite follow-up |
| `Blocked (Prompt Injection)` | 🦠 | Sneaky prompt-injection text caught and quarantined |

---

## 🧰 Prerequisites

- **Python** `3.11+` 🐍
- **[uv](https://docs.astral.sh/uv/)** for lightning-fast environment & dependency management ⚡
- **Gemini API Key** (free tier works!) from Google AI Studio 🔑
- **Optional:** A Gmail account with **2-Step Verification** enabled (only needed for Path A sync & SMTP replies)

---

## 🚀 Quick Start

### 1. Clone the repo
```bash
git clone [https://github.com/pragatibhadoriya91-design/quote-rescue.git](https://github.com/pragatibhadoriya91-design/quote-rescue.git)
cd quote-rescue
```

### 2. Install dependencies with `uv`
```bash
uv sync
```

### 3. Add your `.env` config
Create a `.env` file in the project root:
```env
GEMINI_API_KEY=your_gemini_api_key_here
GEMINI_MODEL=your_preferred_gemini_model
```

> 💡 **Hate editing dotfiles?** Boot the app first and fill in your **Gemini API key**, **model**, **Gmail address**, **16-char App Password**, and **active label** right inside the **Account & `.env`** tab!

### 4. Fire it up! 🔥
```bash
uv run uvicorn src.my_project.app:app --reload --port 8000
```

Now open **[http://127.0.0.1:8000](http://127.0.0.1:8000)** in your browser and rescue some revenue. 💰

---

## 🎮 Try It in 60 Seconds (Demo Mode)

Want the full experience without connecting Gmail?

1. Make sure `GEMINI_API_KEY` is saved (in `.env` or via **Account & `.env`**).
2. In **Intake & Gate #1**, click **Load Demo Data into Gate #1** *(Path B)*.
   - Seeds **4 Solar/Battery SKUs** into SQLite.
   - Indexes **`Commercial_Terms_2026.pdf`** into Local RAG.
   - Stages **12 realistic test emails**.
3. Check the **Human Gate #1** list — watch newsletters and lunch polls get auto-unchecked with `noise?` badges.
4. Click **Run AI Pipeline on Checked Quotes →**.
5. Jump to **Business Ground** to filter buckets, read evidence excerpts & RAG citations, acknowledge warnings, tweak drafts, and click **Approve**.
6. Visit **Catalog & Vault** to inspect SKU updates, RAG chunks, and the **Immutable Audit Ledger** (or download the CSV!).

---

## 📧 Connecting Gmail (Path A)

Quote Rescue **never** asks for your main Google password and **never** snoops around your full inbox.

1. Turn on **2-Step Verification** in your Google account.
2. Create a **16-character Google App Password** at `myaccount.google.com/apppasswords`.
3. Open **Path A** on **Intake & Gate #1** (or head to **Account & `.env`**).
4. Paste your Gmail address, 16-char App Password, and the **one** label to sync (e.g., `QuoteRescue` or `Sales/Quotes`).
5. Leave **Create this label in Gmail automatically if missing** checked if you want the app to make it for you, then hit **Connect Gmail & Save to `.env`**.
6. Click **Sync Label** to pull quotes into Gate #1.

---

## 📂 Offline File Uploads (Path C)

Working offline or testing supplier sheets? Drop them right in:

- **Quotes & Emails:** `.pdf`, `.eml`, `.csv`, `.xlsx`, `.xls`
- **Catalog Import:** `.csv`, `.xlsx`, `.xls`, or a public supplier URL *(editable table preview before SQLite save)*
- **Policy Vault Docs:** `.pdf`, `.txt`, `.md` *(indexed directly into local ChromaDB)*

---

## 🛣️ Application Routes

<details>
<summary><strong>👇 Click to expand all 17 routes</strong></summary>

| Method | Route | Purpose |
| --- | --- | --- |
| `GET` | `/?tab=intake\|queue\|vault` | Workspace views (supports `&status=` and `&session_id=`) |
| `GET` | `/api/history/export.csv` | Export the immutable audit ledger as CSV |
| `POST` | `/intake/gmail` | Sync emails from the configured Gmail label into Gate #1 |
| `POST` | `/intake/demo` | Seed the 12-case founder demo into SQLite, RAG, and Gate #1 |
| `POST` | `/intake/upload` | Stage `.pdf`, `.eml`, `.csv`, `.xlsx`, `.xls` uploads or scrape a catalog URL |
| `POST` | `/intake/catalog/save` | Confirm staged catalog rows into SQLite |
| `POST` | `/intake/analyze` | Run the AI pipeline strictly on Gate #1 checked emails |
| `POST` | `/queue/{thread_id}/action` | Apply `save_edit`, `snoozed`, `deleted`, or `approved` (+ optional SMTP send) |
| `POST` | `/vault/product` | Create/update a catalog SKU and log a price snapshot |
| `POST` | `/vault/product/{item_code}/archive` | Archive an active catalog SKU |
| `POST` | `/vault/policy-rule` | Update numeric rules (e.g., `expiry_warning_days`) |
| `POST` | `/vault/policy/upload` | Index a policy doc (`.pdf`, `.txt`, `.md`) into local ChromaDB |
| `POST` | `/vault/policy/{doc_name}/archive` | Remove an indexed policy doc from Local RAG |
| `POST` | `/settings/gmail/connect` | Verify IMAP login and persist Gmail credentials + label to `.env` |
| `POST` | `/settings/gmail/test` | Test Gmail connection and refresh discovered labels |
| `POST` | `/settings/gmail/disconnect` | Clear saved Gmail credentials from `.env` |
| `POST` | `/settings/gmail/label` | Add/create a Gmail label and optionally set it as default |
| `POST` | `/settings/ai` | Save `GEMINI_API_KEY` and `GEMINI_MODEL` to `.env` |

</details>

---

## 📁 Project Structure

```text
quote-rescue/
├── src/
│   └── my_project/          # FastAPI app, routes, agents, SQLite & RAG modules
├── data/                    # Runtime SQLite DB, ChromaDB index & local files
├── pyproject.toml           # Project metadata & uv-managed dependencies
├── .env                     # Local secrets & Gemini config (keep out of Git! 🤫)
└── README.md                # You are here
```

> ⚠️ Double-check that `.env` and `data/` (if containing real customer quotes or databases) are listed in `.gitignore`.

---

## 🔒 Safety & Privacy Guardrails

- **Single-label isolation:** IMAP sync only ever touches the one Gmail label you pick.
- **Zero-leak pre-AI triage:** Unchecked noise stays strictly on your machine.
- **Deterministic price locks:** Prices live in SQLite minor units — not in LLM vibes.
- **Prompt-injection quarantine:** Suspicious instructions land straight in `Blocked (Prompt Injection)`.
- **Mandatory warning acknowledgment:** Risky quotes keep **Approve** disabled until you explicitly tick the box.
- **Full audit trail:** Every action is stamped into the immutable ledger with CSV export.

---

## 🛠️ Troubleshooting

| 😬 Symptom | 🔧 Quick Fix |
| --- | --- |
| **Gmail login rejected** | Use a **16-character Google App Password** (with 2-Step Verification on) — not your regular password. |
| **`GEMINI_API_KEY` missing banner** | Save your key in **Account & `.env`** (or root `.env`) before clicking **Run AI Pipeline on Checked Quotes →**. |
| **`uv` can't find packages** | Run `uv sync` and `uv run uvicorn ...` from the repo root (where `pyproject.toml` lives). |
| **Business Ground looks empty** | Reset the filter pill to `ALL` and make sure you analyzed checked emails from **Intake & Gate #1**. |

---

## 🤝 Contributing

Found a bug or have an idea to make Quote Rescue even sharper? Issues and PRs are always welcome — open an issue first for bigger changes so we can plan it cleanly.

---

<div align="center">

**Built for founders who like closing deals *and* keeping their margins.** 🥂  
If Quote Rescue saved a stalled quote, drop a ⭐ on the repo!

</div>
