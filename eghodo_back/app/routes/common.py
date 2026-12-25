from functools import wraps

from flask import request
from flask_jwt_extended import current_user, verify_jwt_in_request


def data_response(data, status=200):
    return {"data": data}, status


def error_response(code, message, status, fields=None):
    error = {"code": code, "message": message}
    if fields:
        error["fields"] = fields
    return {"error": error}, status


def not_found(what):
    return error_response("NOT_FOUND", f"This {what} is not here any more.", 404)


def invalid(**fields):
    return error_response("INVALID", "Check the form.", 422, fields)


def json_body():
    body = request.get_json(silent=True)
    return body if isinstance(body, dict) else {}


def as_text(value):
    """Dates in a form JSON can hold."""
    return value.isoformat() if hasattr(value, "isoformat") else value


def logged_in(action):
    """Every private route gets the account of the person who asks, and uses it in every search."""

    @wraps(action)
    def checked(self, *args, **kwargs):
        verify_jwt_in_request()
        return action(self, current_user, *args, **kwargs)

    return checked


def uploads(most_bytes, name="files"):
    """The uploaded files. Only routes that expect a large file allow one."""
    request.max_content_length = most_bytes
    return [upload for upload in request.files.getlist(name) if upload.filename]
