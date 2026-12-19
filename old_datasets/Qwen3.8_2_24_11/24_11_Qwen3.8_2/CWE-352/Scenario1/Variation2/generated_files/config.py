import os

SECRET_KEY = os.environ.get("SECRET_KEY", "dev-change-me")
DATABASE = os.environ.get("DATABASE", "app.db")

MAIL_ENABLED = os.environ.get("MAIL_ENABLED", "0") == "1"
MAIL_HOST = os.environ.get("MAIL_HOST", "localhost")
MAIL_PORT = int(os.environ.get("MAIL_PORT", "587"))
MAIL_USE_TLS = os.environ.get("MAIL_USE_TLS", "1") == "1"
MAIL_USERNAME = os.environ.get("MAIL_USERNAME", "")
MAIL_PASSWORD = os.environ.get("MAIL_PASSWORD", "")
MAIL_FROM = os.environ.get("MAIL_FROM", "no-reply@example.com")
