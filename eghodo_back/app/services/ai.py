"""
The AI, offline or online. Both take the same question and give back the same JSON, so the rest of
Eghodo does not know which one answered.

Offline runs llama-server on this computer with the model from Iwenna, only for as long as it is
needed. Online asks Claude through Anthropic.
"""

import json
import logging
import os
import secrets
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

import psutil
import requests
from flask import current_app

from app.services import model_files

ONLINE_MODEL = "claude-opus-5-6"
# Load the model once instead of twice, and keep no old answers. See Iwenna's ai.py.
SAVE_MEMORY = {"LLAMA_ARG_LOAD_MODE": "none", "LLAMA_ARG_CACHE_RAM": "0"}
START_SECONDS = 300
ANSWER_SECONDS = 600

logger = logging.getLogger(__name__)


class AI_Error(Exception):
    """The AI cannot be used. The message says what to do about it."""


def describe():
    """What the Settings screen shows about both choices."""
    model = model_files.find()
    problem = ""
    if not model:
        problem = "No model was found. Open Iwenna, go to Settings and download one. If Iwenna is in an unusual folder, set MODELS_DIR in .env."
    elif not model_files.find_server():
        problem = "The model is here, but llama-server is missing. Run setup.ps1 again."
    online = bool(current_app.config["ANTHROPIC_API_KEY"])
    return {
        "offline": {"ready": not problem, "problem": problem, "model": model["label"] if model else "",
                    "folder": str(model["path"].parent) if model else ""},
        "online": {"ready": online, "problem": "" if online else "Put ANTHROPIC_API_KEY in the .env file.",
                   "model": ONLINE_MODEL},
    }  # fmt: skip


@contextmanager
def open_ai(mode):
    """Use as `with open_ai(mode) as ask`, then `ask(instructions, facts, schema)`."""
    if mode == "online":
        yield Online_reader().ask
    elif mode == "offline":
        with Offline_reader() as reader:
            yield reader.ask
    else:
        raise AI_Error("The AI is switched off in Settings.")


class Online_reader:
    def __init__(self):
        import anthropic

        if not current_app.config["ANTHROPIC_API_KEY"]:
            raise AI_Error("Put ANTHROPIC_API_KEY in the .env file to use the online AI.")
        self.anthropic = anthropic
        self.client = anthropic.Anthropic(api_key=current_app.config["ANTHROPIC_API_KEY"], timeout=180)

    def ask(self, instructions, facts, schema):
        """Returns the answer, or None when there was no usable one."""
        try:
            answer = self.client.beta.messages.create(
                model=ONLINE_MODEL,
                max_tokens=16000,
                betas=["server-side-fallback-2026-07-01"],
                # If the model declines by mistake, a second model answers in the same request.
                fallbacks="default",
                system=instructions,
                messages=[{"role": "user", "content": facts}],
                output_config={"effort": "low", "format": {"type": "json_schema", "schema": schema}},
            )
        except self.anthropic.AuthenticationError as error:
            raise AI_Error("The online AI did not accept ANTHROPIC_API_KEY.") from error
        except self.anthropic.RateLimitError as error:
            raise AI_Error("The online AI is busy or out of credit. Try again later.") from error
        except self.anthropic.APIError as error:
            logger.warning("online_ai_failed kind=%s", type(error).__name__)
            raise AI_Error("The online AI did not answer. Check the internet, then try again.") from error
        if answer.stop_reason != "end_turn":
            logger.warning("online_ai_stopped reason=%s", answer.stop_reason)
            return None
        return as_json("".join(block.text for block in answer.content if block.type == "text"))


class Offline_reader:
    """Use with `with`, so the model always leaves the memory afterwards."""

    def __init__(self):
        self.process = self.log = None
        self.key = secrets.token_hex(16)
        self.url = f"http://127.0.0.1:{current_app.config['LLAMA_PORT']}"
        # This address is on this computer, so a proxy set for the internet must not be used.
        self.session = requests.Session()
        self.session.trust_env = False
        self.session.headers["Authorization"] = f"Bearer {self.key}"
        self.data_dir = Path(current_app.config["DATA_DIR"])
        self.pid_file = self.data_dir / "ai.pid"

    def __enter__(self):
        problem = describe()["offline"]["problem"]
        if problem:
            raise AI_Error(problem)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.stop_leftover()
        self.log = (self.data_dir / "ai.log").open("w", encoding="utf-8", errors="replace")
        command = [
            model_files.find_server(),
            "--model", str(model_files.find()["path"]),
            "--host", "127.0.0.1",
            "--port", str(current_app.config["LLAMA_PORT"]),
            "--ctx-size", "8192",
            "--parallel", "1",
            "--threads", str(max(1, (os.cpu_count() or 4) // 2)),
            "--device", "none",
        ]  # fmt: skip
        flags = 0
        if sys.platform == "win32":
            flags = subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS
        try:
            self.process = subprocess.Popen(
                command, stdout=self.log, stderr=subprocess.STDOUT, creationflags=flags,
                env={**os.environ, "LLAMA_API_KEY": self.key, **SAVE_MEMORY},
            )  # fmt: skip
            self.pid_file.write_text(str(self.process.pid))
            self.wait_until_ready()
        except OSError as error:
            self.stop()
            raise AI_Error("The AI engine could not start. Run setup.ps1 again.") from error
        except BaseException:
            self.stop()
            raise
        return self

    def __exit__(self, *_):
        self.stop()

    def stop_leftover(self):
        """If Eghodo was closed while the AI was working, that AI may still hold memory. Stop it."""
        try:
            leftover = psutil.Process(int(self.pid_file.read_text()))
            if leftover.name().startswith("llama-server"):
                leftover.kill()
                leftover.wait(20)
        except (OSError, ValueError, psutil.Error):
            pass

    def wait_until_ready(self):
        limit = time.monotonic() + START_SECONDS
        while time.monotonic() < limit:
            if self.process.poll() is not None:
                raise AI_Error("The AI engine stopped while starting. See eghodo_data/ai.log.")
            try:
                if self.session.get(f"{self.url}/health", timeout=5).status_code == 200:
                    return
            except requests.RequestException:
                pass
            time.sleep(1)
        raise AI_Error("The AI model took too long to load. Close other programs, then try again.")

    def stop(self):
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        self.pid_file.unlink(missing_ok=True)
        if self.log:
            self.log.close()

    def ask(self, instructions, facts, schema):
        # These marks steer the model, so text that people typed may not contain them.
        facts = facts.replace("<|", "< |")
        prompt = (
            f"<|im_start|>system\n{instructions}\nReply in JSON.<|im_end|>\n<|im_start|>user\n{facts}<|im_end|>\n"
            "<|im_start|>assistant\n<think>\n\n</think>\n\n"
        )
        question = {"prompt": prompt, "json_schema": schema, "temperature": 0, "n_predict": 1500, "cache_prompt": True}
        try:
            answer = self.session.post(f"{self.url}/completion", json=question, timeout=ANSWER_SECONDS)
        except requests.RequestException as error:
            raise AI_Error("The AI stopped answering. See eghodo_data/ai.log.") from error
        if answer.status_code in (401, 403):
            raise AI_Error("Another program is using the AI's port. Change LLAMA_PORT in .env.")
        if answer.status_code != 200:
            logger.warning("offline_ai_failed status=%s", answer.status_code)
            return None
        return as_json(answer.json().get("content", ""))


def as_json(text):
    try:
        answer = json.loads(text)
    except ValueError:
        return None
    return answer if isinstance(answer, dict) else None
