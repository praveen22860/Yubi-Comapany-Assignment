"""Hostile input, CLI and live HTTP server."""
import json
import threading
import urllib.error
import urllib.request
from datetime import date
from http.server import ThreadingHTTPServer

import pytest

from bondengine import io
from bondengine.bond import Bond, BondSpec
from bondengine.cli import main
from bondengine.curve import ZeroCurve
from bondengine.errors import MarketDataError, TermSheetError
from bondengine.server import make_handler

from conftest import DATA

GOOD = {"isin": "X", "issue_date": "2026-01-15", "maturity_date": "2031-01-15",
        "coupon_rate": 0.07}


@pytest.mark.parametrize("patch", [
    {"cuopon_rate": 0.1}, {"coupon_rate": 7.5}, {"coupon_rate": "nan"}, {"face_value": -1},
    {"maturity_date": "2025-01-01"}, {"maturity_date": "9999-01-01"}, {"day_count": "ACT/999"},
    {"frequency": 2.5}, {"floating": "no"}, {"ex_coupon_days": 400}, {"isin": ""},
    {"amortization": [["2028-01-15", 70], ["2029-01-15", 70]]},
    {"amortization": [["2028-02-01", 10]]},
    {"call_schedule": [["2029-01-15", -1]]},
    {"rate_floor": 0.2, "rate_cap": 0.1},
])
def test_bad_term_sheets_rejected(patch):
    with pytest.raises(TermSheetError):
        Bond.build(BondSpec.from_dict(GOOD | patch))


@pytest.mark.parametrize("raw", [
    {"curve_date": "2026-12-04", "zero_pillars": []},
    {"curve_date": "2026-12-04", "zero_pillars": [["2027-12-04", 7.0]]},
    {"curve_date": "2026-12-04", "zero_pillars": [["2028-12-04", .07], ["2027-12-04", .07]]},
    {"curve_date": "2026-12-04", "deposits": [[6, .05], [3, .05]]},
    {"curve_date": "2026-12-04", "par_bonds": [[13, .05]]},
    {"zero_pillars": []},
])
def test_bad_curves_rejected(raw):
    with pytest.raises(MarketDataError):
        ZeroCurve.from_dict(raw)


def test_stale_and_future_curves_rejected():
    for as_of in (date(2026, 12, 20), date(2026, 12, 3)):
        with pytest.raises(MarketDataError):
            io.load_curve(DATA / "curve.json", as_of=as_of)


def test_json_nan_rejected():
    with pytest.raises(MarketDataError):
        io.parse_json('{"yield": NaN}')


def test_cli_demo_and_price(capsys):
    assert main(["demo", "--data", str(DATA)]) == 0
    assert "DEMO-GSEC-36" in capsys.readouterr().out
    assert main(["price", "--data", str(DATA), "--request",
                 str(DATA / "request.example.json")]) == 0
    assert json.loads(capsys.readouterr().out)["quote"]["isin"] == "EXAMPLE-1"
    assert main(["price", "--data", str(DATA), "--request", "missing.json"]) == 2


@pytest.fixture(scope="module")
def base_url():
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(DATA))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def _post(url, body, content_type="application/json"):
    data = body if isinstance(body, bytes) else json.dumps(body).encode()
    request = urllib.request.Request(url, data, {"Content-Type": content_type})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        return error.code, json.load(error)


def test_http_price_samples_and_every_sample_bond(base_url):
    with urllib.request.urlopen(base_url + "/api/samples", timeout=10) as r:
        samples = json.load(r)
    for bond in samples["bonds"]:
        status, body = _post(base_url + "/api/price", {
            "bond": bond, "settlement": samples["settlement"], "clean_price": 100.0})
        assert status == 200, body
    assert _post(base_url + "/api/elasticity", samples["demand"])[0] == 200
    assert _post(base_url + "/api/book",
                 {"orders": samples["orders"], "issue_lots": 1000})[0] == 200


@pytest.mark.parametrize("body", [
    b"{", b"[]", b'{"bond": 5, "settlement": "2026-12-04", "yield": 0.1}',
    json.dumps({"bond": GOOD, "settlement": "2026-12-04"}).encode(),
    json.dumps({"bond": GOOD, "settlement": "2026-12-04", "yield": 99}).encode(),
    json.dumps({"bond": GOOD, "settlement": "2026-12-04", "yield": [1]}).encode(),
    json.dumps({"bond": GOOD | {"call_schedule": 3}, "settlement": "2026-12-04",
                "yield": 0.1}).encode(),
])
def test_http_hostile_payloads_get_400(base_url, body):
    status, payload = _post(base_url + "/api/price", body)
    assert status == 400 and "error" in payload


def test_http_wrong_content_type_and_route(base_url):
    assert _post(base_url + "/api/price", {}, "text/plain")[0] == 415
    assert _post(base_url + "/api/nope", {})[0] == 404


@pytest.mark.parametrize("path,body", [
    # Regression cases found by fuzzing: each of these used to return HTTP 500.
    ("price", {"bond": GOOD, "settlement": "2026-12-04", "yield": 10**400}),
    ("price", {"bond": GOOD, "settlement": "2026-12-04", "yield": 0.07, "quantity": 10**200}),
    ("price", {"bond": GOOD | {"face_value": 10**400}, "settlement": "2026-12-04", "yield": 0.07}),
    ("price", {"bond": GOOD | {"issue_date": None}, "settlement": "2026-12-04", "yield": 0.07}),
    ("price", {"bond": GOOD | {"issue_date": "0001-01-01", "maturity_date": "0003-01-01"},
               "settlement": "0002-01-01", "yield": 0.07}),
    ("elasticity", {"prices": [10**400, 1, 2], "quantities": [1, 2, 3]}),
    ("elasticity", {"prices": [99, 100, 101], "quantities": [30.0, 29.99999, 29.99998],
                    "target_quantity": 1e-300}),
    ("book", {"orders": [{"order_id": "a", "price": 99, "lots": 10**400}], "issue_lots": 1}),
    ("book", {"orders": [], "issue_lots": 10**400}),
])
def test_http_overflow_inputs_get_400_not_500(base_url, path, body):
    status, payload = _post(f"{base_url}/api/{path}", body)
    assert status == 400 and "error" in payload


def test_extreme_yield_and_unsolvable_spread_still_return_a_quote(base_url):
    request = {"bond": GOOD, "settlement": "2026-12-04"}
    status, body = _post(base_url + "/api/price", request | {"yield": 10.0})
    assert status == 200, body
    status, body = _post(base_url + "/api/price", request | {"clean_price": 2000.0})
    assert status == 200 and "curve_error" in body and "curve" not in body, body
