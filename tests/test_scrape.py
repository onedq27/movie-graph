import json

import pytest

from pipeline import scrape
from pipeline.scrape import (EmptySitemap, compact, extract_entity, extract_imdb, parse_sitemap,
                             read_sitemaps, slim_people)


def sitemap(*locs):
    urls = "".join(f"<url>\n<loc>{loc}</loc>\n<lastmod>2026-11-30T13:07:58+00:00</lastmod>\n</url>\n" for loc in locs)
    return f'<?xml version="1.0" encoding="UTF-8"?><urlset>{urls}</urlset>'


def test_parse_sitemap_new_domain():
    xml = sitemap("https://g.movie/movie/50708/breeder-qartulad-2026",
                  "https://g.movie/serial/48877/tulsa-king-qartulad-2022")
    assert parse_sitemap(xml) == [
        ("movie", 50708, "https://g.movie/movie/50708/breeder-qartulad-2026", "2026-11-30T13:07:58+00:00"),
        ("serial", 48877, "https://g.movie/serial/48877/tulsa-king-qartulad-2022", "2026-11-30T13:07:58+00:00"),
    ]


def test_parse_sitemap_old_domain_still_recognised():
    (page,) = parse_sitemap(sitemap("https://gemovie.tv/movie/1894/iron-man-qartulad-2008"))
    assert page[:2] == ("movie", 1894)


def test_parse_sitemap_ignores_other_urls():
    xml = sitemap("https://g.movie/person/40809/taylor-sheridan", "https://example.com/movie/1/x")
    assert parse_sitemap(xml) == []


def test_read_sitemaps_returns_all_pages():
    bodies = {scrape.SITEMAPS["movie"]: sitemap("https://g.movie/movie/1/a-qartulad-2000"),
              scrape.SITEMAPS["serial"]: sitemap("https://g.movie/serial/2/b-qartulad-2001")}
    pages = read_sitemaps(bodies.__getitem__)
    assert [(p[0], p[1]) for p in pages] == [("movie", 1), ("serial", 2)]


def test_read_sitemaps_refuses_an_empty_sitemap():
    # A sitemap with no recognisable pages means the site changed, not that every title was removed.
    bodies = {scrape.SITEMAPS["movie"]: sitemap("https://g.movie/movie/1/a-qartulad-2000"),
              scrape.SITEMAPS["serial"]: sitemap("https://elsewhere.example/serial/2/b")}
    with pytest.raises(EmptySitemap, match="serial"):
        read_sitemaps(bodies.__getitem__)


def test_main_fails_and_keeps_sitemap_keys_when_sitemap_is_empty(tmp_path, monkeypatch, capsys):
    out = tmp_path / "pages.jsonl"
    keys = tmp_path / "sitemap_keys.json"
    keys.write_text('["movie:1"]', encoding="utf-8")
    monkeypatch.setattr(scrape, "OUT", out)
    monkeypatch.setattr(scrape, "fetch", lambda url: sitemap())
    monkeypatch.setattr("sys.argv", ["scrape.py"])
    assert scrape.main() == 1
    assert keys.read_text(encoding="utf-8") == '["movie:1"]'
    assert "no movie/serial pages" in capsys.readouterr().err


def page(entity, imdb_block=""):
    graph = {"@context": "https://schema.org", "@graph": [{"@type": "WebSite", "name": "G.MOVIE"}, entity]}
    return (f'<html><script type="application/ld+json">{json.dumps(graph, ensure_ascii=False)}</script>'
            f"<body>{imdb_block}</body></html>")


IMDB_BLOCK = ('<a href="https://www.imdb.com/title/tt0800080/?ref_=ge.movie" target="_blank" class="fullimdb">\n'
              '<div class="yimdb"><svg viewBox="0 0 1521 801"><path d="M734 7989"/></svg></div>\n<span>6.6</span>\n</a>')


def test_slim_people_keeps_names_and_person_id():
    people = [{"@type": "Person", "name": "ედვარდ ნორტონი", "alternateName": "Edward Norton",
               "@id": "https://g.movie/person/610/edward-norton#person", "url": "https://g.movie/person/610/edward-norton"},
              {"@type": "Person", "name": "Daniel Doheny", "url": "https://g.movie/person/284758/daniel-doheny"},
              {"@type": "Person", "name": "  "}, "junk"]
    assert slim_people(people) == [{"name": "ედვარდ ნორტონი", "alternateName": "Edward Norton", "id": 610},
                                   {"name": "Daniel Doheny", "id": 284758}]
    assert slim_people(None) == []
    assert slim_people({"name": "Solo"}) == [{"name": "Solo"}]


def test_extract_entity_keeps_people_and_drops_bulk():
    ent = extract_entity(page({
        "@type": "Movie", "name": "შესანიშნავი ჰალკი", "alternateName": "The Incredible Hulk",
        "actor": [{"@type": "Person", "name": "ედვარდ ნორტონი", "alternateName": "Edward Norton",
                   "url": "https://g.movie/person/610/edward-norton"}],
        "director": [{"@type": "Person", "name": "Louis Leterrier", "url": "https://g.movie/person/42677/louis-leterrier"}],
        "producer": [{"@type": "Person", "name": "X"}], "productionCompany": [{"name": "Y"}], "keywords": "a, b",
        "sameAs": ["https://www.imdb.com/title/tt0800080/"]}))
    assert ent["actor"] == [{"name": "ედვარდ ნორტონი", "alternateName": "Edward Norton", "id": 610}]
    assert ent["director"] == [{"name": "Louis Leterrier", "id": 42677}]
    assert not {"producer", "productionCompany", "keywords"} & set(ent)
    assert ent["sameAs"] == ["https://www.imdb.com/title/tt0800080/"]


def test_extract_entity_keeps_series_creator():
    ent = extract_entity(page({"@type": "TVSeries", "name": "ტალსას მეფე",
                               "creator": [{"@type": "Person", "name": "Taylor Sheridan",
                                            "url": "https://g.movie/person/40809/taylor-sheridan"}],
                               "containsSeason": [{"@id": "x"}]}))
    assert ent["creator"] == [{"name": "Taylor Sheridan", "id": 40809}]
    assert "containsSeason" not in ent


def test_extract_imdb_id_and_rating():
    html = page({"@type": "Movie", "name": "a"}, IMDB_BLOCK)
    entity = {"sameAs": ["https://www.themoviedb.org/movie/1724", "https://www.imdb.com/title/tt0800080/"]}
    assert extract_imdb(html, entity) == {"id": "tt0800080", "rating": 6.6}


def test_extract_imdb_id_from_button_when_same_as_is_missing():
    assert extract_imdb(IMDB_BLOCK, {}) == {"id": "tt0800080", "rating": 6.6}


def test_extract_imdb_without_rating_or_without_anything():
    assert extract_imdb(IMDB_BLOCK.replace("<span>6.6</span>", "<span></span>"), None) == {"id": "tt0800080"}
    assert extract_imdb(IMDB_BLOCK.replace("<span>6.6</span>", "<span>0</span>"), None) == {"id": "tt0800080"}
    assert extract_imdb("<html></html>", {"name": "a"}) is None


def test_compact_keeps_the_last_record_of_each_key(tmp_path):
    p = tmp_path / "pages.jsonl"
    lines = [{"key": "movie:1", "v": 1}, {"key": "movie:2", "v": 1}, {"key": "movie:1", "v": 2}]
    p.write_text("".join(json.dumps(r) + "\n" for r in lines), encoding="utf-8")
    assert compact(p) == 1
    assert [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines()] == [
        {"key": "movie:2", "v": 1}, {"key": "movie:1", "v": 2}]
    assert compact(p) == 0


def run_main(monkeypatch, tmp_path, argv, pages_html, stored):
    out = tmp_path / "pages.jsonl"
    out.write_text("".join(json.dumps(r) + "\n" for r in stored), encoding="utf-8")
    bodies = {scrape.SITEMAPS["movie"]: sitemap("https://g.movie/movie/1/a-qartulad-2000",
                                                "https://g.movie/movie/2/b-qartulad-2001"),
              scrape.SITEMAPS["serial"]: sitemap("https://g.movie/serial/3/c-qartulad-2002")}
    fetched = []

    def fake_fetch(url, timeout=30):
        if url in bodies:
            return bodies[url]
        fetched.append(url)
        if pages_html is None:
            raise OSError("boom")
        return pages_html

    monkeypatch.setattr(scrape, "OUT", out)
    monkeypatch.setattr(scrape, "fetch", fake_fetch)
    monkeypatch.setattr(scrape.time, "sleep", lambda s: None)
    monkeypatch.setattr("sys.argv", ["scrape.py", "--rate", "1000", *argv])
    assert scrape.main() == 0
    return fetched, [json.loads(l) for l in out.read_text(encoding="utf-8").splitlines()]


OLD = [{"key": "movie:1", "type": "movie", "id": 1, "status": "ok", "entity": {"name": "old"}},
       {"key": "movie:2", "type": "movie", "id": 2, "status": "ok", "v": 2, "entity": {"name": "new"}}]


def test_main_without_refetch_only_fetches_missing_pages(tmp_path, monkeypatch):
    html = page({"@type": "TVSeries", "name": "c"}, IMDB_BLOCK)
    fetched, recs = run_main(monkeypatch, tmp_path, [], html, OLD)
    assert fetched == ["https://g.movie/serial/3/c-qartulad-2002"]
    assert recs[-1]["key"] == "serial:3" and recs[-1]["v"] == 2
    assert recs[-1]["imdb"] == {"id": "tt0800080", "rating": 6.6}


def test_main_refetch_replaces_old_version_records(tmp_path, monkeypatch):
    html = page({"@type": "Movie", "name": "fresh"})
    fetched, recs = run_main(monkeypatch, tmp_path, ["--refetch"], html, OLD)
    assert sorted(fetched) == ["https://g.movie/movie/1/a-qartulad-2000", "https://g.movie/serial/3/c-qartulad-2002"]
    by_key = {r["key"]: r for r in recs}
    assert len(recs) == 3  # compacted: the old movie:1 record is gone
    assert by_key["movie:1"]["entity"]["name"] == "fresh" and by_key["movie:1"]["v"] == 2
    assert by_key["movie:2"]["entity"]["name"] == "new"


def test_main_refetch_failure_keeps_the_old_record(tmp_path, monkeypatch):
    fetched, recs = run_main(monkeypatch, tmp_path, ["--refetch"], None, OLD)
    by_key = {r["key"]: r for r in recs}
    assert by_key["movie:1"]["status"] == "ok" and by_key["movie:1"]["entity"]["name"] == "old"
    assert by_key["serial:3"]["status"] == "error"  # never stored before, so the failure is recorded
