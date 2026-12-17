"""Application configuration and constants."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
UPLOAD_DIR = BASE_DIR / "uploads"
DATA_DIR.mkdir(exist_ok=True)
UPLOAD_DIR.mkdir(exist_ok=True)

APP_NAME = "CampusSphere"
APP_VERSION = "1.0.0"
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{DATA_DIR / 'campussphere.db'}")
SECRET_KEY = os.getenv("SECRET_KEY", "campussphere-super-secret-jwt-key-change-in-prod-2026")
JWT_ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24  # 24 hours

# Institutional Email Domain Restriction (#1)
ALLOWED_EMAIL_DOMAINS = tuple(
    d.strip().lower()
    for d in os.getenv(
        "ALLOWED_EMAIL_DOMAINS",
        "university.edu,campus.edu,bracu.ac.bd,g.bracu.ac.bd,student.edu",
    ).split(",")
    if d.strip()
)

# Default daily late fee rate for overdue technical equipment (#39)
DEFAULT_LATE_FEE_PER_DAY = 5.0
DEFAULT_INITIAL_TOKENS = 500.0
