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
    for path in ("/statics/js/logic.js", "/statics/js/bar.js",
                 "/statics/css/style.css", "/statics/img/park.png", "/statics/img/camping.png"):
        assert client.get(path).status_code == 200, path


def test_snapshot_parks_without_key(client):
    body = client.get("/api/parks").get_json()
    assert body["source"] == "snapshot"
    codes = {p["parkCode"] for p in body["data"]}
    assert "grca" in codes and len(codes) == len(body["data"])
    grca = next(p for p in body["data"] if p["parkCode"] == "grca")
    assert grca["latitude"] and grca["address"]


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
    p = body["data"][0]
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
