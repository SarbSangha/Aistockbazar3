"""Seed the database with the option 3 catalogue: the design's 33 images, moods and collections,
then the four Uttarayan images that design v3.2 added.

Run:  python -m app.seed          (adds seed data if the database is empty, and the v3.2 images if missing)
      python -m app.seed --reset  (deletes every image, category and collection first)

Codes are "AB-" + the design's file name (AB-holi, AB-2, ...). The homepage hero links to
AB-rajasthan, AB-alleppey and AB-holi, and Style Match starts from a few of the others,
so keep those in the catalogue. "More to explore" uses more of them (frontend/src/lib.js).
"""
import hashlib
import json
import logging
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import delete, func, select

from . import services
from .config import SEED_DIR
from .db import migrate, session_scope
from .models import Category, Collection, Image, Tag, collection_images

log = logging.getLogger("seed")

CATEGORIES = ["People", "Travel", "Festivals", "Business", "Food", "Lifestyle"]

# In the design's order, which is newest first on the site.
# (file stem, title, category, search terms, mood). The first 15 are photos, the rest illustrations.
IMAGES = [
    ("holi", "Holi with friends", "Festivals", "people lifestyle pink portrait celebration gulal colour joy festival holi group friends", "bright"),
    ("2", "Hawa Mahal, Jaipur", "Travel", "architecture palace pink rajasthan heritage historic city landmark tourism cities birds culture jaipur", "bright"),
    ("7", "Three smiles at home", "People", "family joint grandparents parents father mother daughter woman elderly couple lifestyle laughing happy generations senior home", "warm"),
    ("6", "Kerala backwaters", "Travel", "houseboat palm boat water trees nature landscape green tropical lake reflection tourism alleppey kerala", "calm"),
    ("3", "A studio in Bengaluru", "Business", "people working office employees meeting laptop team entrepreneur startup woman man collaboration designer bangalore bengaluru", "calm"),
    ("5", "Lighting diyas for Diwali", "Festivals", "diya festive lights woman night sari deepavali candle people celebration ethnic culture tradition festival diwali", "warm"),
    ("1", "Sunrise in the Himalayas", "Travel", "mountains nature landscape snow himachal forest valley hill sunrise hills outdoors himalayas", "calm"),
    ("4", "A North Indian thali", "Food", "curry dining dal roti lunch dinner delicious kitchen plate food traditional naan thali", "warm"),
    ("11", "Portrait in Jodhpur", "People", "heritage culture blue rajasthan man turban red travel mustache old senior traditional ethnic jodhpur", "bright"),
    ("8", "Mumbai after dark", "Travel", "skyline night sunset travel sea link bridge bombay buildings city cities architecture urban mumbai", "bright"),
    ("9", "Cutting chai", "Food", "tea drink coffee cafe glass hot steam street morning pouring lifestyle chai", "warm"),
    ("0", "Holi in full colour", "Festivals", "holi woman colourful pink festival colours people portrait joy girl spring powder gulal happy", "bright"),
    ("10", "Light in the living room", "Lifestyle", "apartment real estate interior design furniture home window plants sofa living room", "calm"),
    ("alleppey", "Dawn on the backwaters", "Travel", "kerala lake alappuzha alleppey boat palm trees houseboat reflections water morning mist green landscape nature", "calm"),
    ("rajasthan", "Sunlight on the dunes", "People", "sari woman gold traditional portrait desert fashion culture orange travel veil rajasthan thar sand dunes heritage", "warm"),
    ("a2d1", "Diwali lights", "Festivals", "diyas lamps celebration festival night candles diwali", "warm"),
    ("c364", "A new apartment", "Lifestyle", "sunlit living room house interior furniture real estate home apartment", "calm"),
    ("a7c5", "Morning chai", "Food", "tea vendor roadside cafe drink stall chai morning", "warm"),
    ("29bc", "Team review", "Business", "bengaluru people office startup meeting laptop work team", "calm"),
    ("16d5", "Houseboat in Kerala", "Travel", "backwaters nature coconut trees water houseboat kerala", "calm"),
    ("1b32", "Making roti", "Food", "kitchen home dinner thali roti cooking", "warm"),
    ("e90c", "Thali from above", "Food", "meal plate dinner lunch spices curry thali", "bright"),
    ("6d77", "Planning the launch", "Business", "founders startup people work office team planning", "calm"),
    ("c44f", "Mumbai at dusk", "Travel", "skyline sunset night city urban buildings mumbai", "bright"),
    ("3551", "Rooftop yoga", "Lifestyle", "health fitness yoga sunrise person wellness rooftop", "calm"),
    ("fda5", "Evening in Goa", "Travel", "couple beach palm sunset ocean nature people goa", "calm"),
    ("1b81", "At the clinic", "People", "doctor consulting patient healthcare elderly hospital clinic", "calm"),
    ("62ec", "Festival of lights", "Festivals", "diwali firework crowd people night", "bright"),
    ("af1d", "An evening together", "People", "family couple home sunset evening", "warm"),
    ("bc1c", "Office corridor", "Business", "interior office work corporate", "calm"),
    ("c373", "Himalayan peaks", "Travel", "mountain snow nature landscape blue hills himalayas peaks", "calm"),
    ("c93d", "Thar at sunrise", "Travel", "camel desert rajasthan dunes sand thar sunrise", "warm"),
    ("e6ec", "A colourful gathering", "Festivals", "holi family festival crowd people colourful", "bright"),
]
PHOTO_COUNT = 15

# name, description, featured on the homepage, image stems (the first is the cover)
COLLECTIONS = [
    ("Celebrations", "Holi colour, Diwali light and the crowds in between.", True, "5 holi 0 62ec a2d1 e6ec"),
    ("Across India", "From desert dunes to Himalayan peaks and Goan beaches.", True, "2 11 rajasthan 8 alleppey c93d 6 1 fda5"),
    ("Everyday India", "Family, work, chai and quiet mornings at home.", False, "7 3 10 9 1b32 3551 af1d"),
    ("Food & drink", "Thalis, chai and home kitchens.", True, "4 9 a7c5 1b32 e90c"),
    ("In the workplace", "Studios, teams and clinics.", False, "3 29bc 6d77 bc1c 1b81"),
    ("Quiet escapes", "Backwaters, mountains and empty beaches.", False, "alleppey 6 1 c373 fda5 16d5"),
]

# Added by design v3.2: "Fresh arrivals" on the homepage, and a collection of their own.
KITES = [
    ("kite1", "Ready for Uttarayan", "Festivals", "woman yellow kurta paper kite makar sankranti pink rooftop portrait", "bright"),
    ("kite2", "Up on the terrace", "Festivals", "siblings brother sister kite happy makar sankranti rooftop family", "bright"),
    ("kite3", "Til laddoos to share", "Food", "woman festive sweets sesame laddoo laddu plate makar sankranti dessert", "bright"),
    ("kite4", "Kites over Ahmedabad", "Travel", "rooftop sky woman kite city makar sankranti", "calm"),
]
KITE_TERMS = " ahmedabad uttarayan kite festival gujarat people"
KITE_COLLECTION = ("Uttarayan in Ahmedabad", "Kites, rooftops and til laddoos.")


def code_for(stem: str) -> str:
    return f"AB-{stem}"


def slugify(name: str) -> str:
    return "-".join(name.lower().replace(",", "").replace("&", "and").split())


def add_kites() -> None:
    """Add the v3.2 images to a catalogue seeded from the design, once: the collection marks it as done,
    so images the owner deletes later stay deleted."""
    slug = slugify(KITE_COLLECTION[0])
    with session_scope() as db:
        services.write_lock(db, "catalogue")
        if db.scalar(select(Collection.id).where(Collection.slug == slug)):
            return
        # Only where the design's own images are: leave a catalogue the owner built from scratch alone.
        oldest = db.scalar(select(func.min(Image.created_at)).where(Image.code.in_([code_for(i[0]) for i in IMAGES])))
        if oldest is None:
            return
        cats = {c.name: c.slug for c in db.scalars(select(Category))}
        now = datetime.now(timezone.utc).replace(microsecond=0)
        ids = []
        for i, (stem, title, cat, terms, mood) in enumerate(KITES, 1):
            image = db.scalars(select(Image).where(Image.code == code_for(stem))).first()
            if image is None:
                data = (SEED_DIR / f"{stem}.jpg").read_bytes()
                image = services.find_duplicate(db, hashlib.sha256(data).hexdigest())  # already uploaded by hand
            if image is None and cat in cats:
                image = services.create_image(db, data, services.ImageMeta(
                    title=title, category=cats[cat], tags=services.clean_tags((terms + KITE_TERMS).split()),
                    kind="photo", price_inr=1499, code=code_for(stem), moods=[mood],
                    created_at=oldest - timedelta(hours=i),  # last in the gallery, as in the design
                ))
            if image is not None:
                ids.append(image.id)
        name, description = KITE_COLLECTION
        order = db.scalar(select(func.max(Collection.sort_order))) or 0
        col = Collection(slug=slug, name=name, description=description, featured=False, sort_order=order + 1,
                         cover_image_id=ids[0] if ids else None)
        db.add(col)
        db.flush()
        if ids:
            db.execute(collection_images.insert(), [
                {"collection_id": col.id, "image_id": image_id, "added_at": now - timedelta(seconds=k)}
                for k, image_id in enumerate(ids)
            ])
    log.info("Added %d Uttarayan images.", len(ids))


def seed(reset: bool = False) -> None:
    _seed_design(reset)
    add_kites()
    describe_samples()


def describe_samples() -> None:
    """Give the sample images fuller details (written by Claude), unless someone has changed them already."""
    details = json.loads(Path(__file__).with_name("sample_details.json").read_text(encoding="utf-8"))
    old = {code_for(stem): (title, stem) for stem, title, *_ in IMAGES + KITES}
    with session_scope() as db:
        todo = db.scalars(select(Image).where(Image.code.in_(old), Image.description == "")).unique().all()
        for image in todo:
            title, stem = old[image.code]
            if image.title == title and stem in details:
                services.update_image(db, image, {**details[stem], "publish_anyway": True})


def _seed_design(reset: bool) -> None:
    with session_scope() as db:
        if reset:
            for image in db.scalars(select(Image)):
                services.remove_files(image)
            for model in (collection_images, Image, Tag, Collection, Category):
                db.execute(delete(model))
        elif db.scalar(select(func.count()).select_from(Image)):
            return

        cats = {}
        for i, name in enumerate(CATEGORIES):
            cats[name] = Category(slug=slugify(name), name=name, sort_order=i)
            db.add(cats[name])
        db.flush()

        now = datetime.now(timezone.utc).replace(microsecond=0)
        by_stem: dict[str, Image] = {}
        for i, (stem, title, cat, terms, mood) in enumerate(IMAGES):
            photo = i < PHOTO_COUNT
            meta = services.ImageMeta(
                title=title, category=cats[cat].slug, tags=services.clean_tags(terms.split()),
                kind="photo" if photo else "illustration", price_inr=1499 if photo else 999,
                model_released=photo, code=code_for(stem), created_at=now - timedelta(hours=i),
                moods=[mood],
            )
            by_stem[stem] = services.create_image(db, (SEED_DIR / f"{stem}.jpg").read_bytes(), meta)

        for name, cat in cats.items():
            cat.cover_image_id = next(by_stem[s].id for s, _, c, _, _ in IMAGES if c == name)

        for order, (name, description, featured, stems) in enumerate(COLLECTIONS):
            ids = [by_stem[s].id for s in stems.split()]
            col = Collection(slug=slugify(name), name=name, description=description, featured=featured,
                             sort_order=order, cover_image_id=ids[0])
            db.add(col)
            db.flush()
            db.execute(collection_images.insert(), [
                # Earlier members get a later timestamp, so "newest added" keeps this order.
                {"collection_id": col.id, "image_id": image_id, "added_at": now - timedelta(seconds=k)}
                for k, image_id in enumerate(ids)
            ])

    log.info("Seeded %d images, %d categories, %d collections.", len(IMAGES), len(CATEGORIES), len(COLLECTIONS))


if __name__ == "__main__":
    migrate()
    seed(reset="--reset" in sys.argv)
