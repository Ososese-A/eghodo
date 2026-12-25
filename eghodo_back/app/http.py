"""Request boundaries: safe headers, plain errors and serving the built website."""

import logging
from pathlib import Path

from flask import jsonify, request, send_from_directory
from pymongo.errors import PyMongoError
from werkzeug.exceptions import HTTPException

# Some Windows computers say that .js files are plain text, and browsers then refuse to run them,
# which leaves an empty page. So the types are fixed here and not looked up on the computer.
FILE_TYPES = {
    ".html": "text/html",
    ".js": "text/javascript",
    ".css": "text/css",
    ".svg": "image/svg+xml",
    ".woff2": "font/woff2",
    ".png": "image/png",
    ".webmanifest": "application/manifest+json",
}


def send_site_file(folder, path):
    # Always the whole file, so that a browser never keeps an old copy with a wrong type.
    return send_from_directory(
        folder,
        path,
        mimetype=FILE_TYPES.get(Path(path).suffix.lower(), "application/octet-stream"),
        conditional=False,
        etag=False,
    )


def configure_http(app):
    app.logger.setLevel(logging.INFO)

    @app.after_request
    def response_headers(response):
        # The walkthrough may be shown inside a developer's own website. Nothing else may.
        framed = request.path.startswith("/w/")
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        if not framed:
            response.headers["X-Frame-Options"] = "DENY"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
            "media-src 'self' blob:; connect-src 'self' data: blob:; worker-src 'self' blob:; font-src 'self' data:; "
            "object-src 'none'; base-uri 'self'; form-action 'self'; "
            + ("frame-ancestors *" if framed else "frame-ancestors 'none'")
        )
        if request.path.startswith("/api/") and "Cache-Control" not in response.headers:
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(HTTPException)
    def http_error(error):
        message = "This file is too large." if error.code == 413 else error.name
        return jsonify(error={"code": error.name.upper().replace(" ", "_"), "message": message}), error.code

    @app.errorhandler(PyMongoError)
    def database_error(error):
        app.logger.error("database_failure kind=%s", type(error).__name__)
        message = "The database is not answering. Check the internet and the MongoDB settings in .env."
        return jsonify(error={"code": "DATABASE_UNAVAILABLE", "message": message}), 503

    @app.errorhandler(Exception)
    def other_error(error):
        app.logger.exception("request_failed path=%s", request.path)
        return jsonify(error={"code": "FAILED", "message": "Something went wrong. Try again."}), 500

    @app.get("/", defaults={"path": ""})
    @app.get("/<path:path>")
    def website(path):
        dist = Path(app.config["FRONT_DIST"])
        if path.startswith("api/"):
            return jsonify(error={"code": "NOT_FOUND", "message": "Not Found"}), 404
        if not (dist / "index.html").exists():
            return "The website is not built yet. Run setup.ps1, then start.ps1.", 503
        if path and (dist / path).is_file():
            answer = send_site_file(dist, path)
            if path.startswith("assets/"):
                # These files have a new name after every change, so a phone may keep them.
                answer.headers["Cache-Control"] = "public, max-age=31536000, immutable"
            return answer
        return send_site_file(dist, "index.html")
