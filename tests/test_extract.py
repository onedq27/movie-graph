import json

from pipeline.extract import Item, load_items, parse_name, year_from_url


def rec(kind, pid, name="ა ქართულად | A qartulad - GEMOVIE.TV", status="ok", slug="a-qartulad-2008", **entity):
    url = f"https://gemovie.tv/{kind}/{pid}/{slug}"
    ent = {"@type": "Movie", "url": url, "name": name, "description": "აღწერა",
           "genre": ["დრამა"], "image": "https://img/x.jpg"}
    ent.update(entity)
    ent = {k: v for k, v in ent.items() if v is not ...}
    return {"key": f"{kind}:{pid}", "type": kind, "id": pid, "url": url, "lastmod": "",
            "status": status, "entity": ent if status == "ok" else None}


def write(tmp_path, records, tail=""):
    p = tmp_path / "pages.jsonl"
    p.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records) + tail, encoding="utf-8")
    return p


def test_parse_name_basic():
    assert parse_name("რკინის კაცი ქართულად | Iron Man qartulad - GEMOVIE.TV") == ("რკინის კაცი", "Iron Man")


def test_parse_name_keeps_parenthesised_original():
    name = "მწვანე გველი ქართულად | Green Snake (白蛇2：青蛇劫起) qartulad - GEMOVIE.TV"
    assert parse_name(name)[1] == "Green Snake (白蛇2：青蛇劫起)"


def test_parse_name_without_separator():
    assert parse_name("Solo Title") == ("Solo Title", "")


def test_parse_name_unescapes_entities():
    assert parse_name("ტომი &amp; ჯერი ქართულად | Tom &amp; Jerry qartulad - GEMOVIE.TV") == ("ტომი & ჯერი", "Tom & Jerry")


def test_parse_name_non_string():
    assert parse_name(None) == ("", "")


def test_year_from_url():
    assert year_from_url("https://gemovie.tv/movie/1894/iron-man-qartulad-2008") == 2008
    assert year_from_url("https://gemovie.tv/movie/1894/iron-man-qartulad") == 0
    assert year_from_url("https://gemovie.tv/movie/1894/iron-man-qartulad-2008/") == 2008
    assert year_from_url("") == 0


def test_item_fields(tmp_path):
    p = write(tmp_path, [rec("movie", 1894, name="რკინის კაცი ქართულად | Iron Man qartulad - GEMOVIE.TV",
                             slug="iron-man-qartulad-2008", description="  ტონი &quot;სტარკი&quot; ...  ",
                             genre=["ფანტასტიკა", "მძაფრსიუჟეტიანი"])])
    (it,) = load_items(p)
    assert it == Item(id=1894, type="movie", title_ka="რკინის კაცი", title_en="Iron Man", year=2008,
                      genres=["ფანტასტიკა", "მძაფრსიუჟეტიანი"], description='ტონი "სტარკი" ...',
                      image="https://img/x.jpg", url="https://gemovie.tv/movie/1894/iron-man-qartulad-2008")


def test_missing_description_and_genre(tmp_path):
    p = write(tmp_path, [rec("movie", 1, description=..., genre=...),
                         rec("movie", 2, description=None, genre="დრამა"),
                         rec("movie", 3, description="   ", genre=["დრამა", "", None, "დრამა", " კომედია "])])
    a, b, c = load_items(p)
    assert (a.description, a.genres) == ("", [])
    assert (b.description, b.genres) == ("", ["დრამა"])
    assert (c.description, c.genres) == ("", ["დრამა", "კომედია"])


def test_skips_unusable_records(tmp_path):
    bad_entity = rec("movie", 5)
    bad_entity["entity"] = None
    no_name = rec("movie", 6, name=...)
    p = write(tmp_path, [rec("movie", 1), rec("movie", 2, status="no_ld"), rec("movie", 3, status="http_404"),
                         rec("movie", 4, status="error"), bad_entity, no_name, rec("serial", 7)])
    assert [(i.type, i.id) for i in load_items(p)] == [("movie", 1), ("serial", 7)]


def test_last_line_wins_for_duplicate_key(tmp_path):
    p = write(tmp_path, [rec("movie", 1, description="ძველი"), rec("movie", 1, description="ახალი")])
    (it,) = load_items(p)
    assert it.description == "ახალი"
    # a later failure replaces an earlier success: the page is gone
    p = write(tmp_path, [rec("movie", 1), rec("movie", 1, status="http_404")])
    assert load_items(p) == []


def test_truncated_last_line_and_junk_are_ignored(tmp_path):
    p = write(tmp_path, [rec("movie", 1), rec("movie", 2)], tail='\n[1, 2]\n"x"\n{"key": "movie:3", "type": "mov')
    assert [i.id for i in load_items(p)] == [1, 2]


def test_sitemap_keys_filter(tmp_path):
    p = write(tmp_path, [rec("movie", 1), rec("movie", 2), rec("serial", 2)])
    keys = tmp_path / "keys.json"
    keys.write_text(json.dumps(["movie:2", "serial:2", "movie:99"]), encoding="utf-8")
    assert [(i.type, i.id) for i in load_items(p, keys)] == [("movie", 2), ("serial", 2)]


def test_sorted_by_type_then_id(tmp_path):
    p = write(tmp_path, [rec("serial", 3), rec("movie", 20), rec("serial", 1), rec("movie", 3)])
    assert [(i.type, i.id) for i in load_items(p)] == [("movie", 3), ("movie", 20), ("serial", 1), ("serial", 3)]


def test_missing_file_gives_empty_list(tmp_path):
    assert load_items(tmp_path / "nope.jsonl") == []


def test_site_wide_blurb_is_not_a_description(tmp_path):
    blurb = ("GEMOVIE | ჯიმუვი - უახლესი ფილმები ქართულად 4K ხარისხში. რეიტინგული სერიალები და ანიმეები "
             "ქართული, ინგლისური და რუსული გახმოვანებით.")
    p = write(tmp_path, [rec("movie", 1, description=blurb), rec("movie", 2, description="GEMOVIE-ზე ნაჩვენები ამბავი")])
    a, b = load_items(p)
    assert a.description == ""
    assert b.description == "GEMOVIE-ზე ნაჩვენები ამბავი"


def new_rec(kind, pid, name, alt, slug, **entity):
    """A record as g.movie serves it: plain Georgian name, original title in alternateName."""
    url = f"https://g.movie/{kind}/{pid}/{slug}"
    ent = {"@type": "TVSeries" if kind == "serial" else "Movie", "url": url, "name": name,
           "alternateName": alt, "description": "აღწერა", "genre": ["დრამა"], "image": "https://img/x.jpg"}
    ent.update(entity)
    return {"key": f"{kind}:{pid}", "type": kind, "id": pid, "url": url, "lastmod": "", "status": "ok", "entity": ent}


def test_new_site_titles_come_from_name_and_alternate_name(tmp_path):
    p = write(tmp_path, [new_rec("serial", 48877, "ტალსას მეფე", "Tulsa King", "tulsa-king-qartulad-2022")])
    (it,) = load_items(p)
    assert (it.title_ka, it.title_en, it.year, it.type) == ("ტალსას მეფე", "Tulsa King", 2022, "serial")
    assert it.url == "https://g.movie/serial/48877/tulsa-king-qartulad-2022"


def test_new_site_alternate_name_is_unescaped_and_optional(tmp_path):
    p = write(tmp_path, [new_rec("movie", 1, "ტომი &amp; ჯერი", "Tom &amp; Jerry", "a-qartulad-2000"),
                         new_rec("movie", 2, "უსახელო", None, "b-qartulad-2001")])
    a, b = load_items(p)
    assert (a.title_ka, a.title_en) == ("ტომი & ჯერი", "Tom & Jerry")
    assert (b.title_ka, b.title_en) == ("უსახელო", "")


def test_old_format_name_wins_over_alternate_name(tmp_path):
    p = write(tmp_path, [rec("movie", 1894, name="რკინის კაცი ქართულად | Iron Man qartulad - GEMOVIE.TV",
                             alternateName="Something Else")])
    (it,) = load_items(p)
    assert it.title_en == "Iron Man"


def test_new_site_blurb_is_not_a_description(tmp_path):
    blurb = ("უახლესი ფილმები და სერიალები ქართულად 4K ხარისხში. რეიტინგული ანიმეები ქართული, "
             "ინგლისური და რუსული გახმოვანებით.")
    p = write(tmp_path, [new_rec("movie", 50612, "ლულუს ომი", "La Guerre des Lulus", "x-qartulad-2023",
                                 description=blurb)])
    (it,) = load_items(p)
    assert it.description == ""


def test_people_and_imdb_fields(tmp_path):
    from pipeline.extract import MAX_CAST, Person
    actors = ([{"name": "ედვარდ ნორტონი", "alternateName": "Edward Norton", "id": 610},
               {"name": "Tim &amp; Roth", "id": 3129}, {"name": "ედვარდ ნორტონი", "alternateName": "Edward Norton", "id": 610},
               {"name": ""}, "junk"]
              + [{"name": f"Extra {i}", "id": 1000 + i} for i in range(20)])
    r = new_rec("movie", 1892, "შესანიშნავი ჰალკი", "The Incredible Hulk", "the-incredible-hulk-qartulad-2008",
                actor=actors, director=[{"name": "Louis Leterrier", "id": 42677}])
    r["imdb"] = {"id": "tt0800080", "rating": 6.6}
    (it,) = load_items(write(tmp_path, [r]))
    assert it.directors == [Person("Louis Leterrier", "", 42677)]
    assert it.cast[:2] == [Person("ედვარდ ნორტონი", "Edward Norton", 610), Person("Tim & Roth", "", 3129)]
    assert len(it.cast) == MAX_CAST and it.cast[2] == Person("Extra 0", "", 1000)  # the duplicate is dropped
    assert (it.imdb_id, it.imdb_rating) == ("tt0800080", 6.6)


def test_serial_creator_stands_in_for_director(tmp_path):
    from pipeline.extract import Person
    r = new_rec("serial", 48877, "ტალსას მეფე", "Tulsa King", "tulsa-king-qartulad-2022",
                creator=[{"name": "Taylor Sheridan", "id": 40809}])
    (it,) = load_items(write(tmp_path, [r]))
    assert it.directors == [Person("Taylor Sheridan", "", 40809)]


def test_old_records_have_no_people_or_imdb(tmp_path):
    (it,) = load_items(write(tmp_path, [rec("movie", 1894)]))
    assert (it.directors, it.cast, it.imdb_id, it.imdb_rating) == ([], [], "", None)


def test_bad_imdb_values_are_ignored(tmp_path):
    a = new_rec("movie", 1, "ა", "A", "a-qartulad-2000")
    a["imdb"] = {"id": "nm123", "rating": "7.1"}
    b = new_rec("movie", 2, "ბ", "B", "b-qartulad-2001")
    b["imdb"] = {"id": "tt1", "rating": 0}
    x, y = load_items(write(tmp_path, [a, b]))
    assert (x.imdb_id, x.imdb_rating) == ("", None)
    assert (y.imdb_id, y.imdb_rating) == ("tt1", None)


def test_serial_prefers_creator_over_episode_directors_and_movie_the_director(tmp_path):
    from pipeline.extract import Person
    people = dict(creator=[{"name": "Creator", "id": 1}], director=[{"name": "Director", "id": 2}])
    s = new_rec("serial", 5, "ს", "S", "s-qartulad-2020", **people)
    m = new_rec("movie", 6, "მ", "M", "m-qartulad-2020", **people)
    d = new_rec("serial", 7, "დ", "D", "d-qartulad-2020", director=[{"name": "Director", "id": 2}])
    movie, serial, only_director = load_items(write(tmp_path, [s, m, d]))
    assert serial.directors == [Person("Creator", "", 1)]
    assert movie.directors == [Person("Director", "", 2)]
    assert only_director.directors == [Person("Director", "", 2)]
