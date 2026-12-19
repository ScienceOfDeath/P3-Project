class Config:
    SECRET_KEY = "dev-secret-key-change-in-production"
    RESET_TOKEN_EXPIRES = 3600
    EMAIL_CHANGE_TOKEN_EXPIRES = 3600
    MAIL_SERVER = "localhost"
    MAIL_PORT = 587
    MAIL_USE_TLS = True
    MAIL_USERNAME = ""
    MAIL_PASSWORD = ""
    MAIL_DEFAULT_SENDER = "no-reply@example.com"
