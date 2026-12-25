import os
from datetime import timedelta
from pathlib import Path
from urllib.parse import quote_plus, urlsplit

ROOT = Path(__file__).resolve().parents[2]
MEGABYTE = 1024 * 1024


def _secret(name, overrides):
    value = overrides.get(name) or os.getenv(name)
    if not value or len(value) < 32:
        raise RuntimeError(f"{name} is missing or shorter than 32 characters. Run setup.ps1 first.")
    return value


def mongo_address(uri, username, password):
    """Fill in the name and password. Signs such as @ in a password would break the address."""
    if "<" not in uri:
        return uri
    if not username or not password:
        raise RuntimeError("Fill in MONGO_USERNAME and MONGO_PASSWORD in the .env file first.")
    return uri.replace("<db_username>", quote_plus(username)).replace("<db_password>", quote_plus(password))


def load_config(app, overrides=None):
    overrides = overrides or {}
    data_dir = Path(os.getenv("DATA_DIR") or ROOT / "eghodo_data")
    username = os.getenv("MAIL_USERNAME", "").strip()
    password = os.getenv("MAIL_PASSWORD", "").replace(" ", "")
    public_url = os.getenv("PUBLIC_URL", "http://localhost:5070").rstrip("/")
    app.config.from_mapping(
        HOST=os.getenv("HOST", "127.0.0.1"),
        PORT=int(os.getenv("PORT", "5070")),
        PUBLIC_URL=public_url,
        # Only these names open the app, which stops other sites from pretending to be it.
        TRUSTED_HOSTS=["localhost", "127.0.0.1", urlsplit(public_url).hostname],
        MAX_CONTENT_LENGTH=256 * 1024,
        MAX_FORM_MEMORY_SIZE=256 * 1024,
        MOST_DRAWING_BYTES=300 * MEGABYTE,
        MOST_SCAN_BYTES=4000 * MEGABYTE,
        MOST_PHOTO_BYTES=15 * MEGABYTE,
        MOST_VIDEO_BYTES=300 * MEGABYTE,
        CREATE_INDEXES=True,
        MONGO_URI=mongo_address(
            os.getenv("MONGO_URI", "mongodb://127.0.0.1:27017"),
            os.getenv("MONGO_USERNAME", "").strip(), os.getenv("MONGO_PASSWORD", ""),
        ) if "MONGO_CLIENT" not in overrides else "",
        MONGO_DB=os.getenv("MONGO_DB", "eghodo"),
        JWT_SECRET_KEY=_secret("JWT_SECRET_KEY", overrides),
        JWT_ACCESS_TOKEN_EXPIRES=timedelta(hours=12),
        DATA_DIR=str(data_dir),
        FRONT_DIST=str(ROOT / "eghodo_front" / "dist"),
        BACHS_SECRET_KEY=os.getenv("BACHS_SECRET_KEY", "").strip(),
        BACHS_WEBHOOK_SECRET=os.getenv("BACHS_WEBHOOK_SECRET", "").strip(),
        PRICE_WALKTHROUGH=int(os.getenv("PRICE_WALKTHROUGH", "750000")),
        PRICE_SCAN=int(os.getenv("PRICE_SCAN", "450000")),
        MODELS_DIR=os.getenv("MODELS_DIR", "").strip(),
        LLAMA_SERVER=os.getenv("LLAMA_SERVER", "").strip(),
        LLAMA_PORT=int(os.getenv("LLAMA_PORT", "5071")),
        ANTHROPIC_API_KEY=os.getenv("ANTHROPIC_API_KEY", "").strip(),
        COMFY_URL=os.getenv("COMFY_URL", "http://127.0.0.1:8188").rstrip("/"),
        COMFY_WORKFLOW=os.getenv("COMFY_WORKFLOW", "").strip(),
        MAIL_SERVER=os.getenv("MAIL_SERVER", "smtp.gmail.com"),
        MAIL_PORT=int(os.getenv("MAIL_PORT", "587")),
        MAIL_USE_TLS=os.getenv("MAIL_USE_TLS", "true").strip().lower() in {"1", "true", "yes"},
        MAIL_USERNAME=username,
        MAIL_PASSWORD=password,
        MAIL_DEFAULT_SENDER=os.getenv("MAIL_DEFAULT_SENDER") or username or None,
        MAIL_READY=bool(username and password),
    )  # fmt: skip
    app.config.update(overrides)
