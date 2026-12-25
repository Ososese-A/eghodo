"""
Mood films, made on this computer by ComfyUI from one picture of the walkthrough. This replaces a
paid service such as Higgsfield. The workflow is a file that you save from ComfyUI yourself, so any
image-to-video model can be used. Three of its boxes must have these titles:

    eghodo_image    the picture to start from
    eghodo_prompt   the words that say how the camera moves
    eghodo_output   the box that saves the film
"""

import json
import secrets
import time
from pathlib import Path

import requests
from flask import current_app

FILM_SECONDS = 3600
ENDINGS = (".mp4", ".webm")
MOVES = {
    "forward": "The camera glides slowly forward through the room.",
    "around": "The camera moves slowly sideways around the room.",
    "still": "The camera stands still while soft daylight moves across the room.",
}
KEEP = (
    " Photorealistic interior of a new home, warm natural light, steady camera. Walls, doors and windows stay the same."
)


class Film_Error(Exception):
    pass


def describe():
    path = current_app.config["COMFY_WORKFLOW"]
    if not path:
        return {"ready": False, "problem": "Set COMFY_WORKFLOW in .env to the workflow you saved from ComfyUI."}
    try:
        load_workflow()
        _call("GET", "/system_stats", timeout=3)
    except Film_Error as error:
        return {"ready": False, "problem": str(error)}
    return {"ready": True, "problem": ""}


def load_workflow():
    try:
        workflow = json.loads(Path(current_app.config["COMFY_WORKFLOW"]).read_text(encoding="utf-8"))
        titles = {box["_meta"]["title"]: key for key, box in workflow.items() if "_meta" in box}
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
        raise Film_Error("COMFY_WORKFLOW cannot be read. In ComfyUI choose Export (API), not Save.") from error
    for title in ("eghodo_image", "eghodo_prompt", "eghodo_output"):
        if title not in titles:
            raise Film_Error(f"The ComfyUI workflow has no box with the title {title}.")
    return workflow, titles


def _call(method, path, timeout=60, **options):
    session = requests.Session()
    # ComfyUI is on this computer, so a proxy set for the internet must not be used.
    session.trust_env = False
    try:
        answer = session.request(method, f"{current_app.config['COMFY_URL']}{path}", timeout=timeout, **options)
    except requests.RequestException as error:
        raise Film_Error("ComfyUI is not running. Start it, then try again.") from error
    if not answer.ok:
        raise Film_Error("ComfyUI refused the workflow. Run it once in ComfyUI itself to see why.")
    return answer


def make(picture, move, say):
    """Returns the film and its file ending."""
    workflow, titles = load_workflow()
    say("Sending the picture to ComfyUI")
    with picture.open("rb") as file:
        name = f"eghodo_{secrets.token_hex(6)}.jpg"
        saved = _call("POST", "/upload/image", files={"image": (name, file, "image/jpeg")}).json()
    fill(workflow[titles["eghodo_image"]], ("image",), saved["name"])
    fill(workflow[titles["eghodo_prompt"]], ("text", "prompt", "value"), MOVES[move] + KEEP)
    for box in workflow.values():
        for seed in ("seed", "noise_seed"):
            if isinstance(box.get("inputs", {}).get(seed), int):
                box["inputs"][seed] = secrets.randbelow(2**32)
    number = _call("POST", "/prompt", json={"prompt": workflow}).json()["prompt_id"]

    say("ComfyUI is making the film. This can take many minutes.")
    limit = time.monotonic() + FILM_SECONDS
    while time.monotonic() < limit:
        done = _call("GET", f"/history/{number}").json().get(number)
        if done:
            return fetch(done, titles["eghodo_output"])
        time.sleep(3)
    raise Film_Error("The film took more than an hour, so Eghodo stopped waiting.")


def fill(box, names, value):
    name = next((name for name in names if name in box["inputs"]), None)
    if not name:
        raise Film_Error(f"The box {box['_meta']['title']} has no {names[0]} to fill in.")
    box["inputs"][name] = value


def fetch(done, output):
    if done.get("status", {}).get("status_str") == "error":
        raise Film_Error("ComfyUI stopped with an error. Its own window says why, often too little graphics memory.")
    # Each kind of saving box names its list differently, so look through all of them.
    for items in done.get("outputs", {}).get(output, {}).values():
        for item in items if isinstance(items, list) else []:
            name = item.get("filename", "") if isinstance(item, dict) else ""
            if name.endswith(ENDINGS):
                where = {"filename": name, "subfolder": item.get("subfolder", ""), "type": item.get("type", "output")}
                return _call("GET", "/view", params=where, timeout=300).content, Path(name).suffix
    raise Film_Error("ComfyUI finished without a film. The eghodo_output box must save an mp4 or webm.")
