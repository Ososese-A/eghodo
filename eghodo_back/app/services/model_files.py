"""
Finds the models that Iwenna downloaded, so that they are not downloaded a second time.
Eghodo only reads them. Downloading, pausing and removing stay in Iwenna's own Settings.
"""

import os
import shutil
from pathlib import Path

from flask import current_app

# Best one first. The names and sizes are the ones that Iwenna checks after a download.
MODELS = (
    {"label": "Large (9B)", "file": "Huihui-Qwen3.5-9B-abliterated.Q4_K_M.gguf", "bytes": 5627045248},
    {"label": "Small (4B)", "file": "Huihui-Qwen3.5-4B-abliterated.Q4_K_M.gguf", "bytes": 2707514688},
)
INSIDE = Path("iwenna_data") / "models"


def places():
    """Folders where Iwenna may be: the one in .env, next to Eghodo, then the usual home folders."""
    chosen = current_app.config["MODELS_DIR"]
    if chosen:
        yield Path(chosen)
        yield Path(chosen) / INSIDE
    above = Path(__file__).resolve().parents[4:7]
    home = Path.home()
    usual = [home / name for name in ("", "Documents", "Desktop", "Downloads", "OneDrive/Documents", "OneDrive/Desktop",
                                      "Documents/GitHub", "source/repos", "Projects", "projects", "code", "dev")]  # fmt: skip
    for parent in (*above, *usual):
        for name in ("Iwenna", "iwenna", "Iwenna-main"):
            yield parent / name / INSIDE
            yield parent / name / name / INSIDE


def find():
    """The best complete model, or None. A half downloaded file has another name or size."""
    folders = [folder for folder in dict.fromkeys(places()) if _is_folder(folder)]
    for model in MODELS:
        for folder in folders:
            path = folder / model["file"]
            if path.is_file() and path.stat().st_size == model["bytes"]:
                return {**model, "path": path}
    return None


def _is_folder(path):
    try:
        return path.is_dir()
    except OSError:
        return False


def find_server():
    """Where llama-server is: the path in .env, then the PATH, then where winget puts it."""
    chosen = current_app.config["LLAMA_SERVER"]
    if chosen:
        return chosen if Path(chosen).is_file() else None
    found = shutil.which("llama-server")
    if found:
        return found
    winget = Path(os.getenv("LOCALAPPDATA", "")) / "Microsoft" / "WinGet"
    if os.getenv("LOCALAPPDATA") and winget.exists():
        for pattern in ("Links/llama-server.exe", "Packages/*llama*/**/llama-server.exe"):
            for path in winget.glob(pattern):
                return str(path)
    return None
