"""AI details on the upload page. Claude is faked at the network layer: nothing is sent or billed.

Run from backend/ in its own process:  python -m pytest -q tests/test_describe.py
"""
import base64
import hashlib
import io
import json
import os
import tempfile

import pytest

_tmp = tempfile.mkdtemp(prefix="aisb-test-")
os.environ.update(DATA_DIR=_tmp, DATABASE_URL=os.getenv("TEST_DATABASE_URL", ""), STORAGE="local", ADMIN_TOKEN="secret",
                  SEED_ON_START="1", ANTHROPIC_API_KEY="", AI_MODEL="")

import anthropic  # noqa: E402
import httpx2  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image as PILImage  # noqa: E402

from app import config, describe  # noqa: E402
from app.main import app  # noqa: E402

ADMIN = {"X-Admin-Token": "secret"}
GOOD = {
    "title": "  Lighting diyas on a doorstep ", "description": "A woman lights clay lamps.", "category": "festivals",
    "tags": ["Diya", "oil lamp", "diya", "red, gold"], "moods": ["bright", "warm"], "kind": "photo",
    "people": True, "location": " Jaipur,  Rajasthan ", "event": "Diwali", "issues": ["unclear", "unclear"],
}


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture
def claude(monkeypatch):
    """Answers like the Claude API. Set `.reply` or `.status`; read `.calls`."""
    class Fake:
        reply, stop, status, error, calls = json.dumps(GOOD), "end_turn", 200, "", []

        def handle(self, request):
            self.calls.append(json.loads(request.content))
            if self.status != 200:
                return httpx2.Response(self.status, json={"type": "error", "error": {"type": "x", "message": self.error}})
            return httpx2.Response(200, json={
                "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-6",
                "content": [{"type": "text", "text": self.reply}] if self.reply else [],
                "stop_reason": self.stop, "stop_sequence": None, "usage": {"input_tokens": 10, "output_tokens": 5}})

    fake = Fake()
    fake.calls = []
    http = anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(fake.handle))
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(describe, "_client", lambda: anthropic.Anthropic(api_key="test-key", http_client=http, max_retries=0))
    return fake


def picture(w=3000, h=2000, mode="RGB", fmt="JPEG", color=(200, 80, 40), **save) -> bytes:
    buf = io.BytesIO()
    PILImage.new(mode, (w, h), color).save(buf, fmt, **save)
    return buf.getvalue()


def ask(client, data=None, headers=ADMIN, **form):
    return client.post("/api/admin/describe", headers=headers, data=form,
                       files={"file": ("IMG_0001.jpg", data or picture(), "image/jpeg")})


def test_off_without_a_key(client):
    assert client.get("/api/admin/session", headers=ADMIN).json()["ai"] is False
    r = ask(client)
    assert r.status_code == 503 and "ANTHROPIC_API_KEY" in r.json()["detail"]


def test_only_staff(client, claude):
    assert ask(client, headers={}).status_code == 401
    assert not claude.calls


def test_suggestion(client, claude):
    assert client.get("/api/admin/session", headers=ADMIN).json()["ai"] is True
    r = ask(client, note="Diwali at home in Jaipur")
    assert r.status_code == 200, r.text
    assert r.json() == {
        "title": "Lighting diyas on a doorstep", "description": "A woman lights clay lamps.", "category": "festivals",
        "tags": ["diya", "oil lamp", "red", "gold"], "moods": ["warm", "bright"], "kind": "photo", "people": True,
        "location": "Jaipur, Rajasthan", "event": "Diwali",
        "issues": [describe.ISSUES["unclear"]]}
    sent = claude.calls[0]
    assert sent["model"] == "claude-opus-5-6" and sent["fallbacks"] == "default"
    image, text = sent["messages"][0]["content"]
    assert "Diwali at home in Jaipur" in text["text"] and "festivals: Festivals" in text["text"]
    assert "festivals" in json.dumps(sent["output_config"]["format"]["schema"])  # may only pick a real category
    small = PILImage.open(io.BytesIO(base64.b64decode(image["source"]["data"])))
    assert small.format == "JPEG" and max(small.size) == 1024


def test_picture_is_sent_upright_without_exif_and_on_white(client, claude):
    exif = PILImage.Exif()
    exif[0x0112] = 6
    exif[0x010F] = "SecretCamera"
    assert ask(client, picture(exif=exif)).status_code == 200
    assert ask(client, picture(600, 400, "RGBA", "PNG", (0, 0, 0, 0))).status_code == 200
    turned, clear = (base64.b64decode(c["messages"][0]["content"][0]["source"]["data"]) for c in claude.calls)
    assert b"SecretCamera" not in turned
    w, h = PILImage.open(io.BytesIO(turned)).size
    assert h > w
    assert min(PILImage.open(io.BytesIO(clear)).getpixel((5, 5))) > 250


def test_an_image_already_on_the_site_is_not_paid_for(client, claude):
    data = picture(color=(1, 2, 3))
    up = client.post("/api/images", headers=ADMIN, data={"title": "Dark square", "category": "travel"},
                     files={"file": ("a.jpg", data, "image/jpeg")})
    assert up.status_code == 201
    r = ask(client, sha256=hashlib.sha256(data).hexdigest())
    assert r.status_code == 409 and up.json()["code"] in r.json()["detail"]
    assert not claude.calls


def test_not_an_image(client, claude):
    assert ask(client, b"hello").status_code == 422
    assert not claude.calls


@pytest.mark.parametrize("upstream, ours", [
    (401, 503), (402, 503), (400, 503), (403, 503), (404, 503),  # the same for every image: stop
    (429, 429), (500, 429), (529, 429),  # try again
])
def test_errors_from_claude(client, claude, upstream, ours):
    claude.status, claude.error = upstream, "Your credit balance is too low"
    r = ask(client)
    assert r.status_code == ours
    if upstream == 402:
        assert r.json()["detail"] == "Claude refused the request: Your credit balance is too low"


@pytest.mark.parametrize("stop, reply", [
    ("refusal", ""), ("schema_enforcement_failed", ""), ("max_tokens", '{"title": "Half'), ("end_turn", ""),
    ("end_turn", json.dumps({**GOOD, "title": " "})),
])
def test_no_usable_answer(client, claude, stop, reply):
    claude.stop, claude.reply = stop, reply
    assert ask(client).status_code == 422


def test_no_fitting_category(client, claude):
    claude.reply = json.dumps({**GOOD, "category": None, "tags": [f"tag {n}" for n in range(40)]})
    body = ask(client).json()
    assert body["category"] == "" and len(body["tags"]) == describe.MAX_TAGS
