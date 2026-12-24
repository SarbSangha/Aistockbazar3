"""Search by colour: find the images whose colours are closest to a reference picture.

Each image keeps a 6x6x6 RGB histogram of a 56x56 copy of itself (216 counts), the same
measure the website computes in the visitor's browser for their reference file, so the
file itself never leaves their device. Similarity is the Bhattacharyya coefficient
(sum of sqrt(p*q) over the bins): 1 for identical colour mixes, 0 for none in common.

The histograms are sparse (a photo uses a few dozen of the 216 bins), so the matcher keeps
an inverted index per bin in memory and only walks the bins the reference uses. That keeps
a search over tens of thousands of images well under a second. The index is rebuilt when
the published catalogue changes.
"""
import heapq
import math
import struct
import threading

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import Image

BINS = 216
SIDE = 56
_PACK = struct.Struct(f"<{BINS}H")


def histogram(rgb_pixels) -> list[int]:
    """216 counts from an iterable of (r, g, b)."""
    counts = [0] * BINS
    for r, g, b in rgb_pixels:
        counts[(r * 6 >> 8) * 36 + (g * 6 >> 8) * 6 + (b * 6 >> 8)] += 1
    return counts


def pack(counts: list[int]) -> bytes:
    return _PACK.pack(*(min(c, 65535) for c in counts))


def unpack(data: bytes) -> tuple[int, ...]:
    return _PACK.unpack(data)


def _normalised_roots(counts) -> list[tuple[int, float]]:
    total = float(sum(counts))
    if total <= 0:
        return []
    return [(i, math.sqrt(c / total)) for i, c in enumerate(counts) if c > 0]


class _Index:
    def __init__(self):
        self.key = None
        self.ids: list[int] = []
        self.by_bin: list[list[tuple[int, float]]] = [[] for _ in range(BINS)]


_index = _Index()
_lock = threading.Lock()


def _current(db: Session) -> _Index:
    published = (Image.status == "published") & Image.palette.is_not(None)
    key = tuple(db.execute(select(func.count(Image.id), func.max(Image.updated_at), func.max(Image.id)).where(published)).one())
    with _lock:
        if _index.key == key:
            return _index
        fresh = _Index()
        for n, (image_id, data) in enumerate(db.execute(select(Image.id, Image.palette).where(published).order_by(Image.id))):
            fresh.ids.append(image_id)
            for b, root in _normalised_roots(unpack(data)):
                fresh.by_bin[b].append((n, root))
        fresh.key = key
        _index.__dict__.update(fresh.__dict__)
        return _index


def match(db: Session, reference: list[float], limit: int, exclude_id: int | None = None) -> list[int]:
    """Image ids, best colour match first."""
    index = _current(db)
    scores = [0.0] * len(index.ids)
    for b, root in _normalised_roots(reference):
        for n, value in index.by_bin[b]:
            scores[n] += root * value
    best = heapq.nlargest(limit + 1, range(len(scores)), key=scores.__getitem__)
    return [index.ids[n] for n in best if scores[n] > 0 and index.ids[n] != exclude_id][:limit]
