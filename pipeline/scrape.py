"""Download g.movie (formerly gemovie.tv) movie/serial pages and keep only their structured data.

Usage: python3 pipeline/scrape.py [--limit N] [--rate 3.0] [--workers 4] [--refetch]

Reads the two sitemaps, fetches every page not yet stored, and appends one JSON
line per page to data/raw/pages.jsonl:

  {"key": "movie:1894", "type": "movie", "id": 1894, "url": "...", "v": 2,
   "lastmod": "...", "status": "ok" | "no_ld" | "http_404" | "error",
   "entity": {...ld+json Movie/TVSeries object, people slimmed down...} | null,
   "imdb": {"id": "tt0371746", "rating": 7.9} | null}

Resumable: keys already stored with status ok/no_ld/http_404 are skipped, so a
re-run only fetches new or previously failed pages. With --refetch, records
written by an older version of this script (no cast, director or IMDb data) are
fetched again too. Stdlib only.
"""
import argparse
import gzip
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "raw" / "pages.jsonl"
SITEMAPS = {
    "movie": "https://g.movie/movie_sitemap.xml",
    "serial": "https://g.movie/serial_sitemap.xml",
}
UA = "Mozilla/5.0 (compatible; movie-graph/1.0)"
FINAL = {"ok", "no_ld", "http_404", "http_410"}
# Version of the record format. 2 added cast, director/creator and IMDb data.
RECORD_VERSION = 2
URL_RE = re.compile(r"<url>\s*<loc>([^<]+)</loc>(?:\s*<lastmod>([^<]*)</lastmod>)?", re.S)
# The site moved from gemovie.tv to g.movie in November 2026; the old domain redirects.
PAGE_RE = re.compile(r"https://(?:g\.movie|gemovie\.tv)/(movie|serial)/(\d+)/")
LD_RE = re.compile(r'<script type="application/ld\+json">(.*?)</script>', re.S)
ENTITY_TYPES = {"Movie", "TVEpisode", "TVSeries"}
PEOPLE_KEYS = ("actor", "director", "creator")
# Bulky fields nothing downstream reads.
DROP_KEYS = ("producer", "productionCompany", "keywords", "containsSeason", "mainEntityOfPage")
PERSON_ID_RE = re.compile(r"/person/(\d+)")
IMDB_ID_RE = re.compile(r"imdb\.com/title/(tt\d+)")
IMDB_BLOCK_RE = re.compile(r'<a\b[^>]*class="fullimdb"[^>]*>(.*?)</a>', re.S)
IMDB_RATING_RE = re.compile(r"<span>\s*(\d{1,2}(?:\.\d)?)\s*</span>")


class RateLimiter:
    def __init__(self, per_second):
        self.interval = 1.0 / per_second
        self.lock = threading.Lock()
        self.next_at = time.monotonic()

    def wait(self):
        with self.lock:
            now = time.monotonic()
            at = max(now, self.next_at)
            self.next_at = at + self.interval
        time.sleep(max(0.0, at - now))

    def pause(self, seconds):
        with self.lock:
            self.next_at = max(self.next_at, time.monotonic() + seconds)


def fetch(url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Encoding": "gzip"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = resp.read()
        if resp.headers.get("Content-Encoding") == "gzip":
            body = gzip.decompress(body)
    return body.decode("utf-8", errors="replace")


def parse_sitemap(xml):
    """Return [(type, id, url, lastmod)] for every movie/serial URL in the sitemap."""
    pages = []
    for loc, lastmod in URL_RE.findall(xml):
        m = PAGE_RE.match(loc.strip())
        if m:
            pages.append((m.group(1), int(m.group(2)), loc.strip(), (lastmod or "").strip()))
    return pages


class EmptySitemap(RuntimeError):
    """A sitemap listed no movie/serial pages we recognise."""


def read_sitemaps(fetcher):
    """Return the pages of every sitemap. Raises EmptySitemap when one of them
    has no recognisable pages: that means the site changed (new domain, new URL
    shape, an error page), and carrying on would treat every stored title as
    removed."""
    pages = []
    for kind, sm in SITEMAPS.items():
        found = parse_sitemap(fetcher(sm))
        print(f"sitemap {kind}: {len(found)} pages", flush=True)
        if not found:
            raise EmptySitemap(f"no movie/serial pages recognised in the {kind} sitemap {sm}; "
                               "the site's domain or URL format has probably changed")
        pages.extend(found)
    return pages


def slim_people(value):
    """ld+json Person list -> [{"name", "alternateName"?, "id"?}], dropping everything else."""
    if isinstance(value, dict):
        value = [value]
    out = []
    for p in value if isinstance(value, list) else []:
        if not isinstance(p, dict) or not isinstance(p.get("name"), str) or not p["name"].strip():
            continue
        person = {"name": p["name"]}
        if isinstance(p.get("alternateName"), str) and p["alternateName"].strip():
            person["alternateName"] = p["alternateName"]
        m = PERSON_ID_RE.search(p["url"]) if isinstance(p.get("url"), str) else None
        if m:
            person["id"] = int(m.group(1))
        out.append(person)
    return out


def extract_entity(html):
    """Return the Movie/TVSeries ld+json object with its people slimmed down, or None."""
    for block in LD_RE.findall(html):
        try:
            data = json.loads(block)
        except ValueError:
            continue
        nodes = data.get("@graph", [data]) if isinstance(data, dict) else data
        for node in nodes if isinstance(nodes, list) else []:
            if isinstance(node, dict) and node.get("@type") in ENTITY_TYPES:
                for key in DROP_KEYS:
                    node.pop(key, None)
                for key in PEOPLE_KEYS:
                    if key in node:
                        node[key] = slim_people(node[key])
                return node
    return None


def extract_imdb(html, entity=None):
    """Return {"id": "tt...", "rating": 6.6}; either part may be missing. None when there is neither.

    The id comes from the entity's sameAs links (or the page's IMDb button), the
    rating from the page's IMDb button, the only place the site shows it."""
    out = {}
    same_as = entity.get("sameAs") if isinstance(entity, dict) else None
    if isinstance(same_as, str):
        same_as = [same_as]
    for link in same_as if isinstance(same_as, list) else []:
        m = IMDB_ID_RE.search(link) if isinstance(link, str) else None
        if m:
            out["id"] = m.group(1)
            break
    block = IMDB_BLOCK_RE.search(html)
    if block:
        if "id" not in out:
            m = IMDB_ID_RE.search(block.group(0))
            if m:
                out["id"] = m.group(1)
        m = IMDB_RATING_RE.search(block.group(1))
        if m and 0 < float(m.group(1)) <= 10:
            out["rating"] = float(m.group(1))
    return out or None


def load_done(min_version=0):
    """Keys that need no fetch: a final status, written by at least `min_version`."""
    done = set()
    if OUT.exists():
        with OUT.open(encoding="utf-8") as f:
            for line in f:
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if rec.get("status") in FINAL and rec.get("v", 1) >= min_version:
                    done.add(rec["key"])
    return done


def compact(path):
    """Rewrite pages.jsonl keeping only the last record of every key. Returns lines dropped."""
    latest, total = {}, 0
    with path.open(encoding="utf-8") as f:
        for line in f:
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            total += 1
            if isinstance(rec, dict) and isinstance(rec.get("key"), str):
                latest.pop(rec["key"], None)  # re-insert so the newest record keeps its place at the end
                latest[rec["key"]] = line if line.endswith("\n") else line + "\n"
    if len(latest) == total:
        return 0
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as out:
        out.writelines(latest.values())
    os.replace(tmp, path)
    return total - len(latest)


def scrape_one(page, limiter):
    kind, pid, url, lastmod = page
    rec = {"key": f"{kind}:{pid}", "type": kind, "id": pid, "url": url, "v": RECORD_VERSION,
           "lastmod": lastmod, "status": "error", "entity": None, "imdb": None}
    for attempt in range(4):
        limiter.wait()
        try:
            html = fetch(url)
            entity = extract_entity(html)
            rec["entity"] = entity
            rec["imdb"] = extract_imdb(html, entity) if entity else None
            rec["status"] = "ok" if entity else "no_ld"
            rec.pop("error", None)
            return rec
        except urllib.error.HTTPError as e:
            if e.code in (404, 410):
                rec["status"] = f"http_{e.code}"
                return rec
            if e.code in (429, 503):
                limiter.pause(30 * (attempt + 1))
            rec["error"] = f"http_{e.code}"
        except Exception as e:  # network errors, timeouts
            rec["error"] = f"{type(e).__name__}: {e}"[:200]
        time.sleep(2 * (attempt + 1))
    return rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="fetch at most N pages (0 = all)")
    ap.add_argument("--rate", type=float, default=3.0, help="max requests per second")
    ap.add_argument("--workers", type=int, default=4, help="parallel connections")
    ap.add_argument("--refetch", action="store_true",
                    help="also fetch pages stored by an older version of this script (no cast/director/IMDb)")
    args = ap.parse_args()

    OUT.parent.mkdir(parents=True, exist_ok=True)
    try:
        pages = read_sitemaps(fetch)
    except EmptySitemap as e:
        print(f"error: {e}; nothing fetched, stored data left untouched", file=sys.stderr)
        return 1
    (OUT.parent / "sitemap_keys.json").write_text(
        json.dumps([f"{k}:{i}" for k, i, _, _ in pages]), encoding="utf-8")

    stored = load_done()
    done = load_done(RECORD_VERSION) if args.refetch else stored
    todo = [p for p in pages if f"{p[0]}:{p[1]}" not in done]
    if args.limit:
        todo = todo[: args.limit]
    print(f"already stored: {len(done)}, to fetch: {len(todo)}", flush=True)

    limiter = RateLimiter(args.rate)
    lock = threading.Lock()
    counts = {}
    started = time.monotonic()
    with OUT.open("a", encoding="utf-8") as out, ThreadPoolExecutor(max_workers=args.workers) as pool:
        for n, rec in enumerate(pool.map(lambda p: scrape_one(p, limiter), todo), 1):
            # A failed re-fetch must not hide the good record we already have: the last record of a key wins.
            if not (rec["status"] == "error" and rec["key"] in stored):
                with lock:
                    out.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    out.flush()
            counts[rec["status"]] = counts.get(rec["status"], 0) + 1
            if n % 200 == 0 or n == len(todo):
                print(f"{n}/{len(todo)} {counts} {time.monotonic() - started:.0f}s", flush=True)
    dropped = compact(OUT)
    if dropped:
        print(f"compacted: dropped {dropped} superseded records", flush=True)
    print("done", counts, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
