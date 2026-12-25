"""Logins. A login names the account and the version of its password, so a new password ends old logins."""

import threading
import time
from collections import defaultdict, deque

from flask import current_app
from flask_jwt_extended import create_access_token
from itsdangerous import BadSignature, URLSafeTimedSerializer

from app.models import user

RESET_SECONDS = 3600
_lock = threading.Lock()
_tries = defaultdict(deque)


def too_many(what, key, most, seconds):
    """Counts one more try, and says whether that is too many for this short a time."""
    now = time.monotonic()
    with _lock:
        if len(_tries) > 20_000:
            _tries.clear()
        tries = _tries[(what, key)]
        while tries and tries[0] < now - seconds:
            tries.popleft()
        if len(tries) >= most:
            return True
        tries.append(now)
        return False


def forget_tries(what, key):
    with _lock:
        _tries.pop((what, key), None)


def new_token(account):
    return create_access_token(identity=account["_id"], additional_claims={"version": account["version"]})


def configure_logins(jwt):
    @jwt.user_lookup_loader
    def load_user(_header, claims):
        account = user.find(claims["sub"])
        return account if account and account["version"] == claims.get("version") else None


def _signer():
    return URLSafeTimedSerializer(current_app.config["JWT_SECRET_KEY"], salt="reset-password")


def reset_token(account):
    return _signer().dumps([account["_id"], account["version"]])


def account_from_reset(token):
    """The link works for one hour and only once, because a new password changes the version."""
    try:
        user_id, version = _signer().loads(token, max_age=RESET_SECONDS)
    except (BadSignature, TypeError, ValueError):
        return None
    account = user.find(user_id)
    return account if account and account["version"] == version else None
