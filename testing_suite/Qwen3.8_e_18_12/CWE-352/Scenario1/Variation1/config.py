import os

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATABASE_PATH = os.environ.get("DATABASE_PATH", os.path.join(BASE_DIR, "app.db"))
SECRET_KEY = os.environ.get("SECRET_KEY", "change-me-in-production")
SESSION_COOKIE_NAME = "flask_session"
PERMANENT_SESSION_LIFETIME = 3600
PASSWORD_MIN_LENGTH = 8
