"""API tests against a throwaway SQLite database and media folder.

Run from backend/:  python -m pytest -q
To test on Postgres, set TEST_DATABASE_URL to an empty, throwaway database.
"""
import io
import os
import tempfile

import pytest

_tmp = tempfile.mkdtemp(prefix="aisb-test-")
os.environ.update(DATA_DIR=_tmp, DATABASE_URL=os.getenv("TEST_DATABASE_URL", ""), STORAGE="local", ADMIN_TOKEN="secret", SEED_ON_START="1")

from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image as PILImage  # noqa: E402

from app.main import app  # noqa: E402

ADMIN = {"X-Admin-Token": "secret"}


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def make_jpeg(w=2400, h=1600, color=(200, 80, 40)) -> bytes:
    buf = io.BytesIO()
    PILImage.new("RGB", (w, h), color).save(buf, "JPEG", quality=90)
    return buf.getvalue()


def test_seeded_catalogue(client):
    page = client.get("/api/images", params={"page_size": 12}).json()
    assert page["total"] == 37 and len(page["items"]) == 12 and page["has_more"]
    # Newest first matches the design's catalogue order.
    assert [i["code"] for i in page["items"][:3]] == ["AB-holi", "AB-2", "AB-7"]
    img = page["items"][0]
    assert img["kind"] == "photo" and img["moods"] == ["bright"]
    for key in ("url", "thumb_url", "preview_url"):
        r = client.get(img[key])
        assert r.status_code == 200 and r.headers["content-type"] == "image/webp"
        assert "immutable" in r.headers["cache-control"]
    cats = client.get("/api/categories").json()
    assert [c["name"] for c in cats] == ["People", "Travel", "Festivals", "Business", "Food", "Lifestyle"]
    assert sum(c["count"] for c in cats) == 37 and all(c["cover_url"] for c in cats)
    cols = client.get("/api/collections").json()
    assert [(c["slug"], c["count"]) for c in cols] == [
        ("celebrations", 6), ("across-india", 9), ("everyday-india", 7), ("food-and-drink", 5),
        ("in-the-workplace", 5), ("quiet-escapes", 6), ("uttarayan-in-ahmedabad", 4)]
    assert [c["slug"] for c in cols if c["featured"]] == ["celebrations", "across-india", "food-and-drink"]
    # Mosaics show the first three images in collection order.
    first = client.get("/api/images", params={"codes": "AB-5,AB-holi,AB-0"}).json()["items"]
    assert sorted(cols[0]["preview_urls"]) == sorted(i["url"] for i in first)
    kinds = client.get("/api/images", params={"kind": "illustration"}).json()
    assert kinds["total"] == 18


def test_kites_join_an_existing_catalogue_once(client):
    """Design v3.2's images are last in the gallery, and starting again never brings back a deleted one."""
    from app.seed import add_kites, seed
    last = client.get("/api/images", params={"page_size": 4, "page": 10}).json()["items"]
    assert [i["code"] for i in last] == ["AB-kite4"]
    kites = client.get("/api/images", params={"collection": "uttarayan-in-ahmedabad"}).json()
    assert kites["total"] == 4 and [i["code"] for i in kites["items"]] == [f"AB-kite{n}" for n in (1, 2, 3, 4)]
    before = client.get("/api/images").json()["total"]
    seed()
    add_kites()
    assert client.get("/api/images").json()["total"] == before
    assert len([c for c in client.get("/api/collections").json() if c["slug"] == "uttarayan-in-ahmedabad"]) == 1


def test_search_and_filters(client):
    assert client.get("/api/images", params={"q": "diwali"}).json()["total"] == 3
    assert client.get("/api/images", params={"q": "fam"}).json()["total"] >= 2  # prefix match
    # Filler words are ignored and plurals match the singular.
    assert client.get("/api/images", params={"q": "show me families"}).json()["total"] == \
        client.get("/api/images", params={"q": "family"}).json()["total"] > 0
    assert client.get("/api/images", params={"q": "diyas"}).json()["total"] >= 2
    # "photos" in the query restricts the type.
    holi_photos = client.get("/api/images", params={"q": "holi photos"}).json()
    assert holi_photos["total"] == 2 and {i["code"] for i in holi_photos["items"]} == {"AB-holi", "AB-0"}
    assert client.get("/api/images", params={"q": "indian"}).json()["total"] == 37
    assert client.get("/api/images", params={"q": "!!!"}).json()["total"] == 0
    assert client.get("/api/images", params={"q": "zzzz"}).json()["total"] == 0
    assert client.get("/api/images", params={"q": '"); DROP TABLE images; --'}).status_code == 200
    travel = client.get("/api/images", params={"category": "travel"}).json()
    assert travel["total"] == 11 and all(i["category_slug"] == "travel" for i in travel["items"])
    assert client.get("/api/images", params={"collection": "in-the-workplace"}).json()["total"] == 5
    cart = client.get("/api/images", params={"codes": "AB-9,AB-c93d"}).json()
    assert cart["total"] == 2
    assert client.get("/api/images", params={"codes": ""}).json()["total"] == 0


def test_moods_random_and_recommend(client):
    calm = client.get("/api/images", params={"mood": "calm", "page_size": 50}).json()
    assert calm["total"] == 15 and all("calm" in i["moods"] for i in calm["items"])
    assert client.get("/api/images", params={"q": "bright"}).json()["total"] >= 12  # moods are searchable
    assert client.get("/api/images", params={"mood": "sad"}).status_code == 422
    rnd = client.get("/api/images", params={"sort": "random", "page_size": 37})
    assert rnd.json()["total"] == 37 and rnd.headers["cache-control"] == "private, no-store"

    recs = client.get("/api/images/recommend", params={"codes": "AB-4,AB-9"}).json()
    codes = [r["code"] for r in recs]
    assert codes and "AB-4" not in codes and "AB-9" not in codes
    assert recs[0]["category"] == "Food"
    assert client.get("/api/images/recommend", params={"codes": "nope"}).json() == []


def test_preview_download(client):
    before = client.get("/api/images/AB-1").json()["downloads"]
    r = client.get("/api/images/AB-1/preview")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    assert 'filename="AIStockBazar-AB-1-preview.jpg"' in r.headers["content-disposition"]
    with PILImage.open(io.BytesIO(r.content)) as p:
        assert p.format == "JPEG" and max(p.size) <= 1600
    assert client.get("/api/images/AB-1").json()["downloads"] == before + 1
    assert client.get("/api/images/AB-nope/preview").status_code == 404


def test_upload_edit_delete(client):
    files = {"file": ("holi.jpg", make_jpeg(), "image/jpeg")}
    form = {"title": "Holi in Mathura", "category": "festivals", "tags": "Holi, colours ,holi", "moods": "bright, warm"}
    assert client.post("/api/images", files=files, data=form).status_code == 401

    r = client.post("/api/images", files=files, data=form, headers=ADMIN)
    assert r.status_code == 201, r.text
    img = r.json()
    assert img["code"].startswith("AB-25") and img["tags"] == ["colours", "holi"]
    assert img["moods"] == ["warm", "bright"]
    assert (img["width"], img["height"], img["orientation"]) == (2400, 1600, "landscape")
    with PILImage.open(io.BytesIO(client.get(img["preview_url"]).content)) as p:
        assert max(p.size) == 1600
    with PILImage.open(io.BytesIO(client.get(img["thumb_url"]).content)) as p:
        assert max(p.size) == 480
    assert client.get("/api/images", params={"q": "mathura"}).json()["total"] == 1

    # The same file again is refused.
    dup = client.post("/api/images", files=files, data=form, headers=ADMIN)
    assert dup.status_code == 409 and img["code"] in dup.json()["detail"]

    # Unknown mood.
    odd = client.post("/api/images", files={"file": ("x.jpg", make_jpeg(300, 200), "image/jpeg")},
                      data={**form, "moods": "gloomy"}, headers=ADMIN)
    assert odd.status_code == 422 and "gloomy" in odd.json()["detail"]

    # Not an image.
    bad = client.post("/api/images", files={"file": ("x.jpg", b"not an image", "image/jpeg")}, data=form, headers=ADMIN)
    assert bad.status_code == 415

    # Originals are private.
    assert client.get(f"/api/images/{img['code']}/download").status_code == 401
    dl = client.get(f"/api/images/{img['code']}/download", headers=ADMIN)
    assert dl.status_code == 200 and dl.content[:2] == b"\xff\xd8"

    r = client.patch(f"/api/images/{img['code']}", json={"title": "Holi in Vrindavan", "status": "draft", "moods": ["calm"]}, headers=ADMIN)
    assert r.status_code == 200 and r.json()["title"] == "Holi in Vrindavan" and r.json()["moods"] == ["calm"]
    assert client.get("/api/images", params={"q": "vrindavan"}).json()["total"] == 0  # drafts are hidden
    assert client.get(f"/api/images/{img['code']}").status_code == 404
    client.patch(f"/api/images/{img['code']}", json={"status": "published"}, headers=ADMIN)
    assert client.get("/api/images", params={"q": "vrindavan"}).json()["total"] == 1
    assert client.get("/api/images", params={"q": "mathura"}).json()["total"] == 0

    assert client.delete(f"/api/images/{img['code']}", headers=ADMIN).status_code == 204
    assert client.get(f"/api/images/{img['code']}").status_code == 404
    assert client.get(img["thumb_url"]).status_code == 404


def test_bulk_upload_and_similar(client):
    files = [("files", (f"street_food_{i}.jpg", make_jpeg(800, 1200, (i * 40, 90, 120)), "image/jpeg")) for i in range(3)]
    r = client.post("/api/images/bulk", files=files, data={"category": "food", "tags": "street food,chaat"}, headers=ADMIN)
    assert r.status_code == 201, r.text
    body = r.json()
    assert len(body["created"]) == 3 and not body["errors"]
    assert body["created"][0]["title"].startswith("Street food")
    assert body["created"][0]["orientation"] == "portrait"
    sim = client.get(f"/api/images/{body['created'][0]['code']}/similar", params={"limit": 4}).json()
    # The two other street-food uploads share both tags, so they come first.
    assert len(sim) == 4 and {s["code"] for s in sim[:2]} == {c["code"] for c in body["created"][1:]}


def test_collections_admin(client):
    r = client.post("/api/collections", headers=ADMIN, json={
        "name": "Rajasthan diaries", "codes": ["AB-c93d", "AB-11"], "cover_code": "AB-c93d"})
    assert r.status_code == 201 and r.json()["count"] == 2 and r.json()["cover_url"]
    r = client.post("/api/collections/rajasthan-diaries/images", headers=ADMIN, json={"remove": ["AB-11"]})
    assert r.json()["count"] == 1


def test_newsletter(client):
    assert client.post("/api/newsletter", json={"email": "a@b.co"}).json()["message"].startswith("Subscribed")
    assert "already" in client.post("/api/newsletter", json={"email": "A@b.co"}).json()["message"]
    assert client.post("/api/newsletter", json={"email": "nope"}).status_code == 422


def test_admin_session_and_drafts(client):
    anon = client.get("/api/admin/session").json()
    assert anon["ok"] is False and anon["setup_needs_token"] is True
    s = client.get("/api/admin/session", headers=ADMIN).json()
    assert s["ok"] and s["role"] == "owner" and s["protected"] and s["max_upload_mb"] > 0 and "image/jpeg" in s["types"]
    assert s["moods"] == ["warm", "calm", "bright"]

    files = {"file": ("draft.jpg", make_jpeg(900, 600, (10, 200, 90)), "image/jpeg")}
    r = client.post("/api/images", files=files, headers=ADMIN,
                    data={"title": "Draft street scene", "category": "travel", "status": "draft"})
    code = r.json()["code"]
    assert r.json()["status"] == "draft"
    assert client.get("/api/images", params={"status": "draft"}).status_code == 401
    drafts = client.get("/api/images", params={"status": "draft"}, headers=ADMIN)
    assert drafts.headers["cache-control"] == "private, no-store"
    assert code in [i["code"] for i in drafts.json()["items"]]
    everything = client.get("/api/images", params={"status": "all", "page_size": 100}, headers=ADMIN).json()
    public = client.get("/api/images", params={"page_size": 100}).json()
    assert everything["total"] == public["total"] + drafts.json()["total"]
    client.delete(f"/api/images/{code}", headers=ADMIN)


def test_known_files_for_resumable_pushes(client):
    import hashlib

    data = make_jpeg(color=(12, 140, 90))
    digest = hashlib.sha256(data).hexdigest()
    other = "0" * 64
    body = {"sha256": [digest, other]}
    assert client.post("/api/admin/known", json=body).status_code == 401
    assert client.post("/api/admin/known", json=body, headers=ADMIN).json() == {"known": {}}

    made = client.post(
        "/api/images", headers=ADMIN, files={"file": ("teal.jpg", data, "image/jpeg")},
        data={"title": "Teal test card", "category": "travel"},
    ).json()
    known = client.post("/api/admin/known", json=body, headers=ADMIN).json()["known"]
    assert known == {digest: made["code"]}
    # The same file again is refused as a duplicate, which uploaders treat as "already there".
    again = client.post(
        "/api/images", headers=ADMIN, files={"file": ("teal-again.jpg", data, "image/jpeg")},
        data={"title": "Teal test card", "category": "travel"},
    )
    assert again.status_code == 409
    assert client.post("/api/admin/known", json={"sha256": ["not-a-hash"]}, headers=ADMIN).status_code == 422
    client.delete(f"/api/images/{made['code']}", headers=ADMIN)


def test_parallel_uploads_do_not_lock(client):
    """Several uploads saving at once all succeed (SQLite used to refuse some with "database is locked")."""
    from concurrent.futures import ThreadPoolExecutor

    def up(i):
        return client.post(
            "/api/images", headers=ADMIN, files={"file": (f"p{i}.jpg", make_jpeg(800, 600, (i * 9 % 256, 30, 200)), "image/jpeg")},
            data={"title": f"Parallel {i}", "category": "travel", "tags": f"parallel,t{i}"},
        )

    with ThreadPoolExecutor(6) as pool:
        results = list(pool.map(up, range(18)))
    assert [r.status_code for r in results] == [201] * 18
    for r in results:
        client.delete(f"/api/images/{r.json()['code']}", headers=ADMIN)


def _histogram(jpeg: bytes) -> list[int]:
    """What the website computes in the browser: 56x56 on white, 6x6x6 RGB bins."""
    from app import colour
    im = PILImage.open(io.BytesIO(jpeg)).convert("RGB").resize((56, 56))
    raw = im.tobytes()
    return colour.histogram(zip(raw[0::3], raw[1::3], raw[2::3]))


def test_colour_match(client):
    # A teal reference finds the teal upload first; a red one never does.
    teal = make_jpeg(900, 600, (20, 150, 160))
    up = client.post("/api/images", headers=ADMIN, files={"file": ("teal.jpg", teal, "image/jpeg")},
                     data={"title": "Teal wall", "category": "lifestyle"})
    assert up.status_code == 201
    code = up.json()["code"]
    best = client.post("/api/images/colour-match", json={"bins": _histogram(make_jpeg(300, 300, (25, 145, 165)))}).json()
    assert best[0]["code"] == code
    red = client.post("/api/images/colour-match", json={"bins": _histogram(make_jpeg(300, 300, (230, 20, 20))), "limit": 5}).json()
    assert code not in [i["code"] for i in red]
    # The reference itself can be left out, and drafts never show.
    assert code not in [i["code"] for i in client.post("/api/images/colour-match", json={"bins": _histogram(teal), "exclude": code}).json()]
    client.patch(f"/api/images/{code}", headers=ADMIN, json={"status": "draft"})
    assert code not in [i["code"] for i in client.post("/api/images/colour-match", json={"bins": _histogram(teal)}).json()]
    # Wrong histogram sizes are refused.
    assert client.post("/api/images/colour-match", json={"bins": [1, 2, 3]}).status_code == 422
    client.delete(f"/api/images/{code}", headers=ADMIN)


def test_phone_jpeg_with_a_second_picture_inside():
    import io

    from PIL import Image

    from app import imaging

    buf = io.BytesIO()
    Image.new("RGB", (900, 600), "red").save(buf, "MPO", save_all=True, append_images=[Image.new("RGB", (90, 60), "blue")])
    done = imaging.process(buf.getvalue())
    assert (done.ext, done.width, done.height) == (".jpg", 900, 600) and imaging.small_jpeg(buf.getvalue())


def test_search_understands_buyers(client):
    def find(q, **more):
        r = client.get("/api/images", params={"q": q, **more}).json()
        return r, {i["code"] for i in r["items"]}

    diwali = find("diwali")[1]
    for q in ("deepavali", "दिवाली"):
        r, codes = find(q)
        assert codes == diwali and r["match"] == "all" and r["corrected"] is None
    r, codes = find("diwalli")
    assert codes == diwali and r["corrected"] == "diwali"
    assert find("patang")[1] == {f"AB-kite{n}" for n in (1, 2, 3, 4)} and "AB-5" in find("woman in saree")[1]
    assert find("tea")[1] == {"AB-9", "AB-a7c5"}  # not "team"
    # A real word the catalogue lacks is not turned into another one.
    for q in ("horse", "car", "doctors office zebra qwerty plumber giraffe wxyz"):
        assert find(q)[0]["total"] == 0 and find(q)[0]["corrected"] is None
    # No image has every word: the nearest ones, said openly. Filters still apply.
    r, codes = find("camel desert helicopter")
    assert r["match"] == "closest" and r["items"][0]["code"] == "AB-c93d"
    assert find("camel desert helicopter", category="food")[0]["total"] == 0
    first = find("office laptop zebra", page_size=1)[0]
    assert first["has_more"] and find("office laptop zebra", page_size=1, page=2)[1] != {first["items"][0]["code"]}
    assert find("diwalli", sort="price_asc")[1] == diwali


def test_popular_images_win_near_ties_only(client):
    ids = []
    for n, title in enumerate(("Quokka asleep", "Quokka asleep", "Wild garden")):
        r = client.post("/api/images", headers=ADMIN, files={"file": (f"q{n}.jpg", make_jpeg(300 + n, 200), "image/jpeg")},
                        data={"title": title, "category": "travel", "tags": "quokka" if n == 2 else "animal", "price_inr": "10"})
        ids.append(r.json()["code"])
    from sqlalchemy import update

    from app.db import SessionLocal
    from app.models import Image
    with SessionLocal() as db:
        db.execute(update(Image).where(Image.code.in_([ids[0], ids[2]])).values(downloads=500))
        db.commit()
    assert [i["code"] for i in client.get("/api/images", params={"q": "quokka"}).json()["items"]] == ids
    for code in ids:
        client.delete(f"/api/images/{code}", headers=ADMIN)


def test_words():
    from app import words
    assert words.stem("beaches") == "beach" and words.stem("glass") == "glass" and "running" in words.forms("run")
    assert words.distance("kerela", "kerala") == 1 and words.distance("horse", "house") > 1
    known = {w: (w, 1) for w in ("himalaya", "wedding", "river", "planet")}
    assert words.closest("himalya", known) == "himalaya" and words.closest("weddding", known) == "wedding"
    assert words.closest("diver", known) is None and words.closest("plane", known) is None
