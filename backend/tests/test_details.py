"""Hidden file data, the release rule, places and events, what the team is told to look at.

Run from backend/ in its own process:  python -m pytest -q tests/test_details.py
"""
import io
import os
import tempfile
from functools import lru_cache

import pytest

_tmp = tempfile.mkdtemp(prefix="aisb-test-")
os.environ.update(DATA_DIR=_tmp, DATABASE_URL=os.getenv("TEST_DATABASE_URL", ""), STORAGE="local", ADMIN_TOKEN="secret", SEED_ON_START="1")

from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image as PILImage, ImageCms, ImageOps, PngImagePlugin  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app import cli, file_info, imaging  # noqa: E402
from app.db import session_scope  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Image  # noqa: E402
from app.storage import get_storage  # noqa: E402

ADMIN = {"X-Admin-Token": "secret"}
SECRETS = (b"SecretCamera", b"SecretXmp", b"SecretComment", b"SecretAfter")


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


@lru_cache
def photo(fmt="JPEG", seed=0, **save) -> bytes:
    """A picture with a place, a camera, XMP, a colour profile and a rotation."""
    im = PILImage.effect_noise((301, 200), 60 + seed).convert("RGB")
    im.putpixel((0, 0), (seed % 256, 9, 200))
    exif = PILImage.Exif()
    exif[0x010F], exif[0x0112] = "SecretCamera", 6
    exif.get_ifd(0x8825).update({1: "N", 2: (26.0, 55.0, 1.0), 3: "E", 4: (75.0, 49.0, 1.0)})
    icc = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    extra = {"JPEG": {"comment": b"SecretComment", "xmp": b"SecretXmp"}, "WEBP": {"xmp": b"SecretXmp"}}.get(fmt, {})
    if fmt == "PNG":
        extra["pnginfo"] = PngImagePlugin.PngInfo()
        extra["pnginfo"].add_text("Comment", "SecretComment")
        extra["pnginfo"].add_itxt("XML:com.adobe.xmp", "SecretXmp")
    if fmt == "MPO":
        extra = {"save_all": True, "append_images": [im.resize((60, 40))]}
    buf = io.BytesIO()
    im.save(buf, fmt, exif=exif, icc_profile=icc, **extra, **save)
    return buf.getvalue()


@pytest.mark.parametrize("fmt,save", [("JPEG", {}), ("JPEG", {"progressive": True}), ("JPEG", {"restart_marker_rows": 1}), ("MPO", {}), ("PNG", {}),
                                      ("WEBP", {}), ("WEBP", {"lossless": True})])
def test_hidden_data_goes_and_the_picture_stays(fmt, save):
    raw = photo(fmt, **save)
    assert b"SecretCamera" in raw and PILImage.open(io.BytesIO(raw)).getexif().get_ifd(0x8825)
    out = file_info.clean(raw)
    a, b = PILImage.open(io.BytesIO(raw)), PILImage.open(io.BytesIO(out))
    assert not [s for s in SECRETS if s in out]
    exif = b.getexif()
    assert not exif.get_ifd(0x8825) and set(exif) == {0x0112, 0x8298} and exif[0x0112] == 6 and "AIStockBazar" in exif[0x8298]
    assert a.info["icc_profile"] == b.info["icc_profile"]
    assert ImageOps.exif_transpose(a).convert("RGB").tobytes() == ImageOps.exif_transpose(b).convert("RGB").tobytes()
    assert file_info.clean(out) == out  # nothing more to do the second time


def test_plain_and_see_through_files():
    for im, fmt in ((PILImage.new("RGB", (90, 60), "red"), "WEBP"), (PILImage.new("RGBA", (91, 60), (1, 2, 3, 90)), "WEBP"),
                    (PILImage.new("RGBA", (90, 60), (1, 2, 3, 90)), "PNG"), (PILImage.new("CMYK", (90, 60), (9, 80, 3, 0)), "JPEG")):
        buf = io.BytesIO()
        im.save(buf, fmt)
        out = PILImage.open(io.BytesIO(file_info.clean(buf.getvalue())))
        assert out.mode == im.mode and out.tobytes() == PILImage.open(io.BytesIO(buf.getvalue())).tobytes()
    with pytest.raises(file_info.CannotClean):
        file_info.clean(b"not a picture")


def send(client, seed, fmt="JPEG", **fields):
    r = client.post("/api/images", headers=ADMIN, files={"file": ("x.jpg", photo(fmt, seed), "image/jpeg")},
                    data={"title": f"Test picture {seed}", "category": "travel", **fields})
    assert r.status_code == 201, r.text
    return r.json()


def test_customers_get_a_clean_file(client):
    code = send(client, 1)["code"]
    got = client.get(f"/api/images/{code}/download", headers=ADMIN).content
    assert b"SecretCamera" not in got and not PILImage.open(io.BytesIO(got)).getexif().get_ifd(0x8825)
    # Files from before this existed are cleaned with one command.
    with session_scope() as db:
        im = db.scalars(select(Image).where(Image.code == code)).one()
        key = imaging.original_key(im.asset_key, im.original_ext)
    get_storage().put_private(key, photo("JPEG", 1), "image/jpeg")
    assert cli.main(["clean-originals"]) == 0
    assert get_storage().get_private(key) == got
    # The same upload is still recognised.
    assert client.post("/api/images", headers=ADMIN, files={"file": ("x.jpg", photo("JPEG", 1), "image/jpeg")},
                       data={"title": "Again", "category": "travel"}).status_code == 409


def test_a_recognisable_person_needs_a_release(client):
    made = send(client, 2, people="true", to_check="Has a watermark or a stamp on it|unclear", tags="zorbing")
    url = f"/api/images/{made['code']}"
    assert made["status"] == "draft" and len(made["to_check"]) == 2
    assert client.get(url).status_code == 404
    assert client.patch(url, headers=ADMIN, json={"status": "published"}).status_code == 409
    listed = client.get("/api/images", headers=ADMIN, params={"status": "all", "review": True, "q": "zorbing"}).json()
    assert [i["code"] for i in listed["items"]] == [made["code"]]  # a word only a draft has is found by the team
    live = client.patch(url, headers=ADMIN, json={"status": "published", "publish_anyway": True}).json()
    assert live["status"] == "published" and live["to_check"] == []
    assert client.patch(url, headers=ADMIN, json={"title": "Another title", "status": "published"}).status_code == 200  # asked once
    assert client.patch(url, headers=ADMIN, json={"model_released": True}).status_code == 200
    assert client.patch(url, headers=ADMIN, json={"model_released": False}).status_code == 409
    public = client.get(url).json()
    assert public["people"] is None and public["to_check"] is None  # not the public's business
    assert client.get("/api/images", params={"review": True}).status_code == 401
    assert send(client, 3, people="true", model_released="true")["status"] == "published"
    assert send(client, 4, people="true", publish_anyway="true")["status"] == "published"


def test_places_and_events(client):
    made = send(client, 5, location="  Hampi,  Karnataka", event="Hampi Utsav 2026")
    assert (made["location"], made["event"]) == ("Hampi, Karnataka", "Hampi Utsav 2026")
    for params in ({"location": "hampi"}, {"event": "Utsav 2026"}, {"q": "hampi"}, {"q": "karnataka festival"}):
        assert made["code"] in [i["code"] for i in client.get("/api/images", params=params).json()["items"]], params
    used = client.get("/api/images/places").json()
    assert {"name": "Hampi, Karnataka", "count": 1} in used["locations"] and any(e["name"] == "Diwali" for e in used["events"])
    assert client.get("/api/images", params={"location": "100%"}).json()["total"] == 0


def test_hindi_and_accents(client):
    code = send(client, 6, tags="बाज़ार, café, ऊँट")["code"]
    for q in ("बाज़ार", "बाजार", "cafe", "café", "ऊँट", "बाज"):  # with and without the dot, and as a beginning
        assert code in [i["code"] for i in client.get("/api/images", params={"q": q, "page_size": 100}).json()["items"]], q
    assert client.get("/api/images", params={"q": "भारत"}).json()["total"] == client.get("/api/images").json()["total"]


def test_searches_nobody_opened(client):
    def visit(name, *events):
        assert client.post("/api/activity", json={"visit": name, "events": list(events)}).status_code == 204
    search = lambda q, n: {"kind": "search", "subject": q, "value": n}  # noqa: E731
    visit("visit-aaaa-1", search("Dull", 5), search("good", 5), {"kind": "image_view", "subject": "AB-5"}, search("nothing", 0))
    visit("visit-bbbb-2", search("dull", 5))
    assert client.get("/api/admin/insights", headers=ADMIN).json()["unopened_searches"] == [{"q": "dull", "count": 2}]
