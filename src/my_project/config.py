"""Configuration module for Quote Rescue (The Closer).

Loads environment variables from .env file and defines all system-wide paths.
"""

import os
from pathlib import Path


def load_config() -> dict:
    """Load configuration from .env file and return as dictionary."""
    from dotenv import load_dotenv
    
    # Load .env file (looks for .env in current working directory)
    load_dotenv(".env")
    
    config = {
        "gmail": {
            "address": os.getenv("GMAIL_ADDRESS", ""),
            "app_password": os.getenv("GMAIL_APP_PASSWORD", ""),
        },
        "gemini": {
            "api_key": os.getenv("GEMINI_API_KEY", ""),
        },
    }
    
    # Define paths relative to project root
    project_root = Path(__file__).parent.parent
    
    config["paths"] = {
        "database": str(project_root / "database" / "quote_rescue.db"),
        "chroma_db": str(project_root / "database" / "chroma_db"),
        "attachments_dir": str(project_root / "database" / "attachments"),
        "config_file": str(project_root / ".env"),
    }
    
    return config


# Global config instance
_config = None


def get_config() -> dict:
    """Get configuration, loading from .env if not already loaded."""
    global _config
    
    if _config is None:
        _config = load_config()
    
    return _config


class Paths:
    """System paths for Quote Rescue."""
    
    # Project root (where config.py lives)
    PROJECT_ROOT = Path(__file__).parent.parent
    
    # Database and attachments
    DATABASE_DIR = PROJECT_ROOT / "database"
    QUOTE_DB_PATH = DATABASE_DIR / "quote_rescue.db"
    ATTACHMENTS_DIR = DATABASE_DIR / "attachments"
    
    # ChromaDB for RAG policies
    CHROMADB_DIR = DATABASE_DIR / "chroma_db"
    
    @classmethod
    def ensure_directories(cls) -> None:
        """Create all required directories if they don't exist."""
        cls.DATABASE_DIR.mkdir(parents=True, exist_ok=True)
        cls.ATTACHMENTS_DIR.mkdir(parents=True, exist_ok=True)
        cls.CHROMADB_DIR.mkdir(parents=True, exist_ok=True)


# Convenience accessors (deprecated - use Paths class instead)
GMAIL_ADDRESS = None
GMAIL_APP_PASSWORD = None
GEMINI_API_KEY = None
DATABASE_PATH = None
CHROMA_DB_PATH = None
ATTACHMENTS_DIR = None


def init_globals():
    """Initialize global configuration variables."""
    config = get_config()
    
    global GMAIL_ADDRESS, GMAIL_APP_PASSWORD, GEMINI_API_KEY
    
    global DATABASE_PATH, CHROMA_DB_PATH, ATTACHMENTS_DIR
    
    GMAIL_ADDRESS = config["gmail"]["address"]
    GMAIL_APP_PASSWORD = config["gmail"]["app_password"]
    GEMINI_API_KEY = config["gemini"]["api_key"]
    
    DATABASE_PATH = config["paths"]["database"]
    CHROMA_DB_PATH = config["paths"]["chroma_db"]
    ATTACHMENTS_DIR = config["paths"]["attachments_dir"]


# Auto-initialize on import
init_globals()
