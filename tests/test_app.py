import time
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

import pytest

import app as parkfinder


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    parkfinder.clear_cache()
    monkeypatch.delenv("NPS_API_KEY", raising=False)
    yield
    parkfinder.clear_cache()


@pytest.fixture
def client():
    return parkfinder.app.test_client()


def test_home_renders(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert b'id="map"' in resp.data


def test_static_assets_served(client):
    for path in ("/statics/js/logic.js", "/statics/vendor/leaflet.js",
                 "/statics/css/style.css", "/statics/img/hero.jpg", "/statics/img/camping.png"):
        assert client.get(path).status_code == 200, path


def test_snapshot_parks_without_key(client):
    body = client.get("/api/parks").get_json()
    assert body["source"] == "snapshot"
    codes = {p["parkCode"] for p in body["data"]}
    assert "grca" in codes and len(codes) == len(body["data"])
    grca = next(p for p in body["data"] if p["parkCode"] == "grca")
    assert grca["latitude"] and grca["path"]


def test_snapshot_campgrounds_and_alerts(client):
    camps = client.get("/api/campgrounds").get_json()["data"]
    assert camps and all("parkCode" in c for c in camps)
    alerts = client.get("/api/alerts?parkCode=grca").get_json()
    assert alerts["source"] == "snapshot"
    assert all(a["parkCode"] == "grca" for a in alerts["data"])


def test_alerts_requires_valid_park_code(client):
    assert client.get("/api/alerts").status_code == 400
    assert client.get("/api/alerts?parkCode=../etc").status_code == 400


def test_no_eval_on_snapshot_data():
    assert parkfinder._literal("__import__('os').system('echo pwned')") == []


def _fake_response(payload):
    resp = mock.Mock()
    resp.json.return_value = payload
    resp.raise_for_status.return_value = None
    return resp


def test_live_api_used_when_key_set(client, monkeypatch):
    monkeypatch.setenv("NPS_API_KEY", "test-key")
    park = {"parkCode": "zion", "fullName": "Zion National Park", "states": "UT",
            "latitude": "37.29", "longitude": "-113.04", "designation": "National Park",
            "entranceFees": [{"cost": "35.00", "title": "Private Vehicle"}],
            "operatingHours": [{"description": "Open all year."}],
            "addresses": [{"type": "Physical", "line1": "1 Zion Park Blvd",
                           "city": "Springdale", "stateCode": "UT", "postalCode": "84767"}]}
    with mock.patch.object(parkfinder.requests, "get",
                           return_value=_fake_response({"total": "1", "data": [park]})) as get:
        body = client.get("/api/parks").get_json()
        client.get("/api/parks")  # second call must hit the cache
    assert get.call_count == 1
    assert get.call_args.kwargs["headers"] == {"X-Api-Key": "test-key"}
    assert body["source"] == "live"
    assert "fees" not in body["data"][0]  # the map download stays small
    monkeypatch.setenv("NPS_API_KEY", "test-key")
    p = parkfinder.get_parks()[0][0]
    assert p["fees"] == [{"title": "Private Vehicle", "cost": "$35.00"}]
    assert p["address"] == "1 Zion Park Blvd, Springdale, UT 84767"


def test_live_failure_falls_back_to_snapshot(client, monkeypatch):
    monkeypatch.setenv("NPS_API_KEY", "test-key")
    with mock.patch.object(parkfinder.requests, "get",
                           side_effect=parkfinder.requests.ConnectionError("down")):
        body = client.get("/api/alerts?parkCode=grca").get_json()
    assert body["source"] == "snapshot"


def test_pagination_collects_all_pages(monkeypatch):
    monkeypatch.setenv("NPS_API_KEY", "k")
    pages = [_fake_response({"total": "3", "data": [{"a": 1}, {"a": 2}]}),
             _fake_response({"total": "3", "data": [{"a": 3}]})]
    with mock.patch.object(parkfinder.requests, "get", side_effect=pages):
        assert len(parkfinder.nps_get_all("parks", page_size=2)) == 3


def test_alerts_fetched_in_bulk_once_for_all_parks(client, monkeypatch):
    monkeypatch.setenv("NPS_API_KEY", "k")
    alerts = [{"parkCode": "yose", "title": "Road closed"},
              {"parkCode": "zion", "title": "Shuttle change"}]
    with mock.patch.object(parkfinder.requests, "get",
                           return_value=_fake_response({"total": "2", "data": alerts})) as get:
        yose = client.get("/api/alerts?parkCode=yose").get_json()["data"]
        zion = client.get("/api/alerts?parkCode=zion").get_json()["data"]
        none = client.get("/api/alerts?parkCode=grca").get_json()["data"]
    assert get.call_count == 1
    assert "parkCode" not in get.call_args.kwargs["params"]
    assert [a["title"] for a in yose] == ["Road closed"]
    assert [a["title"] for a in zion] == ["Shuttle change"]
    assert none == []


PARTNER_ENV = {"STAY22_AID": "myaid", "VIATOR_PID": "P001", "AMAZON_TAG": "me-20",
               "RV_AFFILIATE_URL": "https://rv.example/?to={park}&lat={lat}"}


@pytest.fixture(autouse=True)
def no_partners(monkeypatch):
    for name in (*PARTNER_ENV, "VIATOR_MCID", "SITE_URL"):
        monkeypatch.delenv(name, raising=False)


ZION = "/parks/zion/zion-national-park"


def test_park_page_content_and_redirects(client):
    html = client.get(ZION).get_data(as_text=True)
    assert "<h1>Zion National Park</h1>" in html
    assert "Bryce Canyon National Park" in html  # nearby parks
    assert "Live alerts are unavailable" in html  # snapshot alerts never printed
    for path in ("/parks/zion", "/parks/zion/wrong"):
        resp = client.get(path)
        assert resp.status_code == 301 and resp.headers["Location"] == ZION
    assert client.get("/parks/nope").status_code == 404


def test_no_partner_section_until_configured(client):
    html = client.get(ZION).get_data(as_text=True)
    assert "sponsored" not in html and "commission" not in html


def test_partner_links_carry_ids_and_disclosure(client, monkeypatch):
    for name, value in PARTNER_ENV.items():
        monkeypatch.setenv(name, value)
    park = next(p for p in parkfinder.get_parks()[0] if p["parkCode"] == "zion")
    urls = {p["kind"]: p["url"] for p in parkfinder.affiliates.partner_links(park)}
    assert "aid=myaid" in urls["lodging"] and "campaign=zion" in urls["lodging"]
    assert f"lat={park['latitude']}" in urls["lodging"]
    assert "pid=P001" in urls["tours"] and "mcid=42383" in urls["tours"]
    assert "tag=me-20" in urls["gear"]
    assert urls["rv"].startswith("https://rv.example/?to=Zion%20National%20Park&lat=37")
    html = client.get(ZION).get_data(as_text=True)
    assert html.count('rel="sponsored nofollow noopener"') == 4
    assert html.index("may earn a commission") < html.index('rel="sponsored')
    assert "As an Amazon Associate I earn from qualifying purchases." in html


def test_rv_link_must_be_https(monkeypatch):
    monkeypatch.setenv("RV_AFFILIATE_URL", "javascript:alert(1)")
    assert parkfinder.affiliates.partner_links(parkfinder.get_parks()[0][0]) == []


def test_every_sitemap_url_works(client, monkeypatch):
    monkeypatch.setenv("SITE_URL", "https://parks.example/")
    xml = client.get("/sitemap.xml").get_data(as_text=True)
    urls = [u.split("</loc>")[0] for u in xml.split("<loc>")[1:]]
    assert len(urls) > 104
    for url in urls:
        assert url.startswith("https://parks.example/")
        assert client.get(url.removeprefix("https://parks.example")).status_code == 200, url
    assert "Sitemap: https://parks.example/sitemap.xml" in client.get("/robots.txt").text


def test_api_text_is_escaped_and_bad_links_dropped(client, monkeypatch):
    monkeypatch.setenv("NPS_API_KEY", "k")
    evil = {"parkCode": "evil", "fullName": "Evil Park", "states": "UT",
            "description": "</script><script>alert(1)</script>", "url": "javascript:alert(1)"}
    with mock.patch.object(parkfinder.requests, "get",
                           return_value=_fake_response({"total": "1", "data": [evil]})):
        html = client.get("/parks/evil/evil-park").text
    assert "<script>alert(1)" not in html and "javascript:" not in html


def test_outage_reuses_recent_live_data_and_backs_off(client, monkeypatch):
    monkeypatch.setenv("NPS_API_KEY", "k")
    clock = [1000.0]
    monkeypatch.setattr(parkfinder.time, "time", lambda: clock[0])
    ok = _fake_response({"total": "1", "data": [{"parkCode": "yose", "title": "Fresh"}]})
    url = "/api/alerts?parkCode=yose"
    with mock.patch.object(parkfinder.requests, "get", return_value=ok):
        client.get(url)
    clock[0] += parkfinder.ALERTS_TTL + 1
    with mock.patch.object(parkfinder.requests, "get",
                           side_effect=parkfinder.requests.ConnectionError("down")) as get:
        body = client.get(url).get_json()
        client.get(url)
        assert get.call_count == 1
        assert body["source"] == "live" and body["data"][0]["title"] == "Fresh"
        clock[0] += parkfinder.ALERTS_TTL * 4
        assert client.get(url).get_json()["source"] == "snapshot"


@pytest.fixture(autouse=True)
def no_ratings(monkeypatch):
    for name in ("GOOGLE_PLACES_KEY", "RATINGS_DAILY_LIMIT"):
        monkeypatch.delenv(name, raising=False)
    parkfinder.ratings._place_ids.clear()
    parkfinder.ratings._usage.update(day=None, count=0)


def _camp(name, total, reservable, first_come, **amenities):
    return {"name": name, "parkCode": "zion", "numberOfSitesReservable": reservable,
            "numberOfSitesFirstComeFirstServe": first_come,
            "campsites": {"totalSites": total, "electricalHookups": "0"},
            "fees": [{"cost": "20.00"}, {"cost": "35.00"}],
            "accessibility": {"rvAllowed": "1", "rvMaxLength": "40"}, "amenities": amenities}


def test_amenity_values():
    have, lack = parkfinder.camping.read_amenities({
        "showers": ["None"], "toilets": ["Flush Toilets - year round"], "campStore": "No",
        "potableWater": ["No water"], "laundry": "", "dumpStation": "Yes - seasonal",
        "cellPhoneReception": "Yes - year round"})
    assert have == ["Toilets (flush toilets)", "Cell signal", "Dump station (seasonal)"]
    assert lack == ["Drinking water", "Showers", "Camp store"]  # blank laundry: unknown


def test_live_park_page_shows_camping_and_amenities(client, monkeypatch):
    monkeypatch.setenv("NPS_API_KEY", "k")
    data = {
        "parks": [{"parkCode": "zion", "fullName": "Zion National Park", "states": "UT",
                   "activities": [{"name": "Hiking"}], "weatherInfo": "Hot summers."}],
        "campgrounds": [_camp("Big Camp", "100", "90", "10", showers=["Hot - Seasonal"],
                              potableWater=["Water", " but not potable"]),
                        _camp("Small Camp", "20", "0", "20", showers=["None"])],
        "alerts": [],
        "parksvisitorcenters": [[{"name": "Restroom", "parks": [
            {"visitorcenters": [{"name": "Main Center"}]}]}]],
        "parksplaces": [[{"name": "Restroom", "parks": [{"places": [{"title": "Trailhead"}]}]}]],
    }

    def fake_get(url, **_):
        rows = data[url.rsplit("/", 1)[1]]
        return _fake_response({"total": str(len(rows)), "data": rows})
    with mock.patch.object(parkfinder.requests, "get", side_effect=fake_get):
        html = client.get(ZION).text
    for text in ("30 sites (25%) are first come, first served. Small Camp has the most, with 20.",
                 "Showers are listed at only 1 of 2 campgrounds: Big Camp.",
                 "Fees: $20 to $35", "Showers (hot - seasonal)", "up to 40 feet",
                 "not safe to drink untreated",
                 "Main Center, Trailhead", "Hiking", "Hot summers.", "Best for"):
        assert text in html, text


def test_broken_amenities_do_not_break_page(client, monkeypatch):
    monkeypatch.setenv("NPS_API_KEY", "k")
    with mock.patch.object(parkfinder.requests, "get",
                           return_value=_fake_response({"total": "1", "data": ["odd"]})):
        assert client.get(ZION).status_code == 200


def test_every_national_park_has_an_insight():
    missing = [p["parkCode"] for p in parkfinder.snapshot_parks()
               if parkfinder.is_national_park(p) and not parkfinder.insights.for_park(p["parkCode"])]
    assert missing == []
    assert len(parkfinder.insights.INSIGHTS) == 63  # 64 parks; Sequoia & Kings Canyon share a code


def test_rating_off_without_key(client):
    with mock.patch.object(parkfinder.requests, "post") as post:
        assert client.get("/api/rating?parkCode=zion").get_json() is None
    post.assert_not_called()
    html = client.get(ZION).text
    assert "rating.js" not in html and "google.com/maps/search" in html


def test_rating_lookup_is_live_and_capped(client, monkeypatch):
    monkeypatch.setenv("GOOGLE_PLACES_KEY", "g")
    monkeypatch.setenv("RATINGS_DAILY_LIMIT", "2")
    found = _fake_response({"places": [{"id": "abc"}]})
    place = _fake_response({"rating": 4.5, "userRatingCount": 10,
                            "displayName": {"text": "Zion National Park"},
                            "googleMapsUri": "https://maps.google.com/?cid=1"})
    with mock.patch.object(parkfinder.requests, "post", return_value=found) as post, \
            mock.patch.object(parkfinder.requests, "get", return_value=place) as get:
        first = client.get("/api/rating?parkCode=zion")
        client.get("/api/rating?parkCode=zion")
        third = client.get("/api/rating?parkCode=zion").get_json()
    assert first.get_json()["rating"] == 4.5 and first.headers["Cache-Control"] == "no-store"
    assert post.call_count == 1 and get.call_count == 2  # ID reused, rating never cached
    assert third is None
    assert client.get("/api/rating?parkCode=nope").status_code == 404


def test_untreated_water_is_never_called_drinking_water():
    have, lack = parkfinder.camping.read_amenities({"potableWater": ["Water", " but not potable"]})
    assert have == [] and lack[0].startswith("Drinking water (")


def test_unreliable_rv_fields():
    details = parkfinder.camping.details
    assert details({"accessibility": {"rvAllowed": "0"}})["rvAllowed"] is False
    assert details({"accessibility": {"rvMaxLength": "10000"}})["rvMaxLength"] is None
    assert details({"accessibility": {"rvMaxLength": "0"}})["rvMaxLength"] is None


def test_names_that_only_sound_like_national_parks():
    def park(code, name):
        return parkfinder.normalize_park({"parkCode": code, "fullName": name})
    assert not parkfinder.is_national_park(park("wotr", "Wolf Trap National Park for the Performing Arts"))
    assert parkfinder.is_national_park(park("npsa", "National Park of American Samoa"))


def _answers(fee_raw=None, amenities=(), lots=(), camps=0):
    e = parkfinder.essentials
    fees = e.normalize_fees(fee_raw) if fee_raw is not None else None
    items = e.checklist(fees, None if amenities is None else list(amenities), list(lots), camps)
    return {i["label"]: i for i in items}


def test_free_park_with_paid_parking_is_flagged():
    a = _answers({"isFeeFreePark": True, "isParkingFeePossible": True,
                  "paidParkingHeading": "Parking Tag Required"})
    assert a["Entrance fee"]["answer"] == "Free"
    assert a["Parking"]["answer"] == "Can cost extra" and "Parking Tag Required" in a["Parking"]["detail"]


def test_paid_park_checklist():
    a = _answers({"isFeeFreePark": False, "cashless": "Yes", "isInteragencyPassAccepted": True,
                  "timedEntryHeading": "Tickets needed", "fees": [
                      {"entranceFeeType": "Entrance - Private Vehicle", "cost": "35.00"},
                      {"entranceFeeType": "Commercial Entrance - Van", "cost": "70.00"},
                      {"entranceFeeType": "Nonresident", "cost": "100.00"}]},
                 [{"name": "Water - Bottle-Filling Station", "places": ["Visitor Center"]},
                  {"name": "Parking - Auto", "places": ["Visitor Center"]}])
    assert a["Entrance fee"]["answer"] == "$35 per car" and "$100" in a["Entrance fee"]["detail"]
    assert a["Paying"]["answer"] == "Card only, no cash"
    assert a["Reservations"]["detail"] == "Tickets needed"
    assert a["Drinking water"]["answer"] == "Yes"
    assert a["Parking"]["answer"] == "Yes, no parking fee listed"


def test_missing_data_is_never_reported_as_no():
    a = _answers({"isFeeFreePark": True, "timedEntryHeading": "N/A"})
    assert a["Drinking water"]["answer"] == a["Toilets"]["answer"] == a["Parking"]["answer"] == "Not listed"
    assert a["Reservations"]["answer"] == "No timed entry listed"
    offline = _answers(None, None)
    assert {i["answer"] for k, i in offline.items() if k != "Camping"} == {"Can't check right now"}


def test_untreated_water_warning():
    a = _answers({}, [{"name": "Water - Non-Potable", "places": ["Barn"]}])
    assert a["Drinking water"]["answer"] == "Only untreated water listed"


def test_only_nps_photos_are_used():
    photo = parkfinder._photo
    assert photo([{"credit": "Jane Doe", "url": "https://a/1.jpg"},
                  {"credit": "NPS Photo / X", "url": "https://a/2.jpg"}])["url"] == "https://a/2.jpg"
    assert photo([{"credit": "Jane Doe", "url": "https://a/1.jpg"}]) is None


def test_app_is_installable(client):
    manifest = client.get("/manifest.webmanifest").get_json(force=True)
    for icon in manifest["icons"]:
        assert client.get(icon["src"]).status_code == 200
    assert client.get("/sw.js").mimetype == "text/javascript"
    assert "manifest.webmanifest" in client.get(ZION).text
    assert client.get("/install").status_code == client.get("/offline").status_code == 200


def test_checklist_api(client):
    assert client.get("/api/checklist?parkCode=zion").get_json()[0]["label"] == "Entrance fee"
    assert client.get("/api/checklist?parkCode=nope").status_code == 404


def _guide_camp(**kw):
    return {"name": "Camp", "parkCode": "zion", "firstCome": 0, "hookups": 0, "have": [],
            "lack": [], "price": "$20", "totalSites": 60, "reservable": 0,
            "rvMaxLength": None, **kw}


def test_guides_pick_the_right_campgrounds():
    parks = [{"parkCode": "zion"}, {"parkCode": "yose"}]
    camps = [_guide_camp(name="A", firstCome=5), _guide_camp(name="B", parkCode="yose", firstCome=9),
             _guide_camp(name="C", parkCode="other", firstCome=50), _guide_camp(name="D", firstCome=None),
             _guide_camp(name="E", have=["Showers (hot, seasonal)"]), _guide_camp(name="F", lack=["Showers"]),
             _guide_camp(name="G", firstCome=60, reservable=60),
             _guide_camp(name="H", firstCome=9, description="CLOSED ALL YEAR 2026"),
             _guide_camp(name="I", firstCome=1, description="The road is closed in winter.")]
    rows = parkfinder.guides.build("no-reservation-camping", camps, [], parks)
    assert [(r["code"], [i["name"] for i in r["items"]]) for r in rows] == [("yose", ["B"]), ("zion", ["A", "I"])]
    rows = parkfinder.guides.build("campgrounds-with-showers", camps, [], parks)
    assert rows[0]["items"] == [{"name": "E", "text": "Hot, seasonal, 60 sites, $20"}]


def test_fee_guides():
    f = parkfinder.essentials.normalize_fees
    fees = [f({"parkCode": "a", "isFeeFreePark": True, "isParkingFeePossible": True}),
            f({"parkCode": "b", "cashless": "Yes", "fees": [
                {"entranceFeeType": "Entrance - Private Vehicle", "cost": "35.00"}]})]
    parks = [{"parkCode": "a"}, {"parkCode": "b"}]
    free = parkfinder.guides.build("free-national-parks", [], fees, parks)
    assert [r["code"] for r in free] == ["a"] and "cost extra" in free[0]["fact"]
    assert [r["fact"] for r in parkfinder.guides.build("card-only-national-parks", [], fees, parks)] == [
        "$35 per car, card only"]


def test_guides_never_publish_the_snapshot(client):
    assert client.get("/guides").status_code == 200
    page = client.get("/guides/no-reservation-camping")
    assert page.status_code == 503 and "noindex" in page.text
    assert client.get("/guides/nope").status_code == 404


def test_activities_are_grouped_and_sorted():
    act = parkfinder.activities
    raw = lambda title, name, duration, **kw: {"title": title, "duration": duration,
                                               "activities": [{"name": name}], **kw}
    things = [act.normalize(r) for r in (
        raw("Long", "Hiking", "2-4 Hours", isReservationRequired="true"),
        raw("Short", "Front-Country Hiking", "30-60 Minutes", season=["Winter"]),
        raw("Paddle", "Canoeing", ""))]
    groups = act.overview(["Hiking", "Shopping", "Water Skiing", "Camping", "Stargazing"], things)
    assert [g["name"] for g in groups] == ["Hiking", "On the water", "Stargazing"]
    assert [t["title"] for t in groups[0]["things"]] == ["Short", "Long"]
    assert groups[0]["things"][0]["tags"] == ["30-60 minutes", "Winter only"]
    assert "Reservation needed" in groups[0]["things"][1]["tags"]
    assert act.hiking_item(groups)["answer"] == "Yes"
    assert act.hiking_item([])["answer"] == "Not listed"


def test_find_works_without_javascript(client):
    assert client.get("/find?q=zion").headers["Location"] == ZION
    assert "matches for" in client.get("/find?q=utah").text
    assert "No parks match" in client.get("/find?q=%3Cscript%3Ezz").text
    assert "<script>zz" not in client.get("/find?q=%3Cscript%3Ezz").text
    assert client.get("/find").status_code == 200


def test_search_ignores_accents(monkeypatch):
    park = {"parkCode": "hale", "name": "Haleakal\u0101 National Park", "states": "HI", "designation": "National Park"}
    monkeypatch.setattr(parkfinder, "get_parks", lambda: ([park], "live"))
    assert parkfinder.find_parks("haleakala") == [park]


def test_site_name_is_configurable(client, monkeypatch):
    monkeypatch.setenv("SITE_NAME", "Trail & Tap")
    home = client.get("/").text
    assert "Trail &amp; Tap" in home and "Before the Park" not in home
    assert client.get("/manifest.webmanifest").get_json(force=True)["name"] == "Trail & Tap"


def test_one_bad_record_does_not_lose_the_rest():
    good = {"parkCode": "zion", "fullName": "Zion"}
    bad = {"parkCode": "bad", "images": "not a list of images", "contacts": "?"}
    assert [p["name"] for p in parkfinder.each(parkfinder.normalize_park, [bad, good])] == ["Zion"]
    with pytest.raises((TypeError, AttributeError)):
        parkfinder.each(parkfinder.normalize_park, [bad])


def test_simultaneous_visitors_share_one_load():
    calls = []

    def slow():
        calls.append(1)
        time.sleep(0.05)
        return "data"
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda _: parkfinder.cached("shared", 60, slow), range(8)))
    assert results == ["data"] * 8 and len(calls) == 1


def test_double_counted_and_closed_campgrounds_make_no_claims():
    camps = [_guide_camp(name="A", firstCome=60, reservable=60),
             _guide_camp(name="B", firstCome=60, description="CLOSED ALL YEAR 2026")]
    assert not any("first come" in line for line in parkfinder.camping.insights(camps))


def test_security_headers_and_uppercase_codes(client):
    resp = client.get("/")
    assert "default-src 'self'" in resp.headers["Content-Security-Policy"]
    assert client.get("/parks/ZION").headers["Location"] == "/parks/zion"


def test_every_stored_photo_exists_and_is_credited(client):
    assert len(parkfinder.LOCAL_PHOTOS) > 50
    for code, photo in parkfinder.LOCAL_PHOTOS.items():
        assert photo["credit"].startswith("NPS")
        for size in ("thumb", "card", "hero"):
            assert client.get(parkfinder.photo_url({"parkCode": code}, size)).status_code == 200


def test_urgent_alerts_come_first(monkeypatch):
    alerts = [{"parkCode": "zion", "category": c} for c in ("Information", "Park Closure", "Danger")]
    monkeypatch.setattr(parkfinder, "load", lambda *a: (alerts, "live"))
    assert [a["category"] for a in parkfinder.get_alerts("zion")[0]] == ["Danger", "Park Closure", "Information"]
