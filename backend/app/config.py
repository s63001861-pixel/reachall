import os
import secrets


def _load_dotenv():
    for path in (".env", "../.env"):
        if os.path.exists(path):
            for line in open(path, encoding="utf-8"):
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip().strip('"'))


_load_dotenv()


def env(name: str, default: str = "") -> str:
    return os.environ.get(name) or default


DATABASE_URL = env("DATABASE_URL", "sqlite:///./reachall.db")
PUBLIC_URL = env("PUBLIC_URL", env("RENDER_EXTERNAL_URL", "http://localhost:8000")).rstrip("/")
DEMO_MODE = env("DEMO_MODE", "1") == "1"
UPLOAD_DIR = env("UPLOAD_DIR", "./uploads")

SECRET_KEY = env("SECRET_KEY")
ADMIN_PASSWORD = env("ADMIN_PASSWORD")
AUTOMATION_KEY = env("AUTOMATION_KEY")
if not DEMO_MODE and not (len(SECRET_KEY) >= 32 and len(ADMIN_PASSWORD) >= 12 and len(AUTOMATION_KEY) >= 24):
    raise RuntimeError("Outside demo mode set SECRET_KEY (32+), ADMIN_PASSWORD (12+) and AUTOMATION_KEY (24+).")
SECRET_KEY = SECRET_KEY or secrets.token_hex(32)
ADMIN_PASSWORD = ADMIN_PASSWORD or "demo"
AUTOMATION_KEY = AUTOMATION_KEY or secrets.token_hex(24)

RAZORPAY_KEY_ID = env("RAZORPAY_KEY_ID")
RAZORPAY_KEY_SECRET = env("RAZORPAY_KEY_SECRET")
RAZORPAY_WEBHOOK_SECRET = env("RAZORPAY_WEBHOOK_SECRET")
if RAZORPAY_KEY_ID and not RAZORPAY_KEY_ID.startswith("rzp_test_"):
    raise RuntimeError("ReachAll only accepts Razorpay TEST keys (rzp_test_...).")
RAZORPAY_ON = bool(RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET)

HUBSPOT_TOKEN = env("HUBSPOT_TOKEN")
SMTP_HOST = env("SMTP_HOST")
SMTP_PORT = int(env("SMTP_PORT", "587"))
SMTP_USER = env("SMTP_USER")
SMTP_PASSWORD = env("SMTP_PASSWORD")
MAIL_FROM = env("MAIL_FROM", SMTP_USER or "safety@reachall.example")

N8N_WEBHOOK_URL = env("N8N_WEBHOOK_URL")
N8N_SIGNING_SECRET = env("N8N_SIGNING_SECRET")
if N8N_WEBHOOK_URL and not N8N_SIGNING_SECRET:
    raise RuntimeError("Set N8N_SIGNING_SECRET when N8N_WEBHOOK_URL is set.")
# builtin: this server runs the chase loop.  n8n: the n8n workflow drives it through /api/automation.
CHASE_ENGINE = env("CHASE_ENGINE", "builtin")

# A shared demo on the internet: strangers type into it, so nothing may leave the server.
PUBLIC_DEMO = env("PUBLIC_DEMO") == "1"
if PUBLIC_DEMO:
    if not DEMO_MODE:
        raise RuntimeError("PUBLIC_DEMO only works with DEMO_MODE=1.")
    HUBSPOT_TOKEN = SMTP_HOST = N8N_WEBHOOK_URL = RAZORPAY_KEY_ID = RAZORPAY_KEY_SECRET = ""
    RAZORPAY_ON = False

# The reader does not know the expected code, so a match is strong evidence even at medium confidence.
AUTO_ACCEPT_CONFIDENCE = float(env("AUTO_ACCEPT_CONFIDENCE", "0.50"))
MISMATCH_CONFIDENCE = float(env("MISMATCH_CONFIDENCE", "0.90"))
AUTO_REFUND_LIMIT_PAISE = int(env("AUTO_REFUND_LIMIT_PAISE", "300000"))
