"""
Where uploads and finished walkthroughs are kept. The browser gets a signed address for each file,
which works for half a day. Nobody can guess an address or change it to reach another company.
"""

import shutil
import uuid
from pathlib import Path

from flask import current_app
from itsdangerous import BadSignature, URLSafeTimedSerializer

ADDRESS_SECONDS = 12 * 3600
TYPES = {
    ".glb": "model/gltf-binary", ".json": "application/json", ".webp": "image/webp", ".jpg": "image/jpeg",
    ".mp4": "video/mp4", ".webm": "video/webm", ".bin": "application/octet-stream",
}  # fmt: skip


def root():
    return Path(current_app.config["DATA_DIR"]) / "files"


def folder(*parts):
    path = root().joinpath(*parts)
    path.mkdir(parents=True, exist_ok=True)
    return path


def _signer():
    return URLSafeTimedSerializer(current_app.config["JWT_SECRET_KEY"], salt="file")


def address(path):
    path = Path(path)
    return f"/api/files/{_signer().dumps(path.relative_to(root()).as_posix())}/{path.name}"


def from_address(token):
    try:
        path = root() / _signer().loads(token, max_age=ADDRESS_SECONDS)
    except BadSignature:
        return None
    return path if path.is_file() and path.suffix in TYPES else None


def save_upload(upload, where, endings):
    """Save under a name of our own. Returns the path, or None when the kind of file is not allowed."""
    ending = Path(upload.filename or "").suffix.lower()
    if ending not in endings:
        return None
    path = where / f"{uuid.uuid4().hex}{ending}"
    upload.save(path)
    return path


def remove(*parts):
    shutil.rmtree(root().joinpath(*parts), ignore_errors=True)


def walkthrough(house):
    """The three files of a finished walkthrough, or None."""
    if not house.get("version"):
        return None
    place = root() / "houses" / house["_id"] / house["version"]
    return {"version": house["version"], "scene": address(place / "scene.json"), "model": address(place / "house.glb"),
            "light": address(place / "light.webp")}  # fmt: skip
