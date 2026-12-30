"""Does search find the right pictures? Real-looking queries on the sample catalogue.

Add a line when a buyer's search goes wrong. Values are codes without "AB-"; None means nothing should be found.
Run from backend/ in its own process:  python -m pytest -q tests/test_search_quality.py
"""
import os
import tempfile

_tmp = tempfile.mkdtemp(prefix="aisb-test-")
os.environ.update(DATA_DIR=_tmp, DATABASE_URL=os.getenv("TEST_DATABASE_URL", ""), STORAGE="local", ADMIN_TOKEN="secret", SEED_ON_START="1")

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

QUERIES = {
    "chai": "9 a7c5",
    "tea": "9 a7c5",
    "diwali": "5 a2d1 62ec",
    "happy family at home": "7 af1d",
    "saree": "5 rajasthan",
    "woman in saree": "5 rajasthan",
    "diwalli": "5 a2d1 62ec",
    "himalyas": "1 c373",
    "rajastan": "11 rajasthan c93d",
    "banglore office": "3 29bc",
    "kerela": "6 alleppey 16d5",
    "familly": "7 af1d e6ec kite2",
    "parivar": "7 af1d e6ec kite2",
    "khana": "4 e90c 1b32",
    "patang": "kite1 kite2 kite4",
    "ghar": "7 10 c364",
    "mithai": "kite3",
    "pahad": "1 c373",
    "chapati": "4 1b32",
    "दिवाली": "5 a2d1 62ec",
    "चाय": "9 a7c5",
    "seaside": "fda5 8",
    "ladoo": "kite3",
    "corporate meeting": "3 29bc",
    "colleagues": "3 29bc 6d77",
    "medical": "1b81",
    "grandma": "7",
    "kids flying kites": "kite1 kite2 kite4",
    "indian family celebrating diwali": "5 a2d1 62ec",
    "sunset at the beach": "fda5",
    "old man with turban": "11",
    "camel in desert": "c93d",
    "business team working on laptop": "3 29bc",
    "cooking": "1b32",
    "elderly patient with doctor": "1b81",
    "mountain sunrise": "1",
    "sun": "1 c93d 3551 fda5 rajasthan c364 af1d c44f 8",
    "car": None,
    "zzzz": None,
    "exercise": "3551",
    "bride": None,
    "tiger": None,
    "airplane": None,
    "guitar": None,
    "chess": None,
    "football": None,
    "snow": "1 c373",
    "joyfull woman": "0 kite1 5 7",
    "mumbay": "8 c44f",
    "jaipur palace": "2",
    "house interior": "10 c364 bc1c",
    "living room with plants": "10",
    "morning tea": "9 a7c5",
    "startup founders": "3 6d77",
    "indian food plate": "4 e90c kite3",
    "boat on lake": "6 alleppey",
    "festival crowd": "62ec e6ec",
    "colorful powder": "0 holi",
    "deepawali lamps": "5 a2d1",
    "villa": None,
    "grandparents with children": "7",
    "makar sankranti sweets": "kite3",
    "sand dunes at sunrise": "c93d",
    "health checkup": "1b81 3551",
    "corporate office hallway": "bc1c",
    "hawa mahal": "2",
    "ahmdabad": "kite1 kite2 kite3 kite4",
    "travelling": "2 8 11 1 rajasthan",
    "fireworks": "62ec",
    "बाज़ार": None,
}


def test_search_quality():
    wrong, found, wanted = [], 0, 0
    with TestClient(app) as client:
        for q, codes in QUERIES.items():
            got = [i["code"][3:] for i in client.get("/api/images", params={"q": q, "page_size": 10}).json()["items"]]
            want = set((codes or "").split())
            found, wanted = found + len(want & set(got)), wanted + len(want)
            if (got if codes is None else not want & set(got[:3])):
                wrong.append((q, got))
    print(f"right in the top 3: {len(QUERIES) - len(wrong)} of {len(QUERIES)}; expected images in the top 10: {found} of {wanted}", wrong)
    assert len(wrong) <= 3 and found >= 0.9 * wanted, wrong
