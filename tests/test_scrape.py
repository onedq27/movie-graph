import pytest

from pipeline import scrape
from pipeline.scrape import EmptySitemap, parse_sitemap, read_sitemaps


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
