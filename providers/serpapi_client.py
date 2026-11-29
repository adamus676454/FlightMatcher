"""
providers/serpapi_client.py – FlightMatcher SerpApi REST client for google_flights.

Uses GET https://serpapi.com/search with max_retries=0 and timeout=20.
All HTTP calls go through engine/safety.py circuit breaker.
"""

from __future__ import annotations

from datetime import datetime

from config import CURRENCY, get_metro_group, normalize_iata_code, normalize_iata_list

SERPAPI_BASE_URL = "https://serpapi.com/search"


# ---------------------------------------------------------------------------
# Parameter builders
# ---------------------------------------------------------------------------

def build_google_flights_params(
    departure_id: str,
    arrival_id: str,
    outbound_date: str,
    return_date: str | None = None,
    trip_type: int = 1,  # 1 = round-trip, 2 = one-way
    api_key: str = "",
    adults: int = 1,
    currency: str = CURRENCY,
    hl: str = "pl",
    gl: str = "pl",
    stops: int | None = None,
) -> dict:
    """Build query params dict for SerpApi google_flights engine.

    departure_id/arrival_id accept up to 6 IATA codes comma-separated.
    """
    clean_dep = ",".join(normalize_iata_list(str(departure_id).split(",")))
    clean_arr = ",".join(normalize_iata_list(str(arrival_id).split(",")))
    params = {
        "engine": "google_flights",
        "departure_id": clean_dep,
        "arrival_id": clean_arr,
        "outbound_date": outbound_date,
        "currency": currency,
        "hl": hl,
        "gl": gl,
        "adults": adults,
        "api_key": api_key,
        "type": trip_type,
    }
    if return_date and trip_type == 1:
        params["return_date"] = return_date
    if stops is not None:
        params["stops"] = stops
    return params


# ---------------------------------------------------------------------------
# Chunking helpers
# ---------------------------------------------------------------------------

def chunk_airports(airports: list[str], max_per_chunk: int = 6) -> list[list[str]]:
    """Split a list of airport codes into chunks of max 6 for google_flights."""
    clean = normalize_iata_list(airports)
    return [
        clean[i: i + max_per_chunk]
        for i in range(0, len(clean), max_per_chunk)
    ]


# ---------------------------------------------------------------------------
# Response parsers
# ---------------------------------------------------------------------------

def parse_google_flights_response(
    data: dict,
    direction: str = "outbound",
    query_date: str = "",
    return_date: str = "",
) -> list[dict]:
    """Parse google_flights SerpApi response into normalised flight dicts.

    Parameters
    ----------
    data : dict
        Raw JSON response from SerpApi.
    direction : str
        'outbound', 'inbound', or 'roundtrip'.
    query_date : str
        The outbound_date used in the query (for context).
    return_date : str
        The return_date used in the query (for roundtrip).

    Returns list of flight dicts ready for DB storage.
    """
    if not isinstance(data, dict):
        return []

    flights = []

    # google_flights returns best_flights + other_flights
    all_results = (data.get("best_flights") or []) + (data.get("other_flights") or [])

    for result in all_results:
        if not isinstance(result, dict):
            continue
        legs = [leg for leg in (result.get("flights") or []) if isinstance(leg, dict)]
        if not legs:
            continue

        # Price validation: reject offers with price <= 0, None, or non-numeric
        raw_price = result.get("price")
        if raw_price is None:
            continue
        try:
            price_val = float(raw_price)
        except (ValueError, TypeError):
            continue
        if price_val <= 0:
            continue

        # Extract endpoints
        first_leg = legs[0]
        last_leg = legs[-1]

        dep_apt_obj = first_leg.get("departure_airport") or {}
        arr_apt_obj = last_leg.get("arrival_airport") or {}
        orig = normalize_iata_code(dep_apt_obj.get("id") or "")
        dest = normalize_iata_code(arr_apt_obj.get("id") or "")
        if len(orig) != 3 or len(dest) != 3:
            continue

        # Departure/arrival times
        dep_time_full = str(dep_apt_obj.get("time") or "")
        arr_time_full = str(arr_apt_obj.get("time") or "")

        # Date from departure info
        dep_date = ""
        if dep_time_full and len(dep_time_full) >= 10:
            dep_date = dep_time_full[:10]  # YYYY-MM-DD
        dep_time = dep_time_full[11:16] if len(dep_time_full) >= 16 else ""
        arr_time = arr_time_full[11:16] if len(arr_time_full) >= 16 else ""

        if not dep_date:
            dep_date = query_date
        if not dep_date:
            continue

        # Airline info (first segment)
        airline = str(first_leg.get("airline") or "").strip()
        flight_no = first_leg.get("flight_number")

        # Stops
        stops = len(legs) - 1

        # Duration
        duration_min = result.get("total_duration", 0)

        flight = {
            "provider": "serpapi_gf",
            "direction": direction,
            "orig_airport": orig,
            "dest_airport": dest,
            "orig_metro_group": get_metro_group(orig),
            "dest_metro_group": get_metro_group(dest),
            "flight_date": dep_date,
            "departure_time": dep_time,
            "arrival_time": arr_time,
            "airline": airline,
            "flight_no": str(flight_no).strip() if flight_no else "",
            "price_eur": price_val,
            "currency": "EUR",
            "stops": stops,
            "duration_min": duration_min,
            "booking_token": None,
            "raw_json": None,
            "is_mock": False,
        }

        # For round-trip results, also extract return leg info
        if direction == "roundtrip":
            ret_flights = [rf for rf in (result.get("return_flights") or []) if isinstance(rf, dict)]
            if ret_flights:
                ret_first = ret_flights[0]
                ret_last = ret_flights[-1]
                ret_dep_obj = ret_first.get("departure_airport") or {}
                ret_arr_obj = ret_last.get("arrival_airport") or {}
                flight["return_orig"] = normalize_iata_code(ret_dep_obj.get("id") or "") or dest
                flight["return_dest"] = normalize_iata_code(ret_arr_obj.get("id") or "") or orig
                ret_dep = str(ret_dep_obj.get("time") or "")
                ret_arr = str(ret_arr_obj.get("time") or "")
                flight["return_date"] = ret_dep[:10] if len(ret_dep) >= 10 else ""
                flight["return_dep_time"] = ret_dep[11:16] if len(ret_dep) >= 16 else ""
                flight["return_arr_time"] = ret_arr[11:16] if len(ret_arr) >= 16 else ""
                flight["return_airline"] = str(ret_first.get("airline") or "").strip()
                flight["return_flight_no"] = str(ret_first.get("flight_number", "")).strip() if ret_first.get("flight_number") else ""
                flight["return_stops"] = len(ret_flights) - 1
            else:
                # Default return values based on query
                flight["return_orig"] = dest
                flight["return_dest"] = orig
                flight["return_date"] = return_date
                flight["return_dep_time"] = ""
                flight["return_arr_time"] = ""
                flight["return_airline"] = airline
                flight["return_flight_no"] = ""
                flight["return_stops"] = 0

            # Calculate nights
            ret_d = flight.get("return_date") or return_date
            if not flight.get("return_date") and return_date:
                flight["return_date"] = return_date
            if ret_d and dep_date:
                try:
                    d_out = datetime.strptime(dep_date, "%Y-%m-%d")
                    d_ret = datetime.strptime(ret_d, "%Y-%m-%d")
                    flight["nights"] = (d_ret - d_out).days
                except ValueError:
                    flight["nights"] = None
            else:
                flight["nights"] = None

        flights.append(flight)

    return flights
