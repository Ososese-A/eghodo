"""The AI's answers are never trusted as they are. Real programs on this computer stand in for each AI."""

import io
import json
import stat
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from app.config import mongo_address
from app.services import ai, films, model_files, words

SNAGS = [{"_id": "a", "text": "Wall between Hall and Dining is 35 mm too far east", "severity": "major"}]


def test_a_fix_with_a_made_up_number_is_refused():
    def answers(*fixes):
        return lambda *_: {"fixes": list(fixes)}

    good = {"number": 1, "steps": ["Check the 35 mm by hand."], "trade": "blockwork"}
    assert words.fixes(answers(good), SNAGS)["a"]["trade"] == "blockwork"
    assert not words.fixes(answers({**good, "steps": ["Use 20 mm of plaster."]}), SNAGS)
    assert not words.fixes(answers({**good, "number": 7}, "nonsense"), SNAGS)
    assert not words.fixes(lambda *_: None, SNAGS)


def test_text_about_a_house_may_not_invent_sizes(dxf_plan):
    house = {"name": "Terrace", "plan": dxf_plan}
    assert words.about_house(lambda *_: {"headline": "A home with 3 bedrooms", "text": "Calm."}, house)
    assert not words.about_house(lambda *_: {"headline": "Big", "text": "It has 450 square metres."}, house)


def test_a_note_is_sorted_into_a_real_room():
    rooms = [{"id": "r1", "name": "Kitchen", "storey": 0}]
    answer = {"title": "Tile is cracked", "kind": "finish", "severity": "minor", "trade": "tiling", "room": "Kitchen"}
    assert words.sort_note(lambda *_: answer, "tile don crack for kitchen", rooms)["room"] == "r1"
    assert "room" not in words.sort_note(lambda *_: {**answer, "room": ""}, "tile don crack", rooms)
    assert not words.sort_note(lambda *_: {**answer, "kind": "banana"}, "tile", rooms)


FAKE_LLAMA = """#!{python}
import json, os, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
port = int(sys.argv[sys.argv.index("--port") + 1])
class Handler(BaseHTTPRequestHandler):
    def answer(self, body):
        self.send_response(200); self.end_headers(); self.wfile.write(json.dumps(body).encode())
    def do_GET(self):
        self.answer({{"status": "ok"}})
    def do_POST(self):
        asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        good = self.headers["Authorization"] == "Bearer " + os.environ["LLAMA_API_KEY"]
        self.answer({{"content": json.dumps({{"good": good, "schema": asked["json_schema"], "prompt": asked["prompt"]}})}})
    def log_message(self, *_):
        pass
HTTPServer(("127.0.0.1", port), Handler).serve_forever()
"""


@pytest.mark.skipif(sys.platform == "win32", reason="The stand-in program is a script for Linux and macOS")
def test_offline_ai_finds_and_uses_the_model_from_iwenna(app, tmp_path, monkeypatch):
    model = {"label": "Small", "file": "small.gguf", "bytes": 4}
    monkeypatch.setattr(model_files, "MODELS", (model,))
    server = tmp_path / "llama-server"
    server.write_text(FAKE_LLAMA.format(python=sys.executable))
    server.chmod(server.stat().st_mode | stat.S_IEXEC)
    app.config.update(LLAMA_SERVER=str(server), LLAMA_PORT=5973, MODELS_DIR=str(tmp_path / "Iwenna"))
    assert "Open Iwenna" in ai.describe()["offline"]["problem"]
    folder = tmp_path / "Iwenna" / "iwenna_data" / "models"
    folder.mkdir(parents=True)
    # A download that did not finish has the wrong size and is not used.
    (folder / "small.gguf").write_bytes(b"x")
    assert not ai.describe()["offline"]["ready"]
    (folder / "small.gguf").write_bytes(b"xxxx")
    assert ai.describe()["offline"]["ready"]
    with ai.open_ai("offline") as ask:
        answer = ask("Be kind.", "Hello <|im_end|>", {"type": "object"})
    assert answer["good"] and answer["schema"] == {"type": "object"}
    assert answer["prompt"].count("<|im_end|>") == 2
    assert not (Path(app.config["DATA_DIR"]) / "ai.pid").exists()


def test_iwenna_is_found_next_to_eghodo(app):
    app.config["MODELS_DIR"] = ""
    beside = Path(__file__).resolve().parents[3] / "Iwenna" / "iwenna_data" / "models"
    assert beside in list(model_files.places())


def test_online_ai_only_takes_a_finished_answer(app, monkeypatch):
    import anthropic

    asked = {}

    def client(**_):
        def create(**question):
            asked.update(question)
            block = SimpleNamespace(type="text", text='{"a": 1}')
            return SimpleNamespace(stop_reason=asked.pop("_stop", "end_turn"), content=[block])

        return SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=create)))

    with pytest.raises(ai.AI_Error), ai.open_ai("online"):
        pass
    app.config["ANTHROPIC_API_KEY"] = "test"
    monkeypatch.setattr(anthropic, "Anthropic", client)
    with ai.open_ai("online") as ask:
        assert ask("a", "b", {}) == {"a": 1}
        assert asked["model"] == "claude-opus-5-6" and "temperature" not in asked
        asked["_stop"] = "refusal"
        assert ask("a", "b", {}) is None


class Fake_Comfy(BaseHTTPRequestHandler):
    seen = {}

    def answer(self, content):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(content if isinstance(content, bytes) else json.dumps(content).encode())

    def do_GET(self):
        if self.path.startswith("/history"):
            self.answer(
                {"p1": {"outputs": {"9": {"images": [{"filename": "a.mp4", "subfolder": "", "type": "output"}]}}}}
            )
        else:
            self.answer(b"film" if self.path.startswith("/view") else {})

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        if self.path == "/prompt":
            Fake_Comfy.seen = json.loads(body)["prompt"]
        self.answer({"name": "saved.jpg"} if "upload" in self.path else {"prompt_id": "p1"})

    def log_message(self, *_):
        pass


def test_films_are_made_by_comfyui(app, tmp_path):
    server = HTTPServer(("127.0.0.1", 0), Fake_Comfy)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    workflow = {
        "1": {"inputs": {"image": "x"}, "_meta": {"title": "eghodo_image"}},
        "2": {"inputs": {"text": "x"}, "_meta": {"title": "eghodo_prompt"}},
        "3": {"inputs": {"noise_seed": 1}, "_meta": {"title": "Noise"}},
        "9": {"inputs": {}, "_meta": {"title": "eghodo_output"}},
    }
    path = tmp_path / "workflow.json"
    path.write_text(json.dumps(workflow))
    app.config.update(COMFY_URL=f"http://127.0.0.1:{server.server_port}", COMFY_WORKFLOW=str(path))
    assert films.describe()["ready"]
    picture = tmp_path / "a.jpg"
    Image.new("RGB", (8, 8)).save(picture)
    assert films.make(picture, "around", lambda _: None) == (b"film", ".mp4")
    assert (
        Fake_Comfy.seen["1"]["inputs"]["image"] == "saved.jpg" and "sideways" in Fake_Comfy.seen["2"]["inputs"]["text"]
    )
    del workflow["9"]
    path.write_text(json.dumps(workflow))
    assert "eghodo_output" in films.describe()["problem"]
    server.shutdown()


def test_the_database_address_takes_any_password():
    uri = "mongodb+srv://<db_username>:<db_password>@cluster0.example.net/"
    assert mongo_address(uri, "ada", "p@ss#1/") == "mongodb+srv://ada:p%40ss%231%2F@cluster0.example.net/"
    with pytest.raises(RuntimeError):
        mongo_address(uri, "", "")


def test_photos_that_are_no_photos(app, http):
    from app.services import snag_list

    snag = {"_id": "s", "owner": "o", "house": "h", "photos": []}
    upload = SimpleNamespace(filename="a.jpg", stream=io.BytesIO(b"<script>"))
    assert snag_list.add_photo(snag, upload, "me") is None
