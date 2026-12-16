# 🎯 Quote Rescue - The Closer

**Human-in-the-Loop AI Assistant for Early-Stage Founders**

A production-ready Python >=3.12 application using `uv` package manager that automates quote generation from Gmail while maintaining critical human checkpoints to prevent autonomous LLM actions.

## ✨ Features

### Core Capabilities
- **Gmail Integration**: Reads incoming email threads with PDF attachments (pypdf extraction)
- **AI-Powered Extraction**: Uses openai-agents library with Gemini Free Tier (`gemini-3.8-flash`) for intelligent quote data extraction
- **Business Rule Engine**: Pure Python math calculations for expiration tracking, discount detection, and status buckets
- **RAG Policy Knowledge Base**: ChromaDB-based semantic search for company rules/policies matching
- **Dual Human Checkpoints**: 
  - CP1: Validate AI-extracted outputs before drafting
  - CP2: Approve final reply before sending via Gmail SMTP

### Database Architecture
- SQLAlchemy ORM with SQLite backend (`quote_rescue.db`)
- Models: Product, Quote, ReviewLog
- Soft delete support for products
- Audit trail logging for all review actions

## 📋 Requirements

- Python >= 3.12
- uv package manager
- Gmail account with IMAP/SMTP access
- Gemini API key (Free Tier)

## 🚀 Quick Start

### 1. Clone and Setup

```bash
cd "d:\ML\Quote Rescue"
uv sync
```

### 2. Configure Environment

Copy the example environment file and fill in your credentials:

```bash
cp .env.example .env
```

Edit `.env` with your values:

```ini
GEMINI_API_KEY=your_gemini_api_key_here
GMAIL_ADDRESS=your_email@gmail.com
GMAIL_APP_PASSWORD=your_app_password_here
```

### 3. Run the Application

Launch the Streamlit UI:

```bash
uv run --env-file .env streamlit run my_project/ui/app.py
```

The UI will open at `http://localhost:8501` by default.

## 📁 Project Structure

```
d:\ML\Quote Rescue/
├── config.toml              # Configuration settings
├── pyproject.toml          # Python project metadata and dependencies
├── README.md               # This file
├── .env.example            # Environment variables template
├── src/
│   └── my_project/
│       ├── __init__.py
│       ├── config.py       # Centralized configuration management
│       │
│       ├── db/             # Database layer (SQLAlchemy)
│       │   ├── __init__.py
│       │   ├── db.py       # Database operations, upsert_product(), archive_product()
│       │   └── models.py   # SQLAlchemy ORM models: Product, Quote, ReviewLog
│       │
│       ├── ingestion/      # Email processing and PDF extraction
│       │   ├── gmail_label.py    # IMAP/SMTP integration
│       │   └── excel_prices.py   # Excel price sheet parser (JSON staging)
│       │
│       ├── core/           # Business logic and AI agents
│       │   ├── rules.py        # Pure Python business rule calculations
│       │   └── agents.py       # openai-agents library integration (Gemini Free Tier)
│       │
│       ├── rag/            # RAG Policy Knowledge Base
│       │   └── policy_rag.py   # ChromaDB semantic search for company policies
│       │
│       ├── schemas/        # Pydantic v2 validation schemas
│       │   └── schemas.py     # GmailEmail, ReplyRequest, ExtractedQuote models
│       │
│       └── ui/             # Streamlit user interface
│           └── app.py        # Three-tab UI with dual human checkpoints
│
├── data/                   # Sample data files
│   └── sample/
│       ├── sample_prices.xlsx      # 8 product items for testing
│       ├── sample_policies.md      # Company rules and policies
│       └── sample_emails.csv       # 6 test email threads with quotes
│
├── tests/                  # Unit and integration tests
│   └── test_core.py        # Tests for db operations, rules engine, guardrails
│
└── quote_rescue.db         # SQLite database (created on first run)
```

## 🔐 Security & Guardrails

### Critical Safety Measures

1. **No Autonomous LLM Actions**: All AI agents require human approval before any action
2. **Price Output Validation**: Regex guardrail ensures AI only outputs prices in format `₹X,XXX` or `INR X000`
3. **Prompt Injection Protection**: Input sanitization on all user-facing prompts
4. **Dual Human Checkpoints**: 
   - CP1: Extractor output validation before drafting
   - CP2: Final reply approval before sending

### Gmail Security

- App passwords required (not main account password)
- IMAP/SMTP only for quote processing
- No automatic replies without human confirmation

## 🧪 Testing

Run the test suite with pytest:

```bash
uv run pytest tests/test_core.py -v
```

Tests cover:
- Database operations (upsert_product, archive_product, log_review_action)
- Business rule calculations (expiration tracking, status buckets)
- Output guardrails (price format validation)

## 📊 Database Schema

### Product Model
```sql
CREATE TABLE product (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_code TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    base_cost_minor INTEGER DEFAULT 0,
    selling_price_minor INTEGER DEFAULT 0,
    currency TEXT DEFAULT 'INR',
    default_validity_days INTEGER DEFAULT 30,
    is_active BOOLEAN DEFAULT 1,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
)
```

### Quote Model
```sql
CREATE TABLE quote (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    thread_id TEXT UNIQUE NOT NULL,      -- Gmail IMAP UID
    client_name TEXT,
    client_email TEXT,
    subject TEXT,
    item_code TEXT,
    locked_price_minor INTEGER DEFAULT 0,
    currency TEXT DEFAULT 'INR',
    issue_date DATE,
    expiry_date DATE,
    status_bucket TEXT DEFAULT 'Needs Nudge',
    extracted_evidence TEXT,              -- JSON blob of AI extraction
    matched_policies TEXT,                -- JSON array of policy matches
    draft_followup TEXT,                  -- AI-generated draft reply
    policy_warning TEXT,                  -- Policy violation warnings
    review_state TEXT DEFAULT 'pending'   -- pending/approved/snoozed/deleted
)
```

### ReviewLog Model (Audit Trail)
```sql
CREATE TABLE review_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    quote_id INTEGER NOT NULL,            -- Foreign key to quote.thread_id
    entity_type TEXT NOT NULL,            -- 'quote' or 'product'
    entity_id TEXT NOT NULL,              -- thread_id or item_code
    action TEXT NOT NULL,                 -- Action description
    old_value TEXT,                       -- Previous value (if applicable)
    new_value TEXT,                       -- New value (if applicable)
    timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
)
```

## 🤖 AI Agent Architecture

### ExtractorAgent
- **Purpose**: Extract quote data from email body and PDF attachments
- **Model**: `gemini-3.8-flash` (Gemini Free Tier)
- **Output**: `ExtractedQuote` schema with thread_id, client_name, locked_price_minor, policy_warning

### DraftingAgent  
- **Purpose**: Generate professional reply emails based on extracted data and company policies
- **Model**: `gemini-3.8-flash` (Gemini Free Tier)
- **Output**: Plain text email draft (validated by OutputGuardrail)

### Guardrails
- **InputGuardrail**: Checks for prompt injection attempts in user inputs
- **OutputGuardail**: Validates AI output contains properly formatted prices before human review

## 📧 Gmail Integration Details

### IMAP Configuration
- Server: `imap.gmail.com`
- Port: 993 (SSL)
- Folder: `[Gmail]/INBOX`

### SMTP Configuration  
- Server: `smtp.gmail.com`
- Port: 587 (TLS)
- Authentication: App password from `.env`

### Email Processing Flow
1. Scan inbox for unread emails with "RFQ" or "Quote" in subject
2. Extract PDF attachments using pypdf library
3. Parse email body and attachment text
4. Pass combined content to ExtractorAgent
5. Store extracted quote in database with Gmail IMAP UID

## 🔄 Business Rule Engine (rules.py)

### Expiration Status Buckets
- **Valid**: Quote within validity period (> 0 days elapsed, <= validity_days)
- **Expiring Soon**: Quote expiring within next 7 days
- **Expired**: Quote past expiry date

### Discount Detection
- Automatic detection of price reductions from catalog prices
- Flags discounts >15% for manager review

## 📝 Sample Data Usage

The `data/sample/` directory contains test data for development:

```bash
# Load sample products into database
uv run python -c "from my_project.db.db import upsert_product; from my_project.db.models import Product; session = next(iter(get_session())); [upsert_product(session, item_code=row['Item Code'], name=row['Product Name'], base_cost_minor=int(row['Catalog Price (INR)')//2, selling_price_minor=int(row['Catalog Price (INR)']), currency='INR', default_validity_days=int(row['Validity Days'])) for row in pd.read_excel('data/sample/sample_prices.xlsx').to_dict(orient='records')]"

# Load sample policies to RAG
uv run python -c "from my_project.rag.policy_rag import add_policies; add_policies(open('data/sample/sample_policies.md').read())"

# Process sample emails (requires Gmail setup)
```

## 🛠️ Development Guidelines

### Code Style
- Follow PEP 8 with black formatter
- Type hints for all functions
- Docstrings for public APIs

### Testing Requirements
- Unit tests for all business logic modules
- Integration tests for database operations  
- Guardrail validation tests

### CI/CD Setup (Recommended)
```toml
# pyproject.toml testing section
[tool.pytest.ini_options]
testpaths = ["tests"]
python_files = "test_*.py"
addopts = "-v --tb=short"
```

## 📈 Performance Considerations

- ChromaDB embeddings cached locally (all-MiniLM-L6-v2 CPU)
- SQLite WAL mode for concurrent access
- SQLAlchemy connection pooling
- Gmail IMAP UID caching to avoid re-scanning threads

## 🔧 Troubleshooting

### Common Issues

**"ImportError: No module named 'my_project'"**
```bash
uv sync
```

**Gmail authentication failed**
- Verify 2FA is enabled on your Google account
- Generate new App Password in Google Account settings
- Ensure IMAP access is enabled

**ChromaDB vector search slow**
- Check disk I/O performance
- Consider increasing embedding batch size in `policy_rag.py`

## 📄 License

MIT License - See LICENSE file for details

## 👥 Support

For issues or questions:
1. Check existing GitHub Issues
2. Review documentation in this README
3. Contact the development team

---

**Built with ❤️ using Python >=3.12, uv, SQLAlchemy, Streamlit, and openai-agents library**
