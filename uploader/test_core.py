"""Tests for the uploader with a fake site and a fake Claude: nothing is sent and no plan usage is spent.

Run from this folder's parent:  python -m pytest -q uploader/test_core.py
"""
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest

os.environ["AISTOCK_UPLOADER_DIR"] = tempfile.mkdtemp(prefix="aisb-up-")
sys.path.insert(0, str(Path(__file__).parent))

from PIL import Image  # noqa: E402

import core  # noqa: E402

CATS = [{"slug": "festivals", "name": "Festivals"}, {"slug": "travel", "name": "Travel"}]


def raw(n, **change):
    return {"number": n, "title": f"Kite {n}", "description": "A kite.", "category": "festivals", "tags": ["Kite", "patang"],
            "moods": ["bright"], "kind": "photo", "people": False, "issues": [], **change}


def output(images=None, **result):
    return json.dumps({"type": "result", "is_error": False, "structured_output": {"images": images}, **result})


class FakeSite:
    def __init__(self, known=()):
        self.known, self.sent, self.fail = dict(known), [], None

    def call(self, *_a, **_k):
        return {"ok": True, "max_upload_mb": 60}

    def json(self, _m, _p, body):
        return {"known": {s: c for s, c in self.known.items() if s in body["sha256"]}}

    def upload(self, path, fields):
        if self.fail:
            raise self.fail
        self.sent.append((path.name, fields))
        return {"code": f"AB-{len(self.sent)}"}


@pytest.fixture
def folder(tmp_path):
    d = tmp_path / "pics"
    (d / "sub").mkdir(parents=True)
    for n in range(7):
        Image.new("RGB", (1500, 1000), (n * 30, 90, 40)).save((d / "sub" if n == 6 else d) / f"IMG_{n}.jpg")
    (d / "notes.txt").write_text("x")
    return d


def make(site, tmp_path, ask, **opts):
    stop = threading.Event()
    return core.Runner(site, CATS, core.Memory(tmp_path / "m.db"), core.Options(**opts), lambda i: None, lambda t: None, stop, ask)


def clock(monkeypatch, r):
    """Time that only moves when the run waits, so no test really waits."""
    now = [time.time()]
    monkeypatch.setattr(core.time, "time", lambda: now[0])
    monkeypatch.setattr(r.stop, "wait", lambda s: now.__setitem__(0, now[0] + s))
    return now


def answers(images, change=lambda n: {}):
    return core.read_answer(output([raw(n, **change(n)) for n in range(1, len(images) + 1)]), "", len(images), ["festivals", "travel"])


def test_whole_run_and_doubtful_ones_are_drafts(folder, tmp_path):
    calls, site = [], FakeSite()

    def ask(pics, *_):
        calls.append(len(pics))
        return answers(pics, lambda n: {"issues": ["brand_or_logo"]} if n == 2 else {"category": None} if n == 3 else {})

    r = make(site, tmp_path, ask, price=500)
    items = r.scan(folder, lambda i: None)
    r.run(items)
    assert calls == [5, 2] and len(items) == 7
    assert [i.state for i in items].count(core.NEEDS) == 1 and len(site.sent) == 6
    assert sorted(f["status"] for _, f in site.sent) == ["draft"] * 2 + ["published"] * 4
    f = site.sent[0][1]
    assert f["tags"] == "kite,patang" and f["price_inr"] == "500" and f["model_released"] == "false"
    # Again: nothing is read twice, even in a fresh start.
    again = make(site, tmp_path, ask)
    states = [i.state for i in again.scan(folder, lambda i: None)]
    assert core.WAITING not in states and calls == [5, 2]


def test_skips_what_the_site_has_and_copies(folder, tmp_path):
    (folder / "copy.jpg").write_bytes((folder / "IMG_1.jpg").read_bytes())
    site = FakeSite({core.push.sha256_file(folder / "IMG_0.jpg"): "AB-9"})
    items = {i.path.name: i for i in make(site, tmp_path, None).scan(folder, lambda i: None)}
    assert items["IMG_0.jpg"].state == core.THERE and items["IMG_0.jpg"].code == "AB-9"
    assert [i.state for i in items.values()].count(core.COPY) == 1


def test_check_first_then_upload(folder, tmp_path):
    site = FakeSite()
    r = make(site, tmp_path, lambda p, *_: answers(p), upload=False)
    items = r.scan(folder, lambda i: None)
    r.run(items)
    assert not site.sent and all(i.state == core.READY for i in items)
    r.opts.upload, r.opts.publish = True, False
    r.run(items)
    assert len(site.sent) == 7 and all(i.state == core.DRAFT for i in items)


def test_one_bad_picture_does_not_spoil_the_rest(folder, tmp_path):
    (folder / "IMG_3.jpg").write_bytes(b"not a picture")

    def ask(pics, *_):
        if len(pics) > 1:
            raise core.BadAnswer("declined")
        ask.n += 1
        if ask.n == 2:
            raise core.BadAnswer("declined")
        return answers(pics)
    ask.n = 0
    site = FakeSite()
    r = make(site, tmp_path, ask)
    items = r.scan(folder, lambda i: None)
    r.run(items)
    assert [i.state for i in items].count(core.FAILED) == 2 and len(site.sent) == 5


def test_limit_waits_and_carries_on(folder, tmp_path, monkeypatch):
    said, tries = [], []

    def ask(pics, *_):
        tries.append(1)
        if len(tries) == 1:
            raise core.LimitReached(time.time() + 5)
        return answers(pics)
    r = make(FakeSite(), tmp_path, ask)
    r.say = said.append
    clock(monkeypatch, r)
    items = r.scan(folder, lambda i: None)
    r.run(items)
    assert all(i.state == core.SENT for i in items) and any("limit" in s for s in said)


def test_signed_out_of_the_site_stops_the_run(folder, tmp_path):
    site = FakeSite()
    site.fail = core.ApiError(401, "Sign in")
    r = make(site, tmp_path, lambda p, *_: answers(p))
    items = r.scan(folder, lambda i: None)
    with pytest.raises(core.ApiError):  # not Stopped: the window must ask for a new sign-in
        r.run(items)
    assert core.TAGGING not in [i.state for i in items]


def test_answers():
    good = core.read_answer(output([raw(1, tags=["Red, Gold", "red"], category="made-up"), raw(9), raw(2, title=" ")]), "", 2, ["travel"])
    assert list(good) == [1] and good[1]["tags"] == ["red", "gold"] and good[1]["category"] == ""
    rejected = json.dumps({"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "resetsAt": 123}})
    with pytest.raises(core.LimitReached) as e:
        core.read_answer(rejected + "\n" + output(is_error=True, result="x"), "", 1, [])
    assert e.value.resets_at == 123
    with pytest.raises(core.ClaudeProblem, match="signed out"):
        core.read_answer(output(is_error=True, result="Not logged in · Please run /login"), "", 1, [])
    with pytest.raises(core.BadAnswer):
        core.read_answer("", "", 1, [])


def test_password_only_over_https():
    assert core.clean_site("aistockbazar3.onrender.com/") == "https://aistockbazar3.onrender.com"
    assert core.clean_site("http://localhost:8020/admin") == "http://localhost:8020"
    with pytest.raises(core.ApiError):
        core.clean_site("http://example.com")


def test_keys_never_reach_claude_code(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "y")
    env = core._claude_env()
    assert "ANTHROPIC_API_KEY" not in env and env["CLAUDE_CONFIG_DIR"] == "y"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows encryption")
def test_sign_in_is_stored_encrypted():
    core.save_sign_in("https://x.example", "very-secret-session")
    assert b"very-secret" not in (core.APP_DIR / "sign-in.bin").read_bytes()
    assert core.saved_sign_in() == {"site": "https://x.example", "session": "very-secret-session"}
    core.forget_sign_in()
    assert core.saved_sign_in() is None


def test_offline_waits_and_carries_on(folder, tmp_path, monkeypatch):
    tries, said = [], []

    def ask(pics, *_):
        tries.append(1)
        if len(tries) < 4:
            raise core.Unreachable("check the internet connection")
        return answers(pics)
    r = make(FakeSite(), tmp_path, ask)
    r.say = said.append
    clock(monkeypatch, r)
    items = r.scan(folder, lambda i: None)
    r.run(items)
    assert all(i.state == core.SENT for i in items) and any("internet" in s for s in said)


def test_extra_usage_is_not_spent(folder, tmp_path, monkeypatch):
    asked = []

    def ask(pics, *_):
        asked.append(core.time.time())
        out = answers(pics)
        if len(asked) == 1:
            out.paid_until = asked[0] + 3600
        return out
    r = make(FakeSite(), tmp_path, ask)
    clock(monkeypatch, r)
    r.run(r.scan(folder, lambda i: None))
    assert len(asked) == 2 and asked[1] - asked[0] >= 3600
    event = json.dumps({"type": "rate_limit_event", "rate_limit_info": {"status": "allowed", "isUsingOverage": True, "resetsAt": 77}})
    assert core.read_answer(event + "\n" + output([raw(1)]), "", 1, []).paid_until == 77


def test_gives_up_when_every_image_fails(tmp_path):
    d, calls = tmp_path / "many", []
    d.mkdir()
    for n in range(30):
        Image.new("RGB", (60, 40), (n * 8, 9, 9)).save(d / f"{n}.png")

    def ask(pics, *_):
        calls.append(1)
        raise core.BadAnswer("odd")
    r = make(FakeSite(), tmp_path, ask)
    items = r.scan(d, lambda i: None)
    with pytest.raises(core.ClaudeProblem, match="10 images in a row"):
        r.run(items)
    assert len(calls) == 12 and [i.state for i in items].count(core.WAITING) == 20


def test_answers_are_kept_when_stopped_during_a_second_try(folder, tmp_path):
    def ask(pics, *_):
        if len(pics) == 1:
            raise core.Stopped
        out = answers(pics)
        del out[1]
        return out
    r = make(FakeSite(), tmp_path, ask, upload=False)
    items = r.scan(folder, lambda i: None)
    with pytest.raises(core.Stopped):
        r.run(items)
    assert [i.state for i in items].count(core.READY) == 4 and all(r.memory.details(i.sha) for i in items if i.state == core.READY)


def test_file_types(tmp_path):
    d = tmp_path / "types"
    d.mkdir()
    red, blue = Image.new("RGB", (90, 60), "red"), Image.new("RGB", (90, 60), "blue")
    red.save(d / "phone.jpg", "MPO", save_all=True, append_images=[blue])
    blue.save(d / "really-a-gif.jpg", "GIF")
    (d / "iphone.HEIC").write_bytes(b"x")
    (d / "._phone.jpg").write_bytes(b"x")
    asked = []
    r = make(FakeSite(), tmp_path, lambda pics, *_: asked.append(len(pics)) or answers(pics))
    items = {i.path.name: i for i in r.scan(d, lambda i: None)}
    r.run(list(items.values()))
    assert set(items) == {"phone.jpg", "really-a-gif.jpg"} and r.skipped == 1 and asked == [1]
    assert items["phone.jpg"].state == core.SENT and "GIF" in items["really-a-gif.jpg"].note


def test_claude_code_errors():
    def says(status, text="x"):
        return core.read_answer(output(is_error=True, result=text, api_error_status=status), "", 1, [])
    for status, kind in ((429, core.LimitReached), (529, core.Unreachable), (404, core.ClaudeProblem), (401, core.ClaudeProblem),
                         (400, core.BadAnswer)):
        with pytest.raises(kind):
            says(status)
    with pytest.raises(core.ClaudeProblem, match="claude update"):
        core.read_answer("", "error: unknown option '--safe-mode'", 1, [])


def talk(script, stop=None, seconds=20):
    pipe = core.subprocess.PIPE
    proc = core.subprocess.Popen([sys.executable, "-c", script], stdin=pipe, stdout=pipe, stderr=pipe)
    return core._talk(proc, b"x" * 3_000_000, stop or threading.Event(), seconds)


def test_talking_to_the_program():
    out, err = talk("import sys; n=len(sys.stdin.buffer.read()); print(n); print('e', file=sys.stderr)")
    assert out.strip() == "3000000" and err.strip() == "e"
    assert "no" in talk("import sys; sys.exit('no')")[1]  # it ends without reading
    retry = 'import time; print(\'{"type":"system","subtype":"api_retry","attempt":4,"error_status":null}\', flush=True); time.sleep(60)'
    with pytest.raises(core.Unreachable, match="internet"):
        talk(retry)
    with pytest.raises(core.BadAnswer, match="too long"):
        talk("import time; time.sleep(60)", seconds=0.5)
    stop = threading.Event()
    stop.set()
    with pytest.raises(core.Stopped):
        talk("import time; time.sleep(60)", stop)


def test_claude_account(monkeypatch):
    def status(text):
        monkeypatch.setattr(core.subprocess, "run", lambda *a, **k: type("R", (), {"stdout": text})())
        return core.claude_account()
    monkeypatch.setattr(core, "find_claude", lambda: "claude")
    good = status(b'{"loggedIn": true, "authMethod": "claude.ai", "email": "a@b.example", "subscriptionType": "pro"}')
    assert good.ok and "Pro plan" in good.text
    assert not status(b'{"loggedIn": false}').ok
    assert "pay per use" in status(b'{"loggedIn": true, "authMethod": "console"}').text
    assert "claude update" in status(b"error: unknown command").text
    monkeypatch.undo()

    def missing():
        raise core.ClaudeProblem("no")
    monkeypatch.setattr(core, "find_claude", missing)
    assert not core.claude_account().installed
