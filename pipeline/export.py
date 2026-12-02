"""Write the pipeline -> app data contract (see the plan's "Data Contract")."""
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

from pipeline.extract import Item

CHUNK_SIZE = 500
SETS = ("movie", "serial")
_CHUNK_FILE_RE = re.compile(r"^(movie|serial)\.d\.(\d+)\.json$")


def content_tag(data: bytes) -> str:
    """Short fingerprint of a file's bytes. The app puts it in the file's URL, so a phone
    downloads a data file again only when its content really changed."""
    return hashlib.sha1(data).hexdigest()[:12]


def _write(path: Path, obj) -> str:
    """Write compact JSON; returns the content tag of what was written."""
    data = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)
    return content_tag(data)


def _people_table(items: list[Item]) -> dict:
    """Every person of the set once, most frequent first (small numbers for the busiest
    people keep the file short), and per item the positions of its cast and directors."""
    def key(p):
        return p.id or (p.name, p.alt)

    freq = Counter(key(p) for it in items for p in it.cast + it.directors)
    first = {}
    for it in items:
        for p in it.cast + it.directors:
            first.setdefault(key(p), p)
    order = sorted(first, key=lambda k: (-freq[k], first[k].name, first[k].alt, first[k].id))
    pos = {k: i for i, k in enumerate(order)}
    return {
        "ka": [first[k].name for k in order],
        "en": [first[k].alt for k in order],
        "cast": [[pos[key(p)] for p in it.cast] for it in items],
        "dir": [[pos[key(p)] for p in it.directors] for it in items],
    }


def export(items_by_set: dict[str, list[Item]], nb_by_set: dict, out_dir: Path, version: str) -> None:
    """nb_by_set[set] = (positions, scores) as returned by similarity.neighbours,
    with positions referring to items_by_set[set] in the given order."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    freq = Counter(g for items in items_by_set.values() for it in items for g in it.genres)
    genres = sorted(freq, key=lambda g: (-freq[g], g))
    genre_index = {g: i for i, g in enumerate(genres)}
    meta = {"version": version, "genres": genres, "sets": {}, "files": {}}
    written = set()

    def write(name, obj):
        meta["files"][name] = _write(out_dir / name, obj)

    for kind in SETS:
        items = items_by_set.get(kind, [])
        nb_n, nb_s = nb_by_set.get(kind, ([], []))
        # Contract: position = index after sorting by id ascending.
        order = sorted(range(len(items)), key=lambda i: items[i].id)
        new_pos = {old: new for new, old in enumerate(order)}
        items = [items[i] for i in order]
        nb_n = [[new_pos[q] for q in nb_n[i]] for i in order]
        nb_s = [[int(v) for v in nb_s[i]] for i in order]

        write(f"{kind}.index.json", {
            "id": [it.id for it in items],
            "ka": [it.title_ka for it in items],
            "en": [it.title_en for it in items],
            "year": [it.year for it in items],
            "g": [[genre_index[g] for g in it.genres] for it in items],
            "nd": [0 if it.description else 1 for it in items],
        })
        write(f"{kind}.nb.json", {"n": nb_n, "s": nb_s})
        write(f"{kind}.people.json", _people_table(items))
        # What the map's card shows at once, without waiting for a detail chunk.
        write(f"{kind}.card.json", {"img": [it.image for it in items],
                                    "imdb": [it.imdb_rating for it in items],
                                    "imdbId": [it.imdb_id for it in items]})
        chunks = -(-len(items) // CHUNK_SIZE)
        for k in range(chunks):
            part = items[k * CHUNK_SIZE:(k + 1) * CHUNK_SIZE]
            name = f"{kind}.d.{k}.json"
            write(name, {"desc": [it.description for it in part],
                         "img": [it.image for it in part],
                         "url": [it.url for it in part],
                         "imdb": [it.imdb_rating for it in part],
                         "imdbId": [it.imdb_id for it in part]})
            written.add(name)
        meta["sets"][kind] = {"count": len(items), "chunkSize": CHUNK_SIZE, "chunks": chunks}

    for path in out_dir.iterdir():  # chunks left over from a larger, older export
        if _CHUNK_FILE_RE.match(path.name) and path.name not in written:
            path.unlink()
    _write(out_dir / "meta.json", meta)
