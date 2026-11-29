#!/usr/bin/env python3
"""
test_quick.py – Module tests for FlightMatcher.

Tests:
  1. All module imports
  2. Metro group assertions
  3. Mock flight generation
  4. SQLite cache + matcher
  5. SerpApi parser (google_flights mock JSON)
  6. Architecture Updates: price_history, empty cache, Metro expansion, filters & redact
  7. Kiwi MCP response parser
  8. Date range + weekday generation
  9. Airport chunking
  10. Kiwi Cache Preservation
  11. Unified Schedule Filters & Numeric Price Formatting
  12. Set-Inclusion & Range Coverage Cache Optimization
  13. Exact Matcher dest_airports, EN/PL Weekdays & Static Verification
  14. Deep Bug Hunt & Edge-Case Audit Regressions (incl. headless Streamlit AppTest)
"""

import json
import os
import shutil
import sqlite3
import tempfile
from datetime import datetime, timedelta

# ===== 1. Imports =====
print("=== 1. Imports ===")
import config
import engine.db
import engine.safety
import engine.matcher
import providers.mock_provider
import providers.serpapi_client
import providers.kiwi_mcp
print("  All modules imported OK")

# Clean up production data/flights.db if legacy test records exist
prod_db_path = engine.db.DB_PATH
if os.path.exists(prod_db_path):
    try:
        _p_conn = sqlite3.connect(prod_db_path)
        _p_conn.execute("DELETE FROM flights WHERE raw_json LIKE '%https://kiwi.com/book/test%'")
        _p_conn.execute("DELETE FROM query_cache WHERE params_json LIKE '%\"2027-01-01\"%'")
        _p_conn.commit()
        _p_conn.close()
    except Exception:
        pass

# Setup temporary SQLite database for test isolation
_test_tmp_dir = tempfile.mkdtemp()
engine.db.DB_PATH = os.path.join(_test_tmp_dir, "test_flights.db")

# ===== 2. Metro groups =====
print("\n=== 2. Metro Groups ===")
assert config.get_metro_group("BGY") == "MILAN"
assert config.get_metro_group("MXP") == "MILAN"
assert config.get_metro_group("LIN") == "MILAN"
assert config.get_metro_group("FCO") == "ROME"
assert config.get_metro_group("CIA") == "ROME"
assert config.get_metro_group("CTA") == "SICILY_EAST"
assert config.get_metro_group("CIY") == "SICILY_EAST"
assert config.get_metro_group("PMO") == "SICILY_WEST"
assert config.get_metro_group("TPS") == "SICILY_WEST"
assert config.get_metro_group("KUT") == "KUT"
assert config.get_metro_group("AGP") == "AGP"
assert config.get_metro_group("SAW") == "ISTANBUL"
assert config.get_metro_group("IST") == "ISTANBUL"
assert config.get_metro_group("BCN") == "BARCELONA"
assert config.get_metro_group("GRO") == "BARCELONA"
assert config.get_metro_group("STN") == "LONDON"
assert config.get_metro_group("CDG") == "PARIS"
assert config.get_metro_group("ARN") == "STOCKHOLM"
assert config.get_metro_group("OSL") == "OSLO"
assert config.get_metro_group("CRL") == "BRUSSELS"
print("  All metro group tests PASSED")

# ===== 3. Mock flights =====
print("\n=== 3. Mock Flight Generation ===")
flights = providers.mock_provider.generate_mock_flights(
    ["KRK", "KTW"], ["BGY", "MXP", "FCO", "CIA", "CTA", "CIY", "KUT"],
    "2027-03-15", "2027-03-22", direction="both"
)
print(f"  Generated {len(flights)} mock flights")
assert len(flights) > 0
assert all(f["currency"] == "EUR" for f in flights)
assert all("[MOCK]" in f["airline"] for f in flights)
print("  Mock flights OK")

# ===== 4. SQLite cache + matcher =====
print("\n=== 4. SQLite Cache + Matcher ===")
conn = engine.db.get_connection()
params = {"test": True, "origins": ["KRK", "KTW"],
          "dests": ["BGY", "MXP", "FCO", "CIA", "CTA", "CIY", "KUT"]}
engine.db.store_flights(conn, "mock", params, flights, is_mock=True)
qh = engine.db.compute_query_hash("mock", params)
cached = engine.db.get_cached_flights(conn, qh)
print(f"  Cached {len(cached)} flights")
assert len(cached) == len(flights)

matched = engine.matcher.match_roundtrips(
    conn, origin_airports=["KRK", "KTW"],
    min_nights=5, max_nights=10,
    allow_different_return_airport=True,
)
print(f"  Matched {len(matched)} round-trips")
assert len(matched) > 0
m = matched[0]
print(f"  Best: {m['out_orig']}->{m['out_dest']} / {m['ret_orig']}->{m['ret_dest']} = {m['total_eur']:.0f}EUR, {m['nights']}n")

# Verify metro_group matching correctness
for m in matched:
    assert m["out_dest_metro"] == m["ret_orig_metro"], \
        f"Metro mismatch: {m['out_dest']}({m['out_dest_metro']}) != {m['ret_orig']}({m['ret_orig_metro']})"
print("  All matched pairs have correct metro_group alignment")
conn.close()

# ===== 5. SerpApi google_flights parser =====
print("\n=== 5. SerpApi google_flights Parser ===")
mock_gf_response = {
    "best_flights": [
        {
            "flights": [
                {
                    "departure_airport": {"id": "KRK", "name": "Krakow", "time": "2027-03-15 06:15"},
                    "arrival_airport": {"id": "BGY", "name": "Milano Bergamo", "time": "2027-03-15 08:05"},
                    "airline": "Ryanair",
                    "flight_number": "FR 1234",
                }
            ],
            "price": 25,
            "total_duration": 110,
        },
        {
            "flights": [
                {
                    "departure_airport": {"id": "KTW", "name": "Katowice", "time": "2027-03-15 10:30"},
                    "arrival_airport": {"id": "FCO", "name": "Rome Fiumicino", "time": "2027-03-15 12:45"},
                    "airline": "Wizz Air",
                    "flight_number": "W6 5678",
                }
            ],
            "price": 35,
            "total_duration": 135,
        }
    ],
    "other_flights": [
        {
            "flights": [
                {
                    "departure_airport": {"id": "KRK", "name": "Krakow", "time": "2027-03-15 14:00"},
                    "arrival_airport": {"id": "VIE", "name": "Vienna", "time": "2027-03-15 15:10"},
                    "airline": "Austrian",
                    "flight_number": "OS 111",
                },
                {
                    "departure_airport": {"id": "VIE", "name": "Vienna", "time": "2027-03-15 17:00"},
                    "arrival_airport": {"id": "CTA", "name": "Catania", "time": "2027-03-15 19:30"},
                    "airline": "Austrian",
                    "flight_number": "OS 222",
                }
            ],
            "price": 89,
            "total_duration": 330,
        }
    ]
}

parsed_gf = providers.serpapi_client.parse_google_flights_response(
    mock_gf_response, direction="outbound", query_date="2027-03-15"
)
print(f"  Parsed {len(parsed_gf)} flights from mock google_flights response")
assert len(parsed_gf) == 3

# Check first flight
f1 = parsed_gf[0]
assert f1["orig_airport"] == "KRK"
assert f1["dest_airport"] == "BGY"
assert f1["price_eur"] == 25.0
assert f1["stops"] == 0
assert f1["dest_metro_group"] == "MILAN"
assert f1["flight_no"] == "FR 1234"
print(f"  Flight 1: {f1['orig_airport']}->{f1['dest_airport']} {f1['price_eur']}EUR stops={f1['stops']} metro={f1['dest_metro_group']}")

# Check second flight
f2 = parsed_gf[1]
assert f2["orig_airport"] == "KTW"
assert f2["dest_airport"] == "FCO"
assert f2["dest_metro_group"] == "ROME"
assert f2["flight_no"] == "W6 5678"
print(f"  Flight 2: {f2['orig_airport']}->{f2['dest_airport']} {f2['price_eur']}EUR metro={f2['dest_metro_group']}")

# Check connecting flight
f3 = parsed_gf[2]
assert f3["orig_airport"] == "KRK"
assert f3["dest_airport"] == "CTA"
assert f3["stops"] == 1
assert f3["dest_metro_group"] == "SICILY_EAST"
assert f3["flight_no"] == "OS 111"
print(f"  Flight 3: {f3['orig_airport']}->{f3['dest_airport']} {f3['price_eur']}EUR stops={f3['stops']} metro={f3['dest_metro_group']}")
print("  google_flights parser OK")

# ===== 6. Architecture Updates: price_history, empty cache, Metro expansion, filters & redact =====
print("\n=== 6. Architecture Updates: price_history, empty cache, Metro expansion, filters & redact ===")

# 1. price_history table & clear_cache preservation
conn_6 = engine.db.get_connection()
p6 = {"origins": ["KRK"], "dests": ["FCO"], "date": "2027-05-01"}
f6 = [
    {
        "provider": "serpapi_gf",
        "direction": "outbound",
        "orig_airport": "KRK",
        "dest_airport": "FCO",
        "orig_metro_group": "KRK",
        "dest_metro_group": "ROME",
        "flight_date": "2027-05-01",
        "departure_time": "10:00",
        "arrival_time": "12:00",
        "airline": "Ryanair",
        "flight_no": "FR 1234",
        "price_eur": 50.0,
        "stops": 0,
        "is_mock": False,
        "raw_json": json.dumps({"return_date": "2027-05-08"}),
    }
]
engine.db.store_flights(conn_6, "serpapi_gf", p6, f6, is_mock=False)
ph_count = conn_6.execute("SELECT COUNT(*) FROM price_history").fetchone()[0]
assert ph_count >= 1, f"Expected at least 1 row in price_history, got {ph_count}"

# Test clear_cache preserves price_history
engine.db.clear_cache(conn_6)
flights_after_clear = conn_6.execute("SELECT COUNT(*) FROM flights").fetchone()[0]
cache_after_clear = conn_6.execute("SELECT COUNT(*) FROM query_cache").fetchone()[0]
ph_after_clear = conn_6.execute("SELECT COUNT(*) FROM price_history").fetchone()[0]
assert flights_after_clear == 0, "flights table must be empty after clear_cache"
assert cache_after_clear == 0, "query_cache table must be empty after clear_cache"
assert ph_after_clear == ph_count, "price_history table must be preserved after clear_cache"
print("  price_history persistence & clear_cache preservation OK")

# Re-seed flights for subsequent tests
engine.db.store_flights(conn_6, "mock", params, flights, is_mock=True)

# 2. Caching empty results (flights = [] -> is_cache_valid == True)
empty_p = {"origins": ["KRK"], "dests": ["FCO"], "date": "2027-05-02"}
engine.db.store_flights(conn_6, "serpapi_gf", empty_p, [], is_mock=False)
empty_qh = engine.db.compute_query_hash("serpapi_gf", empty_p)
assert engine.db.is_cache_valid(conn_6, empty_qh, ttl_hours=24) is True, "Empty flight result must be cached"
cached_empty = engine.db.get_cached_flights(conn_6, empty_qh)
assert cached_empty == [], "Cached empty flights must return empty list"
print("  Empty result caching (0 flights -> cache valid) OK")

# 3. Metro group expansion & FCO -> CIA pairing in match_roundtrips
assert "LONDON" in config.METRO_GROUPS
assert "PARIS" in config.METRO_GROUPS
assert config.expand_with_metro_siblings(["FCO"]) == ["FCO", "CIA"]

leg_out = [{
    "provider": "serpapi_gf", "direction": "outbound", "orig_airport": "KRK", "dest_airport": "FCO",
    "orig_metro_group": "KRK", "dest_metro_group": "ROME", "flight_date": "2027-05-10",
    "departure_time": "08:00", "arrival_time": "10:00", "airline": "Ryanair", "flight_no": "FR 101",
    "price_eur": 40.0, "stops": 0, "is_mock": False,
}]
leg_ret = [{
    "provider": "serpapi_gf", "direction": "inbound", "orig_airport": "CIA", "dest_airport": "KRK",
    "orig_metro_group": "ROME", "dest_metro_group": "KRK", "flight_date": "2027-05-15",
    "departure_time": "14:00", "arrival_time": "16:00", "airline": "Wizz Air", "flight_no": "W6 202",
    "price_eur": 45.0, "stops": 0, "is_mock": False,
}]
p_out_metro = {"test": "metro_out"}
p_ret_metro = {"test": "metro_ret"}
engine.db.store_flights(conn_6, "serpapi_gf", p_out_metro, leg_out, is_mock=False)
engine.db.store_flights(conn_6, "serpapi_gf", p_ret_metro, leg_ret, is_mock=False)

matched_metro = engine.matcher.match_roundtrips(
    conn_6,
    origin_airports=["KRK"],
    dest_airports=["FCO"],  # only FCO specified by user
    min_nights=4,
    max_nights=6,
    is_mock=False,
)
assert len(matched_metro) == 1, f"Expected 1 matched combo for FCO->CIA, got {len(matched_metro)}"
assert matched_metro[0]["out_dest"] == "FCO"
assert matched_metro[0]["ret_orig"] == "CIA"
print("  Metro group expansion & FCO->CIA sibling pairing in match_roundtrips OK")
conn_6.close()

# 4. Price <= 0 rejection and clean flight_no (no duplicated airline)
raw_bad_price_gf = {
    "best_flights": [
        {
            "flights": [{"departure_airport": {"id": "KRK", "time": "2027-05-01 10:00"},
                         "arrival_airport": {"id": "BGY", "time": "2027-05-01 12:00"},
                         "airline": "Ryanair", "flight_number": "FR 1234"}],
            "price": 0,  # invalid price <= 0
        },
        {
            "flights": [{"departure_airport": {"id": "KRK", "time": "2027-05-01 10:00"},
                         "arrival_airport": {"id": "BGY", "time": "2027-05-01 12:00"},
                         "airline": "Ryanair", "flight_number": "FR 1234"}],
            "price": 45,  # valid price
        },
    ]
}
parsed_test_gf = providers.serpapi_client.parse_google_flights_response(raw_bad_price_gf, "outbound", "2027-05-01")
assert len(parsed_test_gf) == 1, f"Expected 1 valid flight (price > 0), got {len(parsed_test_gf)}"
assert parsed_test_gf[0]["price_eur"] == 45.0
assert parsed_test_gf[0]["flight_no"] == "FR 1234", f"Expected 'FR 1234', got '{parsed_test_gf[0]['flight_no']}'"

raw_bad_kiwi = {
    "result": {
        "content": [{
            "type": "text",
            "text": json.dumps({
                "currency": "EUR",
                "itineraries": [
                    {"price": 0, "outbound": {"segments": [{"from": "KRK", "to": "BGY"}]}},
                    {"price": 55.0, "outbound": {"segments": [{"from": "KRK", "to": "BGY", "carrierName": "Ryanair", "flightNumber": "FR100"}]}},
                ]
            })
        }]
    }
}
parsed_test_kiwi = providers.kiwi_mcp.parse_kiwi_response(raw_bad_kiwi, "KRK", "BGY")
assert len(parsed_test_kiwi) == 1, f"Expected 1 valid kiwi flight (price > 0), got {len(parsed_test_kiwi)}"
assert parsed_test_kiwi[0]["price_eur"] == 55.0
print("  Price <= 0 rejection and clean flight_no ('FR 1234') OK")

# 5. Redaction of api_key in safety._redact_api_key
msg_with_key = "Failed request to https://serpapi.com/search?api_key=secret12345&engine=google_flights"
redacted = engine.safety._redact_api_key(msg_with_key)
assert "secret12345" not in redacted
assert "api_key=***" in redacted
print("  _redact_api_key masking OK")

# 6. Roundtrip cache persistence (return_date & nights preservation via raw_json=None)
raw_gf_rt = {
    "best_flights": [{
        "flights": [
            {"departure_airport": {"id": "KRK", "time": "2027-05-01 10:00"},
             "arrival_airport": {"id": "BCN", "time": "2027-05-01 13:00"},
             "airline": "Ryanair", "flight_number": "FR 1234"}
        ],
        "price": 89.0,
    }]
}
parsed_rt = providers.serpapi_client.parse_google_flights_response(
    raw_gf_rt, direction="roundtrip", query_date="2027-05-01", return_date="2027-05-08"
)
assert len(parsed_rt) == 1
assert parsed_rt[0]["return_date"] == "2027-05-08"
assert parsed_rt[0]["nights"] == 7
assert parsed_rt[0]["raw_json"] is None

conn_6_rt = engine.db.get_connection()
p_rt = {"origins": ["KRK"], "dests": ["BCN"], "date": "2027-05-01", "return_date": "2027-05-08"}
engine.db.store_flights(conn_6_rt, "serpapi_gf", p_rt, parsed_rt, is_mock=False)
qh_rt = engine.db.compute_query_hash("serpapi_gf", p_rt)
cached_rt = engine.db.get_cached_flights(conn_6_rt, qh_rt)
assert len(cached_rt) == 1
assert cached_rt[0]["return_date"] == "2027-05-08", f"Expected return_date '2027-05-08', got {cached_rt[0].get('return_date')}"
assert cached_rt[0]["nights"] == 7, f"Expected nights 7, got {cached_rt[0].get('nights')}"
conn_6_rt.close()
print("  Roundtrip return fields (return_date, nights) cache persistence OK")

# 7. calculate_search_cost exact remaining SerpApi credit subtraction
_orig_mock_mode = engine.safety.MOCK_MODE
_orig_check_account = engine.safety.check_serpapi_account
try:
    engine.safety.MOCK_MODE = False
    engine.safety.check_serpapi_account = lambda _key: {"plan_searches_left": 999}
    cost_rep = engine.safety.calculate_search_cost(
        total_queries=5,
        cached_queries=2,
        provider="serpapi_gf",
        api_key="test_dummy_key",
    )
    assert cost_rep.blocked is False, f"Expected unblocked budget report, got: {cost_rep.block_reason}"
    assert cost_rep.http_queries_needed == 3
    assert cost_rep.serpapi_searches_left == 999
    assert any(
        "dostępne 999" in d and "koszt wyszukiwania: 3" in d and "po odjęciu zostanie: 996" in d
        for d in cost_rep.details
    ), f"Unexpected calculate_search_cost details: {cost_rep.details}"
finally:
    engine.safety.MOCK_MODE = _orig_mock_mode
    engine.safety.check_serpapi_account = _orig_check_account
print("  calculate_search_cost SerpApi credit subtraction (999 - 3 = 996) OK")

# 8. cleanup_corrupted_flights (deletes corrupted rows, preserves valid One-Way legs)
_orig_db_path = engine.db.DB_PATH
engine.db.DB_PATH = os.path.join(_test_tmp_dir, "test_sub6_isolated.db")
try:
    conn_iso = engine.db.get_connection()
    now_iso = "2027-06-01T10:00:00+00:00"
    # Insert 1 valid LIVE One-Way flight (no return_date) + 4 corrupted rows
    conn_iso.executemany(
        """INSERT INTO flights (
            provider, direction, orig_airport, dest_airport,
            orig_metro_group, dest_metro_group, flight_date,
            departure_time, arrival_time, airline, flight_no,
            price_eur, currency, stops, duration_min, booking_token,
            raw_json, query_hash, fetched_at, is_mock
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'EUR', 0, 120, NULL, ?, ?, ?, ?)""",
        [
            # Valid LIVE One-Way outbound leg (MUST survive)
            ("serpapi_gf", "outbound", "KRK", "BGY", "KRK", "MILAN", "2027-06-10", "08:30", "10:20", "Ryanair", "FR101", 39.0, None, "qh_valid_ow", now_iso, 0),
            # Corrupted 1: empty orig_airport
            ("serpapi_gf", "outbound", "", "BGY", "", "MILAN", "2027-06-10", "08:30", "10:20", "Ryanair", "FR102", 39.0, None, "qh_bad_orig", now_iso, 0),
            # Corrupted 2: LIVE row with empty airline
            ("serpapi_gf", "outbound", "KRK", "BGY", "KRK", "MILAN", "2027-06-10", "08:30", "10:20", "", "FR103", 39.0, None, "qh_bad_air", now_iso, 0),
            # Corrupted 3: price_eur <= 0
            ("serpapi_gf", "inbound", "BGY", "KRK", "MILAN", "KRK", "2027-06-15", "18:00", "19:50", "Ryanair", "FR104", 0.0, None, "qh_bad_price", now_iso, 0),
            # Corrupted 4: LIVE roundtrip missing return_date in raw_json
            ("kiwi_mcp", "roundtrip", "KRK", "BGY", "KRK", "MILAN", "2027-06-10", "08:30", "10:20", "Ryanair", "FR105", 79.0, '{"note": "incomplete"}', "qh_bad_rt", now_iso, 0),
        ],
    )
    conn_iso.commit()

    deleted_cnt = engine.db.cleanup_corrupted_flights(conn_iso)
    assert deleted_cnt == 4, f"Expected 4 corrupted rows deleted, got {deleted_cnt}"
    remaining_hashes = [r[0] for r in conn_iso.execute("SELECT query_hash FROM flights").fetchall()]
    assert remaining_hashes == ["qh_valid_ow"], f"Expected only valid One-Way leg to survive, got {remaining_hashes}"
    print("  cleanup_corrupted_flights (purges 4 corrupted, preserves valid One-Way) OK")

    # 9. saved_searches (Favorites ★ & History persistence + clear_cache preservation)
    hist_params = {"origins": ["KRK"], "dests": ["BGY", "MXP"], "dest_groups": ["MILAN"], "dep_from": "2027-06-01", "dep_to": "2027-06-10", "nmin": 3, "nmax": 7}
    fav_params = {"origins": ["KRK", "KTW"], "dests": ["FCO", "CIA"], "dest_groups": ["ROME"], "dep_from": "2027-07-01", "dep_to": "2027-07-15", "nmin": 4, "nmax": 8}

    hist_id = engine.db.save_search_profile(conn_iso, "exact", hist_params, is_favorite=False)
    fav_id = engine.db.save_search_profile(conn_iso, "exact", fav_params, name="Summer Rome", is_favorite=True)
    # Re-saving same fav params as history must preserve is_favorite=1 and custom name
    fav_id_again = engine.db.save_search_profile(conn_iso, "exact", fav_params, is_favorite=False)
    assert fav_id_again == fav_id

    saved_list = engine.db.get_saved_searches(conn_iso, tab_target="exact")
    assert len(saved_list) == 2, f"Expected 2 saved searches, got {len(saved_list)}"
    assert saved_list[0]["id"] == fav_id and saved_list[0]["is_favorite"] == 1
    assert saved_list[0]["name"] == "Summer Rome"
    assert saved_list[0]["params"]["origins"] == ["KRK", "KTW"]
    assert saved_list[1]["id"] == hist_id and saved_list[1]["is_favorite"] == 0

    # clear_cache must NOT wipe saved_searches
    engine.db.clear_cache(conn_iso)
    saved_after_clear = engine.db.get_saved_searches(conn_iso, tab_target="exact")
    assert len(saved_after_clear) == 2, f"Expected saved_searches preserved after clear_cache, got {len(saved_after_clear)}"

    engine.db.delete_saved_search(conn_iso, hist_id)
    assert len(engine.db.get_saved_searches(conn_iso, tab_target="exact")) == 1

    # Legacy formatted labels in saved_searches auto-normalize to clean IATA codes on read
    legacy_params = {"origins": ["Krakow (KRK)", "KTW"], "dests": ["Marrakesh (RAK)", "Tangier (TNG)"]}
    leg_id = engine.db.save_search_profile(conn_iso, "kiwi", legacy_params, name="Legacy Labels", is_favorite=True)
    leg_rows = [r for r in engine.db.get_saved_searches(conn_iso, tab_target="kiwi") if r["id"] == leg_id]
    assert len(leg_rows) == 1
    assert leg_rows[0]["params"]["origins"] == ["KRK", "KTW"]
    assert leg_rows[0]["params"]["dests"] == ["RAK", "TNG"]

    conn_iso.close()
    print("  saved_searches (Favorites ★, History, clear_cache preservation, legacy IATA cleanup & delete) OK")
finally:
    engine.db.DB_PATH = _orig_db_path

# 10. IATA normalization (config + serpapi_client) and inbound mock_provider without return_date
assert config.normalize_iata_code("Krakow (KRK)") == "KRK"
assert config.normalize_iata_code("  ktw ") == "KTW"
assert config.normalize_iata_code("Kraków") == "KRK"
assert config.normalize_iata_list(["Krakow (KRK)", "KTW", "Marrakesh (RAK)", "KRK"]) == ["KRK", "KTW", "RAK"]
assert config.expand_with_metro_siblings(["Rome Fiumicino (FCO)"]) == ["FCO", "CIA"]
assert providers.serpapi_client.chunk_airports(["Krakow (KRK)", "Katowice (KTW)"], 6) == [["KRK", "KTW"]]
gf_clean_p = providers.serpapi_client.build_google_flights_params(
    departure_id="Krakow (KRK), KTW", arrival_id="Marrakesh (RAK)", outbound_date="2027-05-10"
)
assert gf_clean_p["departure_id"] == "KRK,KTW"
assert gf_clean_p["arrival_id"] == "RAK"

inbound_only_mock = providers.mock_provider.generate_mock_flights(
    ["BGY", "FCO"], ["KRK", "KTW"], "2027-05-10", direction="inbound"
)
assert len(inbound_only_mock) > 0, "Expected non-empty inbound mock flights when return_date is None"
assert all(f["direction"] == "inbound" for f in inbound_only_mock)
assert all(f["orig_airport"] in {"BGY", "FCO"} for f in inbound_only_mock)
assert all(f["dest_airport"] in {"KRK", "KTW"} for f in inbound_only_mock)
assert all(f["flight_date"] == "2027-05-10" for f in inbound_only_mock)
print("  IATA normalization (config/serpapi_client) & inbound mock generation (return_date=None) OK")

# 11. backfill_saved_searches_from_cache (reconstructs LIVE history from query_cache/flights, idempotent)
_orig_db_path_bf = engine.db.DB_PATH
engine.db.DB_PATH = os.path.join(_test_tmp_dir, "test_backfill.db")
try:
    conn_bf = engine.db.get_connection()
    # Store LIVE Kiwi query + LIVE SerpApi outbound & inbound queries
    engine.db.store_flights(
        conn_bf,
        "kiwi_mcp",
        {"flyFrom": "KRK", "flyTo": "BGY", "date_from": "2027-08-01", "date_to": "2027-08-07", "return_from": "2027-08-04", "return_to": "2027-08-14", "nmin": 3, "nmax": 7, "direct_only": True},
        [{"provider": "kiwi_mcp", "direction": "roundtrip", "orig_airport": "KRK", "dest_airport": "BGY", "orig_metro_group": "KRK", "dest_metro_group": "MILAN", "flight_date": "2027-08-01", "departure_time": "07:00", "airline": "Ryanair", "price_eur": 60.0, "stops": 0, "return_date": "2027-08-05", "nights": 4}],
        is_mock=False,
    )
    engine.db.store_flights(
        conn_bf,
        "serpapi_gf",
        {"departure_id": "KRK,KTW", "arrival_id": "FCO,CIA", "outbound_date": "2027-09-10", "type": 2},
        [{"provider": "serpapi_gf", "direction": "outbound", "orig_airport": "KRK", "dest_airport": "FCO", "orig_metro_group": "KRK", "dest_metro_group": "ROME", "flight_date": "2027-09-10", "departure_time": "09:00", "airline": "Wizz Air", "price_eur": 35.0, "stops": 0}],
        is_mock=False,
    )
    engine.db.store_flights(
        conn_bf,
        "serpapi_gf",
        {"departure_id": "FCO,CIA", "arrival_id": "KRK,KTW", "outbound_date": "2027-09-15", "type": 2},
        [{"provider": "serpapi_gf", "direction": "inbound", "orig_airport": "CIA", "dest_airport": "KTW", "orig_metro_group": "ROME", "dest_metro_group": "KTW", "flight_date": "2027-09-15", "departure_time": "15:00", "airline": "Ryanair", "price_eur": 39.0, "stops": 0}],
        is_mock=False,
    )

    bf_first = engine.db.backfill_saved_searches_from_cache(conn_bf)
    assert bf_first == 2, f"Expected 2 backfilled history entries (kiwi + exact), got {bf_first}"
    all_bf = engine.db.get_saved_searches(conn_bf)
    assert len(all_bf) == 2
    by_tab = {r["tab_target"]: r for r in all_bf}
    assert "kiwi" in by_tab and "exact" in by_tab
    assert by_tab["kiwi"]["params"]["origins"] == ["KRK"]
    assert by_tab["kiwi"]["params"]["dests"] == ["BGY"]
    assert by_tab["kiwi"]["params"]["dep_from"] == "2027-08-01"
    assert by_tab["exact"]["params"]["origins"] == ["KRK", "KTW"]
    assert by_tab["exact"]["params"]["dests"] == ["FCO", "CIA"]
    assert by_tab["exact"]["params"]["dep_from"] == "2027-09-10"
    assert by_tab["exact"]["params"]["ret_from"] == "2027-09-15"

    # Second call must be 100% idempotent (0 new duplicates)
    bf_second = engine.db.backfill_saved_searches_from_cache(conn_bf)
    assert bf_second == 0, f"Expected 0 duplicates on repeated backfill, got {bf_second}"
    assert len(engine.db.get_saved_searches(conn_bf)) == 2

    # Cross-tab history deduplication: identical core params saved across kiwi/exact/combined -> keep 1 original HIST
    dup_core = {
        "origins": ["KRK", "KTW"], "dests": ["BCN", "AGP"],
        "dep_from": "2027-10-01", "dep_to": "2027-10-05",
        "ret_from": "2027-10-06", "ret_to": "2027-10-12",
        "nmin": 3, "nmax": 8, "out_weekdays": ["Pn", "Pt"], "ret_weekdays": ["Nd"], "direct_only": True,
    }
    id_orig = engine.db.save_search_profile(conn_bf, "exact", {**dup_core, "search_mode": "oneway"}, is_favorite=False)
    engine.db.save_search_profile(conn_bf, "kiwi", {**dup_core, "max_price": 200}, is_favorite=False)
    engine.db.save_search_profile(conn_bf, "combined", {**dup_core, "max_price": 200}, is_favorite=False)
    dedup_removed = engine.db.deduplicate_saved_search_history(conn_bf)
    assert dedup_removed == 2, f"Expected 2 cross-tab HIST duplicates removed, got {dedup_removed}"
    rem_ids = [r["id"] for r in engine.db.get_saved_searches(conn_bf)]
    assert id_orig in rem_ids and len(rem_ids) == 3

    # History copy matching an existing Favorite must be removed while Favorite survives
    fav_core = {
        "origins": ["WAW"], "dests": ["LIS"],
        "dep_from": "2027-11-01", "dep_to": "2027-11-05",
        "ret_from": "2027-11-06", "ret_to": "2027-11-12",
        "nmin": 4, "nmax": 7, "out_weekdays": ["Pn"], "ret_weekdays": ["Pt"], "direct_only": False,
    }
    fav_keep_id = engine.db.save_search_profile(conn_bf, "kiwi", fav_core, name="Lisbon Fav", is_favorite=True)
    engine.db.save_search_profile(conn_bf, "exact", {**fav_core, "search_mode": "oneway"}, is_favorite=False)
    assert engine.db.deduplicate_saved_search_history(conn_bf) == 1
    assert any(r["id"] == fav_keep_id and r["is_favorite"] == 1 for r in engine.db.get_saved_searches(conn_bf))

    conn_bf.close()
    print("  backfill_saved_searches_from_cache & deduplicate_saved_search_history OK")
finally:
    engine.db.DB_PATH = _orig_db_path_bf

# 12. SerpApi superset/subset cache hit & Country search formatting / normalization
_orig_db_path_sub = engine.db.DB_PATH
engine.db.DB_PATH = os.path.join(_test_tmp_dir, "test_serpapi_superset.db")
try:
    conn_sub = engine.db.get_connection()
    superset_p = {
        "departure_id": "KRK,KTW,WAW,WMI",
        "arrival_id": "BGY,MXP,FCO,CIA",
        "outbound_date": "2027-07-10",
        "type": 2,
    }
    engine.db.store_flights(conn_sub, "serpapi_gf", superset_p, [], is_mock=False)
    # Subset of cached airports on the exact same date -> 100% cache hit (0 HTTP)
    assert engine.db.is_serpapi_query_covered(
        conn_sub, ["KRK", "KTW"], ["FCO", "CIA"], "2027-07-10",
        trip_type=2, ttl_hours=72, is_mock=False, provider="serpapi_gf",
    ) is True, "Expected subset of cached airports to be covered (0 HTTP)"
    # Uncovered airport (GDN) must NOT be a cache hit
    assert engine.db.is_serpapi_query_covered(
        conn_sub, ["KRK", "GDN"], ["FCO", "CIA"], "2027-07-10",
        trip_type=2, ttl_hours=72, is_mock=False, provider="serpapi_gf",
    ) is False, "Expected uncovered origin GDN to miss cache"
    # Different date must NOT be a cache hit
    assert engine.db.is_serpapi_query_covered(
        conn_sub, ["KRK", "KTW"], ["FCO", "CIA"], "2027-07-11",
        trip_type=2, ttl_hours=72, is_mock=False, provider="serpapi_gf",
    ) is False, "Expected different outbound_date to miss cache"
    # Round-trip superset check (type=1)
    rt_superset_p = {
        "departure_id": "KRK,KTW,WAW",
        "arrival_id": "BCN,AGP,ALC",
        "outbound_date": "2027-07-10",
        "return_date": "2027-07-17",
        "type": 1,
    }
    engine.db.store_flights(conn_sub, "serpapi_gf", rt_superset_p, [], is_mock=False)
    assert engine.db.is_serpapi_query_covered(
        conn_sub, ["KRK"], ["BCN", "ALC"], "2027-07-10",
        trip_type=1, return_date="2027-07-17", ttl_hours=72, is_mock=False, provider="serpapi_gf",
    ) is True, "Expected RT subset to be covered"
    assert engine.db.is_serpapi_query_covered(
        conn_sub, ["KRK"], ["BCN", "ALC"], "2027-07-10",
        trip_type=1, return_date="2027-07-18", ttl_hours=72, is_mock=False, provider="serpapi_gf",
    ) is False, "Expected RT with different return_date to miss cache"
    conn_sub.close()
    print("  is_serpapi_query_covered superset/subset cache hit (type=2 & type=1) OK")
finally:
    engine.db.DB_PATH = _orig_db_path_sub

# Country search mapping & IATA extraction from 'City, Country (IATA)'
missing_countries = [code for code in config.AIRPORT_CITY_NAMES if code not in config.AIRPORT_COUNTRIES]
assert not missing_countries, f"Airports missing country mapping: {missing_countries}"
for eg_code in ("HRG", "CAI", "SSH", "SPX", "RMF"):
    assert config.get_country_name(eg_code, "EN") == "Egypt", f"Expected Egypt for {eg_code}"
    assert config.get_country_name(eg_code, "PL") == "Egipt", f"Expected Egipt for {eg_code}"
assert config.get_country_name("FCO", "EN") == "Italy" and config.get_country_name("FCO", "PL") == "Włochy"
assert config.get_country_name("BCN", "EN") == "Spain" and config.get_country_name("BCN", "PL") == "Hiszpania"
assert config.get_country_name("KRK", "EN") == "Poland" and config.get_country_name("KRK", "PL") == "Polska"
assert config.normalize_iata_code("Hurghada, Egypt (HRG)") == "HRG"
assert config.normalize_iata_code("Hurghada, Egipt (HRG)") == "HRG"
assert config.normalize_iata_list(["Hurghada, Egypt (HRG)", "Rome Fiumicino, Italy (FCO)"]) == ["HRG", "FCO"]
print("  Airport country mapping (100% coverage EN/PL, Egypt/Italy/Spain/Poland) & normalize_iata_code OK")

# ===== 7. Kiwi MCP response parser =====
print("\n=== 7. Kiwi MCP Response Parser ===")
mock_kiwi_response = {
    "result": {
        "content": [
            {
                "type": "text",
                "text": json.dumps({
                    "query": "KRK->BGY",
                    "currency": "EUR",
                    "passengers": {"adults": 1},
                    "resultsCount": 2,
                    "itineraries": [
                        {
                            "price": 74.0,
                            "priceFormatted": "74 EUR",
                            "bookingUrl": "https://kiwi.com/book/test1",
                            "totalDurationSeconds": 7200,
                            "outbound": {
                                "route": ["KRK", "BGY"],
                                "departureTime": "2027-01-01T05:50:00",
                                "arrivalTime": "2027-01-01T07:40:00",
                                "stops": 0,
                                "segments": [
                                    {
                                        "from": "KRK", "to": "BGY",
                                        "fromCity": "Krakow", "toCity": "Milan",
                                        "carrierName": "Ryanair", "flightNumber": "FR889",
                                        "carrier": "FR",
                                    }
                                ]
                            },
                            "inbound": {
                                "route": ["BGY", "KRK"],
                                "departureTime": "2027-01-08T10:30:00",
                                "arrivalTime": "2027-01-08T12:20:00",
                                "stops": 0,
                                "segments": [
                                    {
                                        "from": "BGY", "to": "KRK",
                                        "carrierName": "Ryanair", "flightNumber": "FR888",
                                        "carrier": "FR",
                                    }
                                ]
                            }
                        },
                        {
                            "price": 98.0,
                            "priceFormatted": "98 EUR",
                            "bookingUrl": "https://kiwi.com/book/test2",
                            "totalDurationSeconds": 9000,
                            "outbound": {
                                "route": ["KRK", "MXP"],
                                "departureTime": "2027-01-02T14:00:00",
                                "arrivalTime": "2027-01-02T16:05:00",
                                "stops": 0,
                                "segments": [
                                    {
                                        "from": "KRK", "to": "MXP",
                                        "carrierName": "Wizz Air", "flightNumber": "W6100",
                                        "carrier": "W6",
                                    }
                                ]
                            },
                            "inbound": {
                                "route": ["MXP", "KRK"],
                                "departureTime": "2027-01-10T08:00:00",
                                "arrivalTime": "2027-01-10T10:00:00",
                                "stops": 0,
                                "segments": [
                                    {
                                        "from": "MXP", "to": "KRK",
                                        "carrierName": "Wizz Air", "flightNumber": "W6101",
                                        "carrier": "W6",
                                    }
                                ]
                            }
                        }
                    ],
                    "searchTimeMs": 1234,
                })
            }
        ]
    }
}

parsed_kiwi = providers.kiwi_mcp.parse_kiwi_response(mock_kiwi_response, "KRK", "BGY")
print(f"  Parsed {len(parsed_kiwi)} itineraries")
assert len(parsed_kiwi) == 2

k1 = parsed_kiwi[0]
assert k1["orig_airport"] == "KRK"
assert k1["dest_airport"] == "BGY"
assert k1["price_eur"] == 74.0
assert k1["outbound_airline"] == "Ryanair"
assert k1["outbound_flight_no"] == "FR889"
assert k1["return_orig_airport"] == "BGY"
assert k1["return_dest_airport"] == "KRK"
assert k1["nights"] == 7
assert k1["booking_url"] == "https://kiwi.com/book/test1"
assert k1["is_mock"] is False
print(f"  Itinerary 1: {k1['orig_airport']}->{k1['dest_airport']} {k1['price_eur']}EUR {k1['outbound_airline']} {k1['nights']}n")

k2 = parsed_kiwi[1]
assert k2["orig_airport"] == "KRK"
assert k2["dest_airport"] == "MXP"
assert k2["dest_metro_group"] == "MILAN"
assert k2["nights"] == 8
print(f"  Itinerary 2: {k2['orig_airport']}->{k2['dest_airport']} {k2['price_eur']}EUR metro={k2['dest_metro_group']} {k2['nights']}n")
print("  Kiwi MCP parser OK")

# ===== 8. Date range + weekday helpers =====
print("\n=== 8. Date Range & Weekday Helpers ===")
from datetime import datetime as dt

WEEKDAY_MAP_TEST = {0: "Pn", 1: "Wt", 2: "Śr", 3: "Cz", 4: "Pt", 5: "Sb", 6: "Nd"}

def gen_dates(date_from, date_to, allowed_wd):
    dates = []
    current = date_from
    while current <= date_to:
        if WEEKDAY_MAP_TEST[current.weekday()] in allowed_wd:
            dates.append(current.strftime("%Y-%m-%d"))
        current += timedelta(days=1)
    return dates

d_from = dt(2027, 3, 15)  # Monday
d_to = dt(2027, 3, 21)    # Sunday
fri_sun = gen_dates(d_from, d_to, ["Pt", "Nd"])
print(f"  Dates Pt+Nd in Mar 15-21: {fri_sun}")
assert len(fri_sun) == 2
assert "2027-03-19" in fri_sun  # Friday
assert "2027-03-21" in fri_sun  # Sunday

all_days = gen_dates(d_from, d_to, list(WEEKDAY_MAP_TEST.values()))
assert len(all_days) == 7
print(f"  All days in week: {len(all_days)}")
print("  Date range tests OK")

# ===== 9. Airport Chunking =====
print("\n=== 9. Airport Chunking ===")
airports_11 = ["BGY", "MXP", "LIN", "VCE", "TSF", "BLQ", "TRN", "VRN", "GOA", "TRS", "RMI"]
chunks = providers.serpapi_client.chunk_airports(airports_11, 6)
print(f"  {len(airports_11)} airports -> {len(chunks)} chunks: {[len(c) for c in chunks]}")
assert len(chunks) == 2
assert len(chunks[0]) == 6
assert len(chunks[1]) == 5
print("  Chunking OK")

# ===== 10. Kiwi Cache Preservation =====
print("\n=== 10. Kiwi Cache Preservation ===")
conn_test = engine.db.get_connection()
kiwi_params = {"flyFrom": "KRK", "flyTo": "BGY", "date_from": "2027-01-01"}
engine.db.store_flights(conn_test, "kiwi_mcp", kiwi_params, parsed_kiwi, is_mock=False)
kiwi_qh = engine.db.compute_query_hash("kiwi_mcp", kiwi_params)
kiwi_cached = engine.db.get_cached_flights(conn_test, kiwi_qh)
assert len(kiwi_cached) == len(parsed_kiwi)
kc1 = kiwi_cached[0]
assert kc1["return_date"] == "2027-01-08", f"Expected '2027-01-08', got {kc1.get('return_date')}"
assert kc1["return_airline"] == "Ryanair", f"Expected 'Ryanair', got {kc1.get('return_airline')}"
assert kc1["nights"] == 7, f"Expected 7, got {kc1.get('nights')}"
assert kc1["booking_url"] == "https://kiwi.com/book/test1", f"Expected url, got {kc1.get('booking_url')}"
conn_test.close()
print("  Kiwi cache preservation OK")

# ===== 11. Unified Schedule Filters & Numeric Price Formatting =====
print("\n=== 11. Unified Schedule Filters & Numeric Price Formatting ===")

mock_kiwi_bounds = providers.mock_provider.generate_mock_kiwi_flights(
    origin_airport="KRK",
    dest_airport="BGY",
    date_from="2027-03-15",
    date_to="2027-03-17",
    return_from="2027-03-18",
    return_to="2027-03-25",
    nights_in_dst_from=3,
    nights_in_dst_to=6,
)
assert len(mock_kiwi_bounds) > 0, "Expected at least 1 mock flight generated"
for f in mock_kiwi_bounds:
    assert 3 <= f["nights"] <= 6, f"Expected 3 <= nights <= 6, got {f['nights']}"
    assert "2027-03-18" <= f["return_date"] <= "2027-03-25", f"Return date {f['return_date']} outside bounds"
print("  Mock Kiwi return date and nights bounds OK")

conn_match = engine.db.get_connection()
matched_sched = engine.matcher.match_roundtrips(
    conn_match,
    origin_airports=["KRK", "KTW"],
    min_nights=5,
    max_nights=10,
    allow_different_return_airport=True,
    out_date_from="2027-03-15",
    out_date_to="2027-03-16",
    ret_date_from="2027-03-20",
    ret_date_to="2027-03-22",
    out_weekdays=["Pn", "Wt"],
    ret_weekdays=["Sb", "Nd", "Pn"],
)
assert len(matched_sched) > 0, "Expected matched roundtrips with schedule filters"
for m in matched_sched:
    assert "2027-03-15" <= m["out_date"] <= "2027-03-16"
    assert "2027-03-20" <= m["ret_date"] <= "2027-03-22"
    out_wd = engine.matcher.WEEKDAY_MAP[datetime.strptime(m["out_date"], "%Y-%m-%d").weekday()]
    ret_wd = engine.matcher.WEEKDAY_MAP[datetime.strptime(m["ret_date"], "%Y-%m-%d").weekday()]
    assert out_wd in ["Pn", "Wt"]
    assert ret_wd in ["Sb", "Nd", "Pn"]
conn_match.close()
print("  Matcher schedule date & weekday filters OK")

test_prices = [100.0, 39.0, 56.0]
assert all(isinstance(p, float) for p in test_prices)
sorted_prices = sorted(test_prices)
assert sorted_prices == [39.0, 56.0, 100.0], f"Expected numeric sort [39.0, 56.0, 100.0], got {sorted_prices}"
assert 39.0 < 56.0 < 100.0
str_sorted = sorted([str(p) for p in test_prices])
assert str_sorted[0] == "100.0", "String sorting puts '100.0' first"
print("  Numeric price sorting (39.0 < 56.0 < 100.0) OK")

# ===== 12. Set-Inclusion & Range Coverage Cache Optimization =====
print("\n=== 12. Set-Inclusion & Range Coverage Cache Optimization ===")
conn_12 = engine.db.get_connection()
test_p = {"flyFrom": "KRK", "flyTo": "BGY", "date_from": "2027-02-05", "date_to": "2027-02-07", "nmin": 2, "nmax": 7}
test_flights = [{"provider": "mock", "direction": "roundtrip", "orig_airport": "KRK", "dest_airport": "BGY",
                 "orig_metro_group": "KRK", "dest_metro_group": "MILAN", "flight_date": "2027-02-05",
                 "price_eur": 50.0, "currency": "EUR", "stops": 0, "is_mock": True}]
engine.db.store_flights(conn_12, "mock", test_p, test_flights, is_mock=True)

# Subset test
res_sub = engine.db.compute_uncovered_kiwi_range(conn_12, "KRK", "BGY", "2027-02-05", "2027-02-06", 2, 7, ttl_hours=24, is_mock=True)
assert res_sub is None, f"Expected None for covered subset, got {res_sub}"
print("  Subset inclusion (0 calls): OK")

# Partially uncovered test
res_partial = engine.db.compute_uncovered_kiwi_range(conn_12, "KRK", "BGY", "2027-02-05", "2027-02-08", 2, 7, ttl_hours=24, is_mock=True)
assert res_partial == ("2027-02-08", "2027-02-08"), f"Expected ('2027-02-08', '2027-02-08'), got {res_partial}"
print("  Partial range coverage calculation: OK")

# query_flights_by_criteria test
queried = engine.db.query_flights_by_criteria(conn_12, origins=["KRK"], dests=["BGY"], date_from="2027-02-05", date_to="2027-02-05", is_mock=True)
assert len(queried) > 0, "Expected at least 1 flight from query_flights_by_criteria"
assert queried[0]["orig_airport"] == "KRK"
assert queried[0]["dest_airport"] == "BGY"
print("  query_flights_by_criteria lookup: OK")
conn_12.close()

# ===== 13. Exact Matcher dest_airports, EN/PL Weekdays & Static Verification =====
print("\n=== 13. Exact Matcher dest_airports, EN/PL Weekdays & Static Verification ===")
conn_13 = engine.db.get_connection()

matched_bgy = engine.matcher.match_roundtrips(
    conn_13,
    origin_airports=["KRK", "KTW"],
    dest_airports=["BGY"],
    min_nights=5,
    max_nights=10,
    allow_different_return_airport=True,
    is_mock=True,
)
assert len(matched_bgy) > 0, "Expected at least 1 round-trip to BGY"
assert all(m["out_dest"] == "BGY" for m in matched_bgy), f"All destinations must be BGY, got: {[m['out_dest'] for m in matched_bgy]}"
print(f"  dest_airports=['BGY'] filter (0 non-BGY): OK ({len(matched_bgy)} combinations)")

# EN weekdays matching
matched_en = engine.matcher.match_roundtrips(
    conn_13,
    origin_airports=["KRK", "KTW"],
    dest_airports=["BGY"],
    min_nights=5,
    max_nights=10,
    allow_different_return_airport=True,
    out_weekdays=["Mon", "Tue"],
    is_mock=True,
)
assert len(matched_en) > 0, "Expected matched roundtrips with EN weekdays"
for m in matched_en:
    wd = datetime.strptime(m["out_date"], "%Y-%m-%d").weekday()
    assert wd in [0, 1], f"Expected Monday (0) or Tuesday (1), got weekday {wd} for {m['out_date']}"

# PL weekdays matching
matched_pl = engine.matcher.match_roundtrips(
    conn_13,
    origin_airports=["KRK", "KTW"],
    dest_airports=["BGY"],
    min_nights=5,
    max_nights=10,
    allow_different_return_airport=True,
    out_weekdays=["Pn", "Wt"],
    is_mock=True,
)
assert len(matched_pl) > 0, "Expected matched roundtrips with PL weekdays"
assert len(matched_pl) == len(matched_en), f"PL ({len(matched_pl)}) and EN ({len(matched_en)}) weekday filters should return identical results"
print(f"  EN/PL Weekday matching (Mon/Tue == Pn/Wt): OK ({len(matched_en)} items)")
conn_13.close()

# Static verification of app.py
with open("app.py", encoding="utf-8") as f:
    app_content = f.read()

import ast
ast.parse(app_content, filename="app.py")
print("  ast.parse(app.py) syntax check: OK")

import re
widget_kind_calls = re.findall(r'st\.\w+\([^)]*kind\s*=', app_content)
assert len(widget_kind_calls) == 0, f"Found kind= in Streamlit widget calls: {widget_kind_calls}"
print("  Zero kind= in Streamlit widget calls: OK")

assert '"Book":' not in app_content and "'Book':" not in app_content, "Found 'Book' column in config in app.py"
print("  Zero 'Book' column in table configs: OK")

assert "use_container_width" not in app_content, "Found deprecated 'use_container_width' in app.py"
print("  Zero deprecated 'use_container_width' in app.py: OK")

# ✈️ is intentionally used in the main FlightMatcher header
forbidden_emojis = ["🔒", "🟡", "🟢", "⚙️", "🗑️", "🔑", "🌍", "🛫", "🎯", "📊", "🚫", "✅", "⚠️", "❌", "📦", "🔥", "🔗", "🗂️", "🧪"]
for em in forbidden_emojis:
    assert em not in app_content, f"Forbidden emoji '{em}' found in app.py"
print("  Zero forbidden emojis in app.py: OK")

# Rebranding guard: zero legacy references, FlightMatcher present in app.py & README.md
legacy_brand = "az" + "air"
assert legacy_brand not in app_content.lower(), "Legacy brand string found in app.py"
assert "FlightMatcher" in app_content, "'FlightMatcher' missing in app.py"
with open("README.md", encoding="utf-8") as f:
    readme_content = f.read()
assert legacy_brand not in readme_content.lower(), "Legacy brand string found in README.md"
assert "FlightMatcher" in readme_content, "'FlightMatcher' missing in README.md"
print("  Rebranding static guard (FlightMatcher in app.py & README.md, zero legacy refs): OK")

# Clean carrier name extraction unit test (extracted directly from app.py AST)
_app_tree = ast.parse(app_content, filename="app.py")
_clean_fn_node = next(
    (n for n in _app_tree.body if isinstance(n, ast.FunctionDef) and n.name == "_extract_clean_carrier_name"),
    None,
)
assert _clean_fn_node is not None, "_extract_clean_carrier_name not found in app.py"
_fn_ns = {"re": re}
exec(compile(ast.Module(body=[_clean_fn_node], type_ignores=[]), "app.py", "exec"), _fn_ns)
_extract_clean_carrier_name = _fn_ns["_extract_clean_carrier_name"]

assert _extract_clean_carrier_name("Ryanair FR 1234") == "Ryanair"
assert _extract_clean_carrier_name("Ryanair FR889") == "Ryanair"
assert _extract_clean_carrier_name("[MOCK] Wizz Air MOCK-W61001") == "Wizz Air"
assert _extract_clean_carrier_name("[MOCK] Ryanair MOCK-FR1001") == "Ryanair"
assert _extract_clean_carrier_name("Lufthansa LH 123") == "Lufthansa"
assert _extract_clean_carrier_name("Austrian OS 111") == "Austrian"
assert _extract_clean_carrier_name("easyJet U2 4567") == "easyJet"
assert _extract_clean_carrier_name("Wizz Air") == "Wizz Air"
assert _extract_clean_carrier_name("LOT 12") == "LOT"
assert _extract_clean_carrier_name("Jet2") == "Jet2"
assert _extract_clean_carrier_name("Jet2 LS 123") == "Jet2"
print("  _extract_clean_carrier_name unit tests (Ryanair, Wizz Air, Lufthansa, Austrian, easyJet, LOT, Jet2): OK")

# ===== 14. Deep Bug Hunt & Edge-Case Audit Regressions =====
print("\n=== 14. Deep Bug Hunt & Edge-Case Audit Regressions ===")

# 14.1 ASCII IATA & EN/PL reverse city normalization
assert config.normalize_iata_code("Krakow") == "KRK"
assert config.normalize_iata_code("Rome Fiumicino") == "FCO"
assert config.normalize_iata_code("Kos") == "KGS"
assert config.normalize_iata_list(["ŁÓD", "ŚRÓ", "Krakow", "Kos", "FCO"]) == ["KRK", "KGS", "FCO"]
for _c_code, _c_pl in config.AIRPORT_CITY_NAMES.items():
    _c_en = config.CITY_PL_TO_EN.get(_c_pl, _c_pl)
    assert not any(ch in _c_en for ch in "ąćęłńóśźżĄĆĘŁŃÓŚŹŻ"), f"Polish diacritic left in EN city: {_c_en}"
print("  14.1 ASCII IATA & EN/PL city reverse lookup ('Krakow'->'KRK', 'Kos'->'KGS', non-ASCII rejected): OK")

# 14.2 SQLite raw_json merge priority, NULL raw_json RT cleanup & negative-cache backfill
_orig_db_14 = engine.db.DB_PATH
engine.db.DB_PATH = os.path.join(_test_tmp_dir, "test_suite14.db")
try:
    conn_14 = engine.db.get_connection()
    # LIVE roundtrip row with NULL raw_json must be purged by cleanup_corrupted_flights
    conn_14.execute(
        """INSERT INTO flights (
            provider, direction, orig_airport, dest_airport,
            orig_metro_group, dest_metro_group, flight_date,
            departure_time, arrival_time, airline, flight_no,
            price_eur, currency, stops, query_hash, fetched_at, is_mock, raw_json
        ) VALUES ('serpapi_gf', 'roundtrip', 'KRK', 'BGY', 'KRK', 'MILAN', '2027-06-10',
                  '08:00', '10:00', 'Ryanair', 'FR1', 59.0, 'EUR', 0, 'qh_null_rt', '2027-06-01T10:00:00+00:00', 0, NULL)"""
    )
    conn_14.commit()
    assert engine.db.cleanup_corrupted_flights(conn_14) == 1, "LIVE roundtrip with NULL raw_json must be cleaned up"

    # store_flights auto-populates missing metro groups & get_cached_flights keeps SQLite columns authoritative
    engine.db.store_flights(
        conn_14,
        "serpapi_gf",
        {"test": "merge_priority"},
        [{
            "orig_airport": "KRK",
            "dest_airport": "FCO",
            "flight_date": "2027-06-12",
            "departure_time": "07:15",
            "airline": "Ryanair",
            "flight_no": "FR 99",
            "price_eur": 42.0,
            "is_mock": True,  # stale flag in input dict while store_flights is called with is_mock=False
            "raw_json": None,
        }],
        is_mock=False,
    )
    qh_mp = engine.db.compute_query_hash("serpapi_gf", {"test": "merge_priority"})
    mp_rows = engine.db.get_cached_flights(conn_14, qh_mp)
    assert len(mp_rows) == 1
    assert mp_rows[0]["is_mock"] == 0, f"SQLite is_mock=0 must not be overwritten by raw_json, got {mp_rows[0]['is_mock']}"
    assert mp_rows[0]["dest_metro_group"] == "ROME", f"Expected auto-resolved ROME metro, got {mp_rows[0]['dest_metro_group']}"
    assert mp_rows[0]["raw_json"] is not None, "SQLite raw_json string must not be overwritten with None"

    # Negative-cached SerpApi One-Way queries (0 flights) backfill cleanly without scrambling origins/dests
    conn_14.execute("DELETE FROM query_cache")
    conn_14.execute("DELETE FROM flights")
    conn_14.execute("DELETE FROM saved_searches")
    conn_14.commit()

    # Seed 25 newer history entries for 'exact' first, then backfill an older session -> newer entries must NOT be evicted!
    for i in range(25):
        engine.db.save_search_profile(
            conn_14,
            "exact",
            {"origins": ["KRK"], "dests": ["BCN"], "dep_from": f"2027-10-{i+1:02d}", "dep_to": f"2027-10-{i+1:02d}", "nmin": 3, "nmax": 5},
            is_favorite=False,
            timestamp_override=f"2027-05-{i+1:02d}T12:00:00+00:00",
        )
    # Insert 2 negative-cached LIVE SerpApi queries (outbound KRK->FCO and inbound FCO->KRK) from an OLDER date (2027-01-05)
    conn_14.executemany(
        "INSERT INTO query_cache (query_hash, provider, params_json, result_count, fetched_at, is_mock) VALUES (?, 'serpapi_gf', ?, 0, '2027-01-05T09:00:00+00:00', 0)",
        [
            ("qh_neg_out", json.dumps({"departure_id": "KRK", "arrival_id": "FCO", "outbound_date": "2027-09-10", "type": 2})),
            ("qh_neg_in", json.dumps({"departure_id": "FCO", "arrival_id": "KRK", "outbound_date": "2027-09-15", "type": 2})),
        ],
    )
    conn_14.commit()
    engine.db.backfill_saved_searches_from_cache(conn_14)
    saved_exact_25 = engine.db.get_saved_searches(conn_14, tab_target="exact")
    assert len(saved_exact_25) == 25
    assert all(r["last_used_at"].startswith("2027-05-") for r in saved_exact_25), "Older backfilled entry must not evict newer user history!"

    # Now test negative-cache direction resolution on a clean saved_searches table
    conn_14.execute("DELETE FROM saved_searches")
    conn_14.commit()
    assert engine.db.backfill_saved_searches_from_cache(conn_14) == 1
    bf_neg = engine.db.get_saved_searches(conn_14, tab_target="exact")[0]["params"]
    assert bf_neg["origins"] == ["KRK"], f"Expected origins ['KRK'], got {bf_neg['origins']}"
    assert bf_neg["dests"] == ["FCO"], f"Expected dests ['FCO'], got {bf_neg['dests']}"
    assert bf_neg["dep_from"] == "2027-09-10" and bf_neg["ret_from"] == "2027-09-15"
    print("  14.2 SQLite merge priority, NULL raw_json RT cleanup & negative-cache backfill: OK")

    # 14.3 Matcher isolation (LIVE vs MOCK when is_mock=None), empty weekdays=[], formatted IATA & pre-LIMIT weekday SQL
    conn_14.execute("DELETE FROM flights")
    conn_14.commit()
    engine.db.store_flights(
        conn_14, "serpapi_gf", {"m": "live_out"},
        [{"orig_airport": "KRK", "dest_airport": "BGY", "flight_date": "2027-06-04", "departure_time": "08:00", "airline": "Ryanair", "price_eur": 30.0, "direction": "outbound"}],
        is_mock=False,
    )
    engine.db.store_flights(
        conn_14, "mock", {"m": "mock_in"},
        [{"orig_airport": "BGY", "dest_airport": "KRK", "flight_date": "2027-06-06", "departure_time": "18:00", "airline": "[MOCK] Ryanair", "price_eur": 25.0, "direction": "inbound"}],
        is_mock=True,
    )
    assert engine.matcher.match_roundtrips(conn_14, origin_airports=["KRK"], min_nights=1, max_nights=5, is_mock=None) == [], \
        "LIVE outbound must NEVER join with MOCK inbound when is_mock=None"

    engine.db.store_flights(
        conn_14, "serpapi_gf", {"m": "live_in"},
        [{"orig_airport": "MXP", "dest_airport": "KRK", "flight_date": "2027-06-06", "departure_time": "19:00", "airline": "Wizz Air", "price_eur": 35.0, "direction": "inbound"}],
        is_mock=False,
    )
    assert engine.matcher.match_roundtrips(conn_14, origin_airports=["KRK"], out_weekdays=[]) == [], \
        "Explicit empty out_weekdays=[] must return 0 matches"
    assert engine.matcher.match_roundtrips(conn_14, origin_airports=["KRK"], ret_weekdays=[]) == [], \
        "Explicit empty ret_weekdays=[] must return 0 matches"
    matched_fmt = engine.matcher.match_roundtrips(
        conn_14,
        origin_airports=["Krakow (KRK)"],
        dest_airports=["Milan Bergamo (BGY)"],
        min_nights=1,
        max_nights=5,
        out_weekdays=["Pt"],  # 2027-06-04 is Friday
        ret_weekdays=["Nd"],  # 2027-06-06 is Sunday
        is_mock=False,
    )
    assert len(matched_fmt) == 1 and matched_fmt[0]["total_eur"] == 65.0
    print("  14.3 Matcher LIVE/MOCK isolation, empty weekdays=[], formatted IATA & SQL weekday filter: OK")

    # 14.4 Combined Tab cross-engine deduplication, allow_diff_return, Stops '0+1' & chunk overlap stripping
    import pandas as pd
    _helper_names = {
        "_format_age", "_format_carrier", "_format_kiwi_results",
        "_filter_rows_by_unified_schedule", "_build_serpapi_chunk_pairs",
        "_filter_rt_return_origin", "_build_combined_results_df",
    }
    _comb_ns = {
        "datetime": datetime, "timedelta": timedelta, "timezone": timezone if "timezone" in dir() else __import__("datetime").timezone,
        "pd": pd, "re": re, "db": engine.db, "match_roundtrips": engine.matcher.match_roundtrips,
        "serpapi_client": providers.serpapi_client,
        "normalize_iata_list": config.normalize_iata_list,
        "WEEKDAY_INDEX_MAP": engine.matcher.WEEKDAY_INDEX_MAP,
        "_COMBINED_COLS": [
            "Total EUR", "Out EUR", "Ret EUR", "Outbound", "Out Date", "Out Airline",
            "Return", "Ret Date", "Ret Airline", "Nights", "Stops", "Source", "Age",
        ],
    }
    _sel_nodes = [
        n for n in _app_tree.body
        if isinstance(n, ast.FunctionDef) and n.name in _helper_names
    ]
    exec(compile(ast.Module(body=_sel_nodes, type_ignores=[]), "app.py", "exec"), _comb_ns)

    # Chunk overlap stripping
    assert _comb_ns["_build_serpapi_chunk_pairs"](["KRK"], ["KRK"]) == []
    assert _comb_ns["_build_serpapi_chunk_pairs"](["KRK", "VIE"], ["VIE", "FCO"]) == [(["KRK", "VIE"], ["FCO"])]

    # _format_kiwi_results preserves return_stops in 'Stops' ('0+1')
    df_kw_stops = _comb_ns["_format_kiwi_results"]([
        {
            "orig_airport": "KRK", "dest_airport": "BGY", "outbound_date": "2027-06-04",
            "outbound_dep_time": "08:00", "outbound_airline": "Ryanair", "outbound_flight_no": "FR1",
            "return_orig_airport": "BGY", "return_dest_airport": "KRK", "return_date": "2027-06-06",
            "return_dep_time": "19:00", "return_airline": "Ryanair", "return_flight_no": "FR2",
            "price_eur": 79.0, "stops": 0, "return_stops": 1, "provider": "kiwi_mcp",
        }
    ])
    assert df_kw_stops.iloc[0]["Stops"] == "0+1", f"Expected '0+1', got {df_kw_stops.iloc[0]['Stops']}"
    assert df_kw_stops.iloc[0]["Nights"] == 2

    # Cross-engine deduplication: Kiwi K1 (95 EUR) + Kiwi K2 (60 EUR) + SerpApi Matcher (75 EUR) on exact same schedule -> must pick 60 EUR!
    conn_14.execute("DELETE FROM flights")
    conn_14.commit()
    engine.db.store_flights(
        conn_14, "kiwi_mcp", {"k": 1},
        [
            {
                "provider": "kiwi_mcp", "direction": "roundtrip",
                "orig_airport": "KRK", "dest_airport": "BGY",
                "outbound_date": "2027-06-04", "outbound_dep_time": "08:00",
                "outbound_airline": "Ryanair", "outbound_flight_no": "FR10",
                "return_orig_airport": "BGY", "return_dest_airport": "KRK",
                "return_date": "2027-06-07", "return_dep_time": "18:00",
                "return_airline": "Ryanair", "return_flight_no": "FR11",
                "price_eur": 95.0, "stops": 0, "return_stops": 0, "nights": 3,
            },
            {
                "provider": "kiwi_mcp", "direction": "roundtrip",
                "orig_airport": "KRK", "dest_airport": "BGY",
                "outbound_date": "2027-06-04", "outbound_dep_time": "08:00",
                "outbound_airline": "Ryanair", "outbound_flight_no": "FR10",
                "return_orig_airport": "BGY", "return_dest_airport": "KRK",
                "return_date": "2027-06-07", "return_dep_time": "18:00",
                "return_airline": "Ryanair", "return_flight_no": "FR11",
                "price_eur": 60.0, "stops": 0, "return_stops": 0, "nights": 3,
            },
            # Open-jaw return to KTW (must be excluded when allow_diff_return=False)
            {
                "provider": "kiwi_mcp", "direction": "roundtrip",
                "orig_airport": "KRK", "dest_airport": "BGY",
                "outbound_date": "2027-06-04", "outbound_dep_time": "12:00",
                "outbound_airline": "Wizz Air", "outbound_flight_no": "W61",
                "return_orig_airport": "BGY", "return_dest_airport": "KTW",
                "return_date": "2027-06-07", "return_dep_time": "20:00",
                "return_airline": "Wizz Air", "return_flight_no": "W62",
                "price_eur": 55.0, "stops": 0, "return_stops": 0, "nights": 3,
            },
        ],
        is_mock=False,
    )
    engine.db.store_flights(
        conn_14, "serpapi_gf", {"s": "out"},
        [{"orig_airport": "KRK", "dest_airport": "BGY", "flight_date": "2027-06-04", "departure_time": "08:00", "airline": "Ryanair", "flight_no": "FR 10", "price_eur": 40.0, "direction": "outbound"}],
        is_mock=False,
    )
    engine.db.store_flights(
        conn_14, "serpapi_gf", {"s": "in"},
        [{"orig_airport": "BGY", "dest_airport": "KRK", "flight_date": "2027-06-07", "departure_time": "18:00", "airline": "Ryanair", "flight_no": "FR 11", "price_eur": 35.0, "direction": "inbound"}],
        is_mock=False,
    )

    df_comb_strict = _comb_ns["_build_combined_results_df"](
        conn_14, origins=["KRK", "KTW"], dests=["BGY"],
        dep_from="2027-06-04", dep_to="2027-06-04",
        ret_from="2027-06-07", ret_to="2027-06-07",
        nmin=2, nmax=5, out_weekdays=["Pt"], ret_weekdays=["Pn"],
        allow_diff_return=False, is_mock=False,
    )
    assert len(df_comb_strict) == 1, f"Expected 1 strict combined row, got {len(df_comb_strict)}"
    assert df_comb_strict.iloc[0]["Total EUR"] == 60.0, f"Expected cheapest 60.0 EUR kept, got {df_comb_strict.iloc[0]['Total EUR']}"
    assert df_comb_strict.iloc[0]["Source"] == "Kiwi + SerpApi (best)"

    df_comb_flex = _comb_ns["_build_combined_results_df"](
        conn_14, origins=["KRK", "KTW"], dests=["BGY"],
        dep_from="2027-06-04", dep_to="2027-06-04",
        ret_from="2027-06-07", ret_to="2027-06-07",
        nmin=2, nmax=5, out_weekdays=["Pt"], ret_weekdays=["Pn"],
        allow_diff_return=True, is_mock=False,
    )
    assert len(df_comb_flex) == 2 and df_comb_flex.iloc[0]["Total EUR"] == 55.0
    conn_14.close()
    print("  14.4 Combined cross-engine dedup (60 < 75 < 95 EUR), allow_diff_return, Stops '0+1' & chunk overlap: OK")
finally:
    engine.db.DB_PATH = _orig_db_14

# 14.5 Defensive provider parsing & safety redaction / quota edge cases
assert providers.kiwi_mcp.parse_kiwi_response(None, "KRK", "BGY") == []
assert providers.kiwi_mcp.parse_kiwi_response(
    {"result": {"content": [{"type": "text", "text": json.dumps({"itineraries": [{"price": "N/A"}, {"price": 49, "outbound": None}]})}]}},
    "KRK", "BGY",
) == []
assert providers.serpapi_client.parse_google_flights_response(None, "outbound", "2027-06-01") == []
assert providers.serpapi_client.parse_google_flights_response(
    {"best_flights": None, "other_flights": [{"price": "bad", "flights": [{}]}, {"price": 33, "flights": [{"departure_airport": None, "arrival_airport": None}]}]},
    "outbound", "2027-06-01",
) == []
assert "secret999" not in engine.safety._redact_api_key('{"api_key": "secret999"}')
assert engine.safety.calculate_search_cost(total_queries=2, cached_queries=5, provider="kiwi_mcp").http_queries_needed == 0
print("  14.5 Defensive provider parsers (null/malformed payloads) & safety guards: OK")

# 14.6 Headless Streamlit UI integration (EN<->PL, Region<->Metro shadow state, 3-tab sync, filters & SQL console)
import logging
logging.disable(logging.WARNING)
try:
    from streamlit.testing.v1 import AppTest
    _orig_db_ui = engine.db.DB_PATH
    engine.db.DB_PATH = os.path.join(_test_tmp_dir, "test_ui_apptest.db")
    try:
        at = AppTest.from_file("app.py", default_timeout=30)
        at.run()
        assert not at.exception

        # Sidebar slider survives EN <-> PL language switch & header has zero 1-rerun lag
        at.sidebar.select_slider(key="sidebar_max_http_calls").set_value(8).run()
        at.radio(key="lang_selector_top").set_value("PL").run()
        assert not at.exception
        assert any("Tryb: LIVE API" in s.value for s in at.success)
        assert at.session_state["sidebar_max_http_calls"] == 8
        at.radio(key="lang_selector_top").set_value("EN").run()
        assert not at.exception

        # 3-tab sync + Region -> Metro -> Region unmount/remount persistence
        at.multiselect(key="kb_orig_groups").set_value(["PL_SOUTH"]).run()
        at.multiselect(key="kb_dreg_groups").set_value(["ITALY_NORTH"]).run()
        at.radio(key="kb_dsrc").set_value("Metro").run()
        at.radio(key="kb_dsrc").set_value("Region").run()
        assert not at.exception
        assert at.session_state["kb_dreg_groups"] == ["ITALY_NORTH"]
        assert at.session_state["ec_orig_airports_ms"] == ["KRK", "KTW"]
        assert at.session_state["cb_orig_airports_ms"] == ["KRK", "KTW"]

        # Mock search on Combined + Column Value Extractor + SQL Console preset switch without StreamlitAPIException
        at.multiselect(key="kb_dreg_airports_ms").set_value(["BGY", "FCO"]).run()
        at.toggle(key="mock_toggle_main").set_value(True).run()
        at.button(key="cb_ex").click().run()
        assert not at.exception
        assert len(at.session_state["combined_results"]) > 0

        at.button(key="sql_preset_btn_8").click().run()
        at.multiselect(key="sql_console_col_ext_cols").set_value(["orig_airport"]).run()
        at.button(key="sql_preset_btn_6").click().run()  # switch to query_cache (no orig_airport col)
        assert not at.exception

        # Reset query clears all 3 tabs
        at.button(key="cb_reset_btn").click().run()
        assert not at.exception
        assert at.session_state["kb_orig_airports_ms"] == []
        assert at.session_state["cb_orig_airports_ms"] == []
    finally:
        engine.db.DB_PATH = _orig_db_ui
finally:
    logging.disable(logging.NOTSET)
print("  14.6 Streamlit AppTest UI state (EN<->PL, Region<->Metro GC recovery, 3-tab sync, SQL/filters): OK")

# Cleanup temporary database directory
shutil.rmtree(_test_tmp_dir, ignore_errors=True)

print("\n" + "="*50)
print("ALL TESTS PASSED")
