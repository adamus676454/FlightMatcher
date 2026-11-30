"""
providers/mock_provider.py – FlightMatcher realistic test data generator for MOCK_MODE.

Generates deterministic, clearly-labelled MOCK flights in EUR covering:
  - Milan (BGY/MXP), Rome (FCO/CIA), Sicily East (CTA/CIY),
    Georgia (KUT), Barcelona (BCN/GRO), UK/Nordics, and more.
  - Both outbound and inbound legs (with realistic durations & stops) for matcher testing.

ALL prices are in EUR. Every record is flagged is_mock=True.
"""

from __future__ import annotations

import random
from datetime import datetime, timedelta

from config import get_metro_group


def _mock_flight(
    direction: str,
    orig: str,
    dest: str,
    date: str,
    dep_time: str,
    arr_time: str,
    airline: str,
    flight_no: str,
    price: float,
    stops: int = 0,
    duration_min: int = 150,
) -> dict:
    return {
        "provider": "mock",
        "direction": direction,
        "orig_airport": orig,
        "dest_airport": dest,
        "orig_metro_group": get_metro_group(orig),
        "dest_metro_group": get_metro_group(dest),
        "flight_date": date,
        "departure_time": dep_time,
        "arrival_time": arr_time,
        "airline": f"[MOCK] {airline}",
        "flight_no": f"MOCK-{flight_no}",
        "price_eur": price,
        "currency": "EUR",
        "stops": stops,
        "duration_min": duration_min,
        "booking_token": None,
        "raw_json": None,
        "is_mock": True,
    }


def generate_mock_flights(
    origin_airports: list[str],
    dest_airports: list[str],
    outbound_date: str,
    return_date: str | None = None,
    direction: str = "outbound",
) -> list[dict]:
    """Generate a set of realistic mock flights."""
    flights: list[dict] = []
    rng = random.Random(42)  # deterministic

    mock_airlines = [
        ("Ryanair", "FR"),
        ("Wizz Air", "W6"),
        ("easyJet", "U2"),
        ("Vueling", "VY"),
        ("Transavia", "HV"),
        ("Pegasus", "PC"),
    ]

    dep_times = ["06:15", "07:30", "09:45", "11:20", "14:00", "16:30", "19:10", "21:40"]
    arr_offsets = [120, 135, 150, 165, 180, 210, 240, 300]  # minutes

    counter = 1000

    def _make_legs(dir_label: str, origins: list[str], dests: list[str], date: str):
        nonlocal counter
        result = []
        for orig in origins:
            for dest in dests:
                if orig == dest:
                    continue
                n_flights = rng.randint(1, 3)
                for _ in range(n_flights):
                    airline_name, airline_code = rng.choice(mock_airlines)
                    dep = rng.choice(dep_times)
                    dur = rng.choice(arr_offsets)
                    dep_dt = datetime.strptime(f"{date} {dep}", "%Y-%m-%d %H:%M")
                    arr_dt = dep_dt + timedelta(minutes=dur)
                    price = round(rng.uniform(15.0, 120.0), 2)
                    stops = rng.choices([0, 1], weights=[85, 15])[0]
                    counter += 1
                    result.append(
                        _mock_flight(
                            direction=dir_label,
                            orig=orig,
                            dest=dest,
                            date=date,
                            dep_time=dep,
                            arr_time=arr_dt.strftime("%H:%M"),
                            airline=airline_name,
                            flight_no=f"{airline_code}{counter}",
                            price=price,
                            stops=stops,
                            duration_min=dur,
                        )
                    )
        return result

    if direction == "outbound":
        flights.extend(_make_legs("outbound", origin_airports, dest_airports, outbound_date))
    elif direction == "inbound":
        if return_date is None:
            flights.extend(_make_legs("inbound", origin_airports, dest_airports, outbound_date))
        else:
            flights.extend(_make_legs("inbound", dest_airports, origin_airports, return_date))
    elif direction == "both":
        flights.extend(_make_legs("outbound", origin_airports, dest_airports, outbound_date))
        flights.extend(_make_legs("inbound", dest_airports, origin_airports, return_date or outbound_date))

    return flights


def generate_mock_kiwi_flights(
    origin_airport: str,
    dest_airport: str,
    date_from: str,
    date_to: str,
    return_from: str | None = None,
    return_to: str | None = None,
    nights_in_dst_from: int = 2,
    nights_in_dst_to: int = 14,
) -> list[dict]:
    """Generate mock Kiwi-style round-trip offers respecting date, night, and duration bounds."""
    seed_val = sum(c * (idx + 1) for idx, c in enumerate(f"{origin_airport}{dest_airport}{date_from}".encode()))
    rng = random.Random(seed_val)

    mock_airlines = ["Ryanair", "Wizz Air", "easyJet", "Vueling"]
    results = []

    d_from = datetime.strptime(date_from, "%Y-%m-%d")
    try:
        d_to = datetime.strptime(date_to, "%Y-%m-%d")
    except (ValueError, TypeError):
        d_to = d_from
    if d_to < d_from:
        d_to = d_from

    ret_from_dt = None
    if return_from:
        try:
            ret_from_dt = datetime.strptime(return_from, "%Y-%m-%d")
        except (ValueError, TypeError):
            pass

    ret_to_dt = None
    if return_to:
        try:
            ret_to_dt = datetime.strptime(return_to, "%Y-%m-%d")
        except (ValueError, TypeError):
            pass

    max_out_offset = (d_to - d_from).days
    num_offers = rng.randint(2, 6)

    for i in range(num_offers):
        offset = rng.randint(0, max_out_offset) if max_out_offset > 0 else 0
        out_dt = d_from + timedelta(days=offset)

        min_n = max(0, nights_in_dst_from)
        max_n = max(min_n, nights_in_dst_to)

        if ret_from_dt is not None:
            min_n = max(min_n, (ret_from_dt - out_dt).days)
        if ret_to_dt is not None:
            max_n = min(max_n, (ret_to_dt - out_dt).days)

        if max_n < min_n:
            if nights_in_dst_to >= nights_in_dst_from:
                min_n = max(0, nights_in_dst_from)
                max_n = max(min_n, nights_in_dst_to)
            else:
                max_n = max(0, min_n)

        min_n = max(0, min_n)
        max_n = max(min_n, max_n)
        nights = rng.randint(min_n, max_n)
        ret_dt = out_dt + timedelta(days=nights)

        out_date = out_dt.strftime("%Y-%m-%d")
        ret_date = ret_dt.strftime("%Y-%m-%d")

        price_out = round(rng.uniform(15.0, 80.0), 2)
        price_ret = round(rng.uniform(15.0, 80.0), 2)
        airline = rng.choice(mock_airlines)

        out_stops = rng.choices([0, 1], weights=[80, 20])[0]
        out_dur = rng.randint(100, 260)
        ret_stops = 1 if (out_dur % 7 == 0) else 0
        ret_dur = rng.randint(100, 260)

        out_dep_h = rng.randint(5, 20)
        out_dep_m = rng.choice(["00", "15", "30", "45"])
        out_dep_str = f"{out_dep_h:02d}:{out_dep_m}"
        out_arr_str = (datetime.strptime(f"{out_date} {out_dep_str}", "%Y-%m-%d %H:%M") + timedelta(minutes=out_dur)).strftime("%H:%M")

        ret_dep_h = rng.randint(6, 21)
        ret_dep_m = rng.choice(["00", "15", "30", "45"])
        ret_dep_str = f"{ret_dep_h:02d}:{ret_dep_m}"
        ret_arr_str = (datetime.strptime(f"{ret_date} {ret_dep_str}", "%Y-%m-%d %H:%M") + timedelta(minutes=ret_dur)).strftime("%H:%M")

        results.append({
            "provider": "mock",
            "direction": "roundtrip",
            "orig_airport": origin_airport,
            "dest_airport": dest_airport,
            "orig_metro_group": get_metro_group(origin_airport),
            "dest_metro_group": get_metro_group(dest_airport),
            "flight_date": out_date,
            "outbound_date": out_date,
            "outbound_dep_time": out_dep_str,
            "outbound_arr_time": out_arr_str,
            "outbound_airline": f"[MOCK] {airline}",
            "outbound_flight_no": f"MOCK-{airline[:2].upper()}{1000+i}",
            "return_date": ret_date,
            "return_dep_time": ret_dep_str,
            "return_arr_time": ret_arr_str,
            "return_airline": f"[MOCK] {airline}",
            "return_flight_no": f"MOCK-{airline[:2].upper()}{2000+i}",
            "return_orig_airport": dest_airport,
            "return_dest_airport": origin_airport,
            "price_eur": round(price_out + price_ret, 2),
            "price_outbound_eur": price_out,
            "price_return_eur": price_ret,
            "currency": "EUR",
            "stops": out_stops,
            "return_stops": ret_stops,
            "nights": nights,
            "outbound_duration_min": out_dur,
            "return_duration_min": ret_dur,
            "duration_min": out_dur + ret_dur,
            "booking_token": None,
            "raw_json": None,
            "is_mock": True,
        })

    return sorted(results, key=lambda x: x["price_eur"])
