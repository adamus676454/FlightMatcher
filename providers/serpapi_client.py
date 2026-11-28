"""
providers/serpapi_client.py – FlightMatcher SerpApi REST client for google_flights.

Uses GET https://serpapi.com/search with max_retries=0 and timeout=20.
All HTTP calls go through engine/safety.py circuit breaker.
"""

from __future__ import annotations

from datetime import datetime

from config import CURRENCY, get_metro_group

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
    params = {
        "engine": "google_flights",
        "departure_id": departure_id,
        "arrival_id": arrival_id,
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
    return [
        airports[i: i + max_per_chunk]
        for i in range(0, len(airports), max_per_chunk)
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
    flights = []

    # google_flights returns best_flights + other_flights
    all_results = data.get("best_flights", []) + data.get("other_flights", [])

    for result in all_results:
        legs = result.get("flights", [])
        if not legs:
            continue

        # Price validation: reject offers with price <= 0 or None
        price = result.get("price")
        if price is None or float(price) <= 0:
            continue

        # Extract endpoints
        first_leg = legs[0]
        last_leg = legs[-1]

        orig = first_leg.get("departure_airport", {}).get("id", "")
        dest = last_leg.get("arrival_airport", {}).get("id", "")

        # Departure/arrival times
        dep_time_full = first_leg.get("departure_airport", {}).get("time", "")
        arr_time_full = last_leg.get("arrival_airport", {}).get("time", "")

        # Date from departure info
        dep_date = ""
        if dep_time_full and len(dep_time_full) >= 10:
            dep_date = dep_time_full[:10]  # YYYY-MM-DD
        dep_time = dep_time_full[11:16] if len(dep_time_full) > 11 else ""
        arr_time = arr_time_full[11:16] if len(arr_time_full) > 11 else ""

        if not dep_date:
            dep_date = query_date

        # Airline info (first segment)
        airline = first_leg.get("airline", "")
        flight_no = first_leg.get("flight_number", "")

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
            "price_eur": float(price),
            "currency": "EUR",
            "stops": stops,
            "duration_min": duration_min,
            "booking_token": None,
            "raw_json": None,
            "is_mock": False,
        }

        # For round-trip results, also extract return leg info
        if direction == "roundtrip":
            ret_flights = result.get("return_flights", [])
            if ret_flights:
                ret_first = ret_flights[0]
                ret_last = ret_flights[-1]
                flight["return_orig"] = ret_first.get("departure_airport", {}).get("id", "")
                flight["return_dest"] = ret_last.get("arrival_airport", {}).get("id", "")
                ret_dep = ret_first.get("departure_airport", {}).get("time", "")
                ret_arr = ret_last.get("arrival_airport", {}).get("time", "")
                flight["return_date"] = ret_dep[:10] if len(ret_dep) >= 10 else ""
                flight["return_dep_time"] = ret_dep[11:16] if len(ret_dep) > 11 else ""
                flight["return_arr_time"] = ret_arr[11:16] if len(ret_arr) > 11 else ""
                flight["return_airline"] = ret_first.get("airline", "")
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
