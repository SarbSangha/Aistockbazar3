"""Full-text search over each image's title, tags (with category, place and event) and description.

SQLite uses an FTS5 index, Postgres a GIN-indexed tsvector column (see migration 0005).

How a search is answered:
1. Each typed word stands for its forms and for words that mean the same (words.py): "saree" finds "sari",
   "patang" finds "kite". A word that is nowhere in the catalogue is tried as a beginning ("fam" finds
   "family") and then as a spelling slip ("diwalli" finds "diwali").
2. Images must match every word. If none does, the images matching the most words are shown as "closest".
3. Best first: text relevance, where a title word counts more than a tag and a tag more than the description,
   x (1 + a small boost for downloads).
"""
import math
import re
import threading
import time
import unicodedata
from dataclasses import dataclass, field

from sqlalchemy import ColumnElement, Float, Select, cast, func, literal, literal_column, select, text, union_all
from sqlalchemy.orm import Session

from . import words as meaning
from .config import IS_SQLITE
from .models import Category, Image, Tag, image_tags

# Letters and digits plus the combining marks of Indian scripts (Devanagari to Malayalam).
_WORD = re.compile(r"(?:[^\W_]|[\u0900-\u0DFF])+")
MAX_TERMS = 8
# Title, tags, description. Small on purpose: BM25 flattens large weights, and a tag would nearly equal a title.
WEIGHTS = (1.0, 0.4, 0.1)
POPULAR_BOOST = 0.15  # at most: popularity only settles near ties
VOCABULARY_SECONDS = 300

# Words that say nothing about the picture ("show me photos of a family").
STOPWORDS = frozenset(
    "a an and the of in with at for on to from by is are my our me i you can please some need want looking give show find "
    "image images stock picture pictures photo photos pic pics illustration illustrations hd 4k free download "
    "ka ki ke mein".split()
)
_KIND_WORDS = {"photo": "photo", "photos": "photo", "illustration": "illustration", "illustrations": "illustration"}
_EVERYWHERE = {"india", "indian", "bharat", "भारत", "भारतीय"}  # true of the whole site, so they never tell images apart


def terms(q: str | None) -> list[str]:
    return _WORD.findall((q or "").lower())[:MAX_TERMS]


def parse(q: str | None) -> tuple[list[str], str | None]:
    """Split a typed query into search words (as typed) and an implied image type ("holi photos")."""
    typed = _WORD.findall(meaning.tidy(q or ""))
    kind = next((_KIND_WORDS[w] for w in typed if w in _KIND_WORDS), None)
    kept = list(dict.fromkeys(w for w in typed if w not in STOPWORDS))
    return [w for w in kept if w not in _EVERYWHERE][:MAX_TERMS], kind


def index_word(word: str) -> str:
    """One word as the index stores it: plain letters and digits, so every database treats all scripts alike."""
    word = meaning.tidy(word)
    plain = "".join(c for c in unicodedata.normalize("NFKD", word) if not unicodedata.combining(c))
    return plain if plain.isascii() else "u" + "".join(f"{ord(c):04x}" for c in word)  # "café" to "cafe", "चाय" to a code


def index_text(*parts: str | None) -> str:
    return " ".join(index_word(w) for p in parts if p for w in _WORD.findall(p))


@dataclass
class Plan:
    """What to look for: one group of alternatives per word that the catalogue knows."""
    groups: list[list[str]] = field(default_factory=list)  # a trailing * means "begins with"
    need: int = 0  # how many groups an image must match; 0 finds nothing
    match: str = "all"  # all | closest
    corrected: str | None = None  # the query as it was understood, when a spelling slip was fixed


def _hits(groups: list[list[str]], name: str) -> Select:
    """Image ids and scores (more is better) that match every group."""
    groups = [[index_word(w.rstrip("*")) + ("*" if w.endswith("*") else "") for w in g] for g in groups]
    if IS_SQLITE:  # words are letters and digits only, so quoting is safe
        one = [" OR ".join(f'{{search_title search_tags}} : "{w[:-1]}"*' if w.endswith("*") else f'"{w}"' for w in g) for g in groups]
        query = " AND ".join(f"({x})" for x in one)
        return (
            select(literal_column("rowid").label("id"), (-literal_column(f"bm25(images_fts, {', '.join(map(str, WEIGHTS))})", Float)).label("score"))
            .select_from(text("images_fts"))
            .where(text(f"images_fts MATCH :{name}").bindparams(**{name: query}))
        )
    one = [" | ".join(f"{w[:-1]}:*AB" if w.endswith("*") else w for w in g) for g in groups]
    tsq = func.to_tsquery("simple", " & ".join(f"({x})" for x in one))
    vector = literal_column("images.search_vector")
    return select(Image.id.label("id"), func.ts_rank(vector, tsq).label("score")).where(vector.op("@@")(tsq))


def _any(db: Session, groups: list[list[str]], visible: ColumnElement) -> bool:
    hits = _hits(groups, "probe").subquery("probe_hits")
    return db.scalar(select(Image.id).join(hits, hits.c.id == Image.id).where(visible).limit(1)) is not None


_vocabulary: tuple[float, dict[str, tuple[str, int]]] = (0.0, {})
_vocabulary_lock = threading.Lock()


def _catalogue_words(db: Session) -> dict[str, tuple[str, int]]:
    """Words in published titles, tags and categories, to compare spelling slips with. Read again every few minutes."""
    global _vocabulary
    with _vocabulary_lock:
        until, known = _vocabulary
        if time.monotonic() < until:
            return known
        uses: dict[str, int] = {}
        published = Image.status == "published"
        tags = (select(Tag.name, func.count()).join(image_tags, image_tags.c.tag_id == Tag.id)
                .join(Image, Image.id == image_tags.c.image_id).where(published).group_by(Tag.name))
        rows = [*db.execute(tags), *((t, 1) for t in db.scalars(select(Image.title).where(published))),
                *((c, 1) for c in db.scalars(select(Category.name)))]
        for written, n in rows:
            for w in _WORD.findall(written.lower()):
                uses[w] = uses.get(w, 0) + n
        known = dict(meaning.VOCABULARY)
        for w, n in sorted(uses.items(), key=lambda x: x[1]):  # the commonest way of writing it wins
            known[meaning.stem(w)] = (w, n)
        _vocabulary = (time.monotonic() + VOCABULARY_SECONDS, known)
        return known


def forget_vocabulary() -> None:
    global _vocabulary
    _vocabulary = (0.0, {})


def plan(db: Session, typed: list[str], status: str = "published") -> Plan:
    """Work out what to look for among the images the asker can see: visitors the published ones, admins drafts too."""
    visible = literal(True) if status == "all" else Image.status == status
    out, fixed = Plan(), dict[str, str]()
    for word in typed:
        root = meaning.stem(word)
        group = [*dict.fromkeys([word, *meaning.alternatives(root)])]
        if not _any(db, [group], visible):
            group = [root + "*"]
            if meaning.known(root):  # a real word we have no picture of: "car" must not show cards
                continue
            if not _any(db, [group], visible):
                other = meaning.closest(root, _catalogue_words(db))
                group = meaning.alternatives(other) if other else []
                if not other or not _any(db, [group], visible):
                    continue  # the catalogue has nothing like it
                fixed[word] = _catalogue_words(db)[other][0]
        out.groups.append(group)
    if fixed:
        out.corrected = " ".join(fixed.get(w, w) for w in typed)
    if not out.groups:
        return out
    if len(out.groups) == len(typed) and _any(db, out.groups, visible):
        out.need = len(out.groups)
        return out
    out.match = "closest"
    counted = _counted(out).subquery("counted")
    most = db.scalar(select(func.max(counted.c.n)).join(Image, Image.id == counted.c.id).where(visible)) or 0
    least = math.ceil(len(typed) / 3)  # one word out of many is not a match
    # Close to the best that can be had: with three words matched somewhere, one-word matches are noise.
    out.need = max(least, most - 1) if most >= least else 0
    return out


def _counted(p: Plan) -> Select:
    # MATERIALIZED: SQLite can only score while reading the index, not later while grouping.
    parts = [_hits([g], f"g{n}").cte(f"word_{n}").prefix_with("MATERIALIZED") for n, g in enumerate(p.groups)]
    each = union_all(*(select(c.c.id, c.c.score) for c in parts)).subquery("each_word")
    return select(each.c.id, func.count().label("n"), func.sum(each.c.score).label("score")).group_by(each.c.id)


def apply(stmt: Select, p: Plan) -> tuple[Select, list[ColumnElement]]:
    """Restrict `stmt` to the images the plan asks for; returns it with its sort (best first)."""
    if not p.need:
        return stmt.where(literal(False)), [Image.created_at.desc()]
    if p.match == "all":
        found = _hits(p.groups, "fts").subquery("fts")
        order = []
    else:
        found = _counted(p).subquery("fts")
        stmt = stmt.where(found.c.n >= p.need)
        order = [found.c.n.desc()]
    downloads = cast(Image.downloads, Float)
    boost = 1.0 + POPULAR_BOOST * downloads / (downloads + 50.0)
    return stmt.join(found, found.c.id == Image.id), [*order, (found.c.score * boost).desc()]


def fill(image: Image) -> None:
    """Refresh what the index knows about an image. Call after changing any of its details."""
    image.search_title = index_text(image.title)
    image.search_tags = index_text(*(t.name for t in image.tags), image.category.name if image.category else "",
                                   image.location, image.event, image.code, image.kind)
    image.search_about = index_text(image.description, image.moods)
