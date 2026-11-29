"""
engine/db.py – FlightMatcher SQLite cache and flight storage.

Tables:
  - flights:        individual flight legs (one-way segments)
  - query_cache:    hash-based cache tracking per query
  - price_history:  historical price snapshots (preserved on clear_cache)
  - saved_searches: favorite & recent search profiles (preserved on clear_cache)
"""

import hashlib
import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone

from config import (
    DESTINATION_REGIONS,
    ORIGIN_GROUPS,
    get_metro_group,
    normalize_iata_code,
    normalize_iata_list,
)

DB_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "flights.db")


def _ensure_dir():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)


def get_connection() -> sqlite3.Connection:
    """Return a connection to the local SQLite database, creating tables if needed."""
    _ensure_dir()
    conn = sqlite3.connect(DB_PATH, timeout=15.0)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    _create_tables(conn)
    return conn


def _create_tables(conn: sqlite3.Connection):
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS flights (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            provider        TEXT    NOT NULL,           -- 'serpapi_gf' | 'kiwi_mcp' | 'mock'
            direction       TEXT    NOT NULL,           -- 'outbound' | 'inbound' | 'roundtrip'
            orig_airport    TEXT    NOT NULL,
            dest_airport    TEXT    NOT NULL,
            orig_metro_group TEXT   NOT NULL,
            dest_metro_group TEXT   NOT NULL,
            flight_date     TEXT    NOT NULL,           -- ISO date YYYY-MM-DD
            departure_time  TEXT,                        -- HH:MM
            arrival_time    TEXT,                        -- HH:MM
            airline         TEXT,
            flight_no       TEXT,
            price_eur       REAL    NOT NULL,
            currency        TEXT    NOT NULL DEFAULT 'EUR',
            stops           INTEGER NOT NULL DEFAULT 0,
            duration_min    INTEGER,
            booking_token   TEXT,
            raw_json        TEXT,
            query_hash      TEXT    NOT NULL,
            fetched_at      TEXT    NOT NULL,           -- ISO datetime UTC
            is_mock         INTEGER NOT NULL DEFAULT 0
        );

        CREATE INDEX IF NOT EXISTS idx_flights_query_hash ON flights(query_hash);
        CREATE INDEX IF NOT EXISTS idx_flights_direction  ON flights(direction);
        CREATE INDEX IF NOT EXISTS idx_flights_date       ON flights(flight_date);
        CREATE INDEX IF NOT EXISTS idx_flights_metro      ON flights(dest_metro_group, orig_metro_group);

        CREATE TABLE IF NOT EXISTS query_cache (
            query_hash   TEXT    PRIMARY KEY,
            provider     TEXT    NOT NULL,
            params_json  TEXT    NOT NULL,
            result_count INTEGER NOT NULL DEFAULT 0,
            fetched_at   TEXT    NOT NULL,
            is_mock      INTEGER NOT NULL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS price_history (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            provider     TEXT    NOT NULL,
            direction    TEXT    NOT NULL,
            orig_airport TEXT    NOT NULL,
            dest_airport TEXT    NOT NULL,
            flight_date  TEXT    NOT NULL,
            return_date  TEXT,
            airline      TEXT,
            flight_no    TEXT,
            price_eur    REAL    NOT NULL,
            fetched_at   TEXT    NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_price_history_route
            ON price_history(orig_airport, dest_airport, flight_date);

        CREATE TABLE IF NOT EXISTS saved_searches (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            name         TEXT    NOT NULL,
            tab_target   TEXT    NOT NULL,
            is_favorite  INTEGER NOT NULL DEFAULT 0,
            params_json  TEXT    NOT NULL,
            query_sig    TEXT    NOT NULL,
            created_at   TEXT    NOT NULL,
            last_used_at TEXT    NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_saved_searches_tab
            ON saved_searches(tab_target, is_favorite DESC, last_used_at DESC);
    """)
    conn.commit()
    cleanup_corrupted_flights(conn)
    backfill_saved_searches_from_cache(conn)
    deduplicate_saved_search_history(conn)


def cleanup_corrupted_flights(conn: sqlite3.Connection) -> int:
    """Remove incomplete/corrupted rows from flights while preserving valid One-Way legs.

    Removes:
      - Any row missing orig_airport, dest_airport, flight_date, or with price_eur <= 0 / NULL.
      - Any LIVE (is_mock = 0) row missing airline or departure_time.
      - Any LIVE roundtrip row whose non-NULL raw_json lacks a YYYY-MM-DD return_date.
    """
    cur = conn.execute(
        """
        DELETE FROM flights
        WHERE orig_airport IS NULL OR TRIM(orig_airport) = ''
           OR dest_airport IS NULL OR TRIM(dest_airport) = ''
           OR flight_date IS NULL OR TRIM(flight_date) = ''
           OR price_eur IS NULL OR price_eur <= 0
           OR (
               is_mock = 0
               AND (
                   TRIM(IFNULL(airline, '')) = ''
                   OR TRIM(IFNULL(departure_time, '')) = ''
               )
           )
           OR (
               is_mock = 0
               AND direction = 'roundtrip'
               AND (
                   raw_json IS NULL
                   OR (
                       raw_json NOT LIKE '%"return_date": "%-%-%"%'
                       AND raw_json NOT LIKE '%"return_date":"%-%-%"%'
                   )
               )
           )
        """
    )
    deleted = cur.rowcount if cur.rowcount is not None and cur.rowcount >= 0 else 0
    conn.commit()
    return deleted


# ---------------------------------------------------------------------------
# Cache key generation
# ---------------------------------------------------------------------------
ADAPTER_VERSION = "v1"


def compute_query_hash(provider: str, params: dict) -> str:
    """Deterministic hash from provider name + sorted params + currency + adapter version."""
    canonical = json.dumps(
        {"provider": provider, "params": params, "currency": "EUR", "adapter": ADAPTER_VERSION},
        sort_keys=True,
        ensure_ascii=True,
    )
    return hashlib.sha256(canonical.encode()).hexdigest()[:16]


# ---------------------------------------------------------------------------
# Cache lookup
# ---------------------------------------------------------------------------
def is_cache_valid(conn: sqlite3.Connection, query_hash: str, ttl_hours: int = 24) -> bool:
    """Check if a cached result exists and is younger than *ttl_hours*."""
    row = conn.execute(
        "SELECT fetched_at FROM query_cache WHERE query_hash = ?",
        (query_hash,),
    ).fetchone()
    if row is None:
        return False
    fetched_at = datetime.fromisoformat(row[0])
    if fetched_at.tzinfo is None:
        fetched_at = fetched_at.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - fetched_at < timedelta(hours=ttl_hours)


def is_serpapi_query_covered(
    conn: sqlite3.Connection,
    dep_airports: list[str] | str,
    arr_airports: list[str] | str,
    outbound_date: str,
    trip_type: int = 2,
    return_date: str | None = None,
    ttl_hours: int = 24,
    is_mock: bool = False,
    provider: str | None = None,
) -> bool:
    """Return True if valid cache entries cover dep_airports -> arr_airports on outbound_date.

    Supports both exact query_hash hits and superset/subset inclusion:
    if a valid (within ttl_hours) query_cache entry (or union of entries) for the same
    provider, is_mock, type, outbound_date (and return_date for type=1) covers every
    requested (origin, destination) pair (i.e. req_dep ⊆ cached_dep and req_arr ⊆ cached_arr),
    returns True (0 HTTP calls needed).
    """
    dep_list = normalize_iata_list(dep_airports.split(",") if isinstance(dep_airports, str) else list(dep_airports))
    arr_list = normalize_iata_list(arr_airports.split(",") if isinstance(arr_airports, str) else list(arr_airports))
    if not dep_list or not arr_list or not outbound_date:
        return False

    eff_provider = provider or ("mock" if is_mock else "serpapi_gf")
    eff_mock_int = 1 if is_mock else 0

    # Fast-path: exact hash match
    exact_params: dict = {
        "departure_id": ",".join(dep_list),
        "arrival_id": ",".join(arr_list),
        "outbound_date": outbound_date,
        "type": int(trip_type),
    }
    if int(trip_type) == 1 and return_date:
        exact_params["return_date"] = return_date
    if is_cache_valid(conn, compute_query_hash(eff_provider, exact_params), ttl_hours):
        return True

    req_dep = set(dep_list)
    req_arr = set(arr_list)
    req_pairs = {(o, d) for o in req_dep for d in req_arr if o != d}
    if not req_pairs:
        return True

    covered_pairs: set[tuple[str, str]] = set()
    now_utc = datetime.now(timezone.utc)
    cur = conn.execute(
        "SELECT params_json, fetched_at FROM query_cache WHERE provider = ? AND is_mock = ?",
        (eff_provider, eff_mock_int),
    )
    for params_str, fetched_str in cur.fetchall():
        try:
            fetched_dt = datetime.fromisoformat(fetched_str)
            if fetched_dt.tzinfo is None:
                fetched_dt = fetched_dt.replace(tzinfo=timezone.utc)
            if now_utc - fetched_dt >= timedelta(hours=ttl_hours):
                continue
            p = json.loads(params_str)
            if not isinstance(p, dict):
                continue
            if int(p.get("type", -1)) != int(trip_type):
                continue
            if str(p.get("outbound_date", "")) != str(outbound_date):
                continue
            if int(trip_type) == 1 and str(p.get("return_date", "")) != str(return_date or ""):
                continue

            c_dep_raw = p.get("departure_id")
            c_arr_raw = p.get("arrival_id")
            if not c_dep_raw or not c_arr_raw:
                continue
            c_dep = set(normalize_iata_list(c_dep_raw.split(",") if isinstance(c_dep_raw, str) else list(c_dep_raw)))
            c_arr = set(normalize_iata_list(c_arr_raw.split(",") if isinstance(c_arr_raw, str) else list(c_arr_raw)))

            if req_dep.issubset(c_dep) and req_arr.issubset(c_arr):
                return True
            for o in (c_dep & req_dep):
                for d in (c_arr & req_arr):
                    if o != d:
                        covered_pairs.add((o, d))
            if req_pairs.issubset(covered_pairs):
                return True
        except Exception:
            continue
    return False


def _merge_row_with_raw_json(row_dict: dict) -> dict:
    """Unpack extra fields from raw_json without clobbering authoritative SQLite columns."""
    raw_val = row_dict.get("raw_json")
    merged: dict = {}
    if raw_val:
        try:
            extra = json.loads(raw_val)
            if isinstance(extra, dict):
                merged.update(extra)
        except Exception:
            pass
    for col_k, col_v in row_dict.items():
        if col_v is not None or col_k not in merged:
            merged[col_k] = col_v
    if not merged.get("orig_metro_group") and merged.get("orig_airport"):
        merged["orig_metro_group"] = get_metro_group(merged["orig_airport"])
    if not merged.get("dest_metro_group") and merged.get("dest_airport"):
        merged["dest_metro_group"] = get_metro_group(merged["dest_airport"])
    return merged


def get_cached_flights(conn: sqlite3.Connection, query_hash: str) -> list[dict]:
    """Return cached flight rows as dicts (may be empty list)."""
    cur = conn.execute(
        "SELECT * FROM flights WHERE query_hash = ?",
        (query_hash,),
    )
    columns = [desc[0] for desc in cur.description]
    return [_merge_row_with_raw_json(dict(zip(columns, row))) for row in cur.fetchall()]


# ---------------------------------------------------------------------------
# Storing results
# ---------------------------------------------------------------------------
def store_flights(
    conn: sqlite3.Connection,
    provider: str,
    params: dict,
    flights: list[dict],
    is_mock: bool = False,
):
    """Persist a list of flight dicts and update the query_cache entry.

    Successful API calls that returned 0 flights (flights=[]) ARE cached in
    query_cache (result_count=0) so the same empty day is not re-fetched.
    Network/protocol errors raise exceptions and never reach this function.
    """
    query_hash = compute_query_hash(provider, params)
    now_utc = datetime.now(timezone.utc).isoformat()

    # Delete old data for this hash before inserting fresh
    conn.execute("DELETE FROM flights WHERE query_hash = ?", (query_hash,))
    conn.execute("DELETE FROM query_cache WHERE query_hash = ?", (query_hash,))

    valid_flights: list[tuple[dict, str, str, str, float, str]] = []
    for f in flights:
        orig_code = normalize_iata_code(f.get("orig_airport", ""))
        dest_code = normalize_iata_code(f.get("dest_airport", ""))
        f_date = str(f.get("flight_date") or f.get("outbound_date") or "").strip()[:10]
        try:
            price_val = float(f["price_eur"])
        except (KeyError, ValueError, TypeError):
            continue
        if not orig_code or not dest_code or not f_date or price_val <= 0:
            continue

        raw_val = f.get("raw_json")
        if raw_val is None:
            raw_json_str = json.dumps(f)
        elif isinstance(raw_val, str):
            raw_json_str = raw_val
        else:
            raw_json_str = json.dumps(raw_val)

        orig_metro = f.get("orig_metro_group") or get_metro_group(orig_code)
        dest_metro = f.get("dest_metro_group") or get_metro_group(dest_code)

        conn.execute(
            """INSERT INTO flights (
                provider, direction, orig_airport, dest_airport,
                orig_metro_group, dest_metro_group,
                flight_date, departure_time, arrival_time,
                airline, flight_no, price_eur, currency,
                stops, duration_min, booking_token, raw_json,
                query_hash, fetched_at, is_mock
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                f.get("provider", provider),
                f.get("direction", "outbound"),
                orig_code,
                dest_code,
                orig_metro,
                dest_metro,
                f_date,
                f.get("departure_time") or f.get("outbound_dep_time"),
                f.get("arrival_time") or f.get("outbound_arr_time"),
                f.get("airline") or f.get("outbound_airline"),
                f.get("flight_no") or f.get("outbound_flight_no"),
                price_val,
                f.get("currency", "EUR"),
                int(f.get("stops", 0) or 0),
                f.get("duration_min"),
                f.get("booking_token"),
                raw_json_str,
                query_hash,
                now_utc,
                1 if is_mock else 0,
            ),
        )
        valid_flights.append((f, orig_code, dest_code, f_date, price_val, raw_json_str))

    conn.execute(
        """INSERT INTO query_cache (query_hash, provider, params_json, result_count, fetched_at, is_mock)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (query_hash, provider, json.dumps(params, sort_keys=True), len(valid_flights), now_utc, 1 if is_mock else 0),
    )

    # Populate price_history for non-mock valid flights
    if not is_mock and valid_flights:
        for f, orig_code, dest_code, f_date, price_val, raw_json_str in valid_flights:
            ret_date = f.get("return_date")
            if ret_date is None and raw_json_str:
                try:
                    ret_date = json.loads(raw_json_str).get("return_date")
                except Exception:
                    pass

            conn.execute(
                """INSERT INTO price_history (provider, direction, orig_airport, dest_airport,
                   flight_date, return_date, airline, flight_no, price_eur, fetched_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    f.get("provider", provider),
                    f.get("direction", "outbound"),
                    orig_code,
                    dest_code,
                    f_date,
                    ret_date,
                    f.get("airline") or f.get("outbound_airline"),
                    f.get("flight_no") or f.get("outbound_flight_no"),
                    price_val,
                    now_utc,
                ),
            )

    conn.commit()


def clear_cache(conn: sqlite3.Connection):
    """Remove cached flights and query_cache, preserving price_history and saved_searches."""
    conn.execute("DELETE FROM flights")
    conn.execute("DELETE FROM query_cache")
    conn.commit()


# ---------------------------------------------------------------------------
# Saved Searches (Favorites & Recent Local History)
# ---------------------------------------------------------------------------
def save_search_profile(
    conn: sqlite3.Connection,
    tab_target: str,
    params: dict,
    name: str | None = None,
    is_favorite: bool = False,
    timestamp_override: str | None = None,
) -> int:
    """Upsert a favorite or recent search profile in saved_searches.

    - Re-saving an existing favorite via history (is_favorite=False) preserves
      is_favorite=1 and its existing name while updating last_used_at.
    - Retains at most 25 newest history entries (is_favorite=0) per tab_target.
    """
    query_sig = compute_query_hash(f"profile_{tab_target}", params)
    effective_ts = timestamp_override or datetime.now(timezone.utc).isoformat()
    params_json = json.dumps(params, sort_keys=True, ensure_ascii=True)

    custom_name = (name or "").strip()
    origins_part = ",".join(params.get("origins", [])[:3]) or "?"
    dest_list = params.get("dest_groups") or params.get("dests", [])[:4]
    dests_part = ",".join(dest_list[:4]) if dest_list else "?"
    dep_from = params.get("dep_from", "")
    dep_to = params.get("dep_to", "")
    nmin = params.get("nmin", "")
    nmax = params.get("nmax", "")
    default_name = f"{origins_part} -> {dests_part} ({dep_from}..{dep_to}, {nmin}-{nmax}n)"

    existing = conn.execute(
        "SELECT id, name, is_favorite FROM saved_searches WHERE tab_target = ? AND query_sig = ?",
        (tab_target, query_sig),
    ).fetchone()

    if existing is not None:
        row_id, existing_name, existing_fav = existing
        new_fav = 1 if (is_favorite or existing_fav == 1) else 0
        if is_favorite:
            new_name = custom_name if custom_name else existing_name
        elif existing_fav == 1:
            new_name = existing_name
        else:
            new_name = custom_name if custom_name else existing_name

        conn.execute(
            """UPDATE saved_searches
               SET name = ?, is_favorite = ?, params_json = ?, last_used_at = ?
               WHERE id = ?""",
            (new_name, new_fav, params_json, effective_ts, row_id),
        )
        result_id = int(row_id)
    else:
        final_name = custom_name or default_name
        cur = conn.execute(
            """INSERT INTO saved_searches
               (name, tab_target, is_favorite, params_json, query_sig, created_at, last_used_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (final_name, tab_target, 1 if is_favorite else 0, params_json, query_sig, effective_ts, effective_ts),
        )
        result_id = int(cur.lastrowid)

    # Keep at most 25 newest non-favorite history entries per tab_target
    conn.execute(
        """DELETE FROM saved_searches
           WHERE tab_target = ? AND is_favorite = 0
             AND id NOT IN (
                 SELECT id FROM saved_searches
                 WHERE tab_target = ? AND is_favorite = 0
                 ORDER BY last_used_at DESC, id DESC
                 LIMIT 25
             )""",
        (tab_target, tab_target),
    )
    conn.commit()
    return result_id


def get_saved_searches(conn: sqlite3.Connection, tab_target: str | None = None) -> list[dict]:
    """Return saved search profiles sorted by is_favorite DESC, last_used_at DESC."""
    if tab_target:
        cur = conn.execute(
            """SELECT id, name, tab_target, is_favorite, params_json, query_sig, created_at, last_used_at
               FROM saved_searches
               WHERE tab_target = ?
               ORDER BY is_favorite DESC, last_used_at DESC, id DESC""",
            (tab_target,),
        )
    else:
        cur = conn.execute(
            """SELECT id, name, tab_target, is_favorite, params_json, query_sig, created_at, last_used_at
               FROM saved_searches
               ORDER BY is_favorite DESC, last_used_at DESC, id DESC"""
        )
    columns = [desc[0] for desc in cur.description]
    results = []
    for row in cur.fetchall():
        rec = dict(zip(columns, row))
        try:
            parsed_params = json.loads(rec.get("params_json") or "{}")
            if isinstance(parsed_params, dict):
                if isinstance(parsed_params.get("origins"), list):
                    parsed_params["origins"] = normalize_iata_list(parsed_params["origins"])
                if isinstance(parsed_params.get("dests"), list):
                    parsed_params["dests"] = normalize_iata_list(parsed_params["dests"])
                rec["params"] = parsed_params
            else:
                rec["params"] = {}
        except Exception:
            rec["params"] = {}
        results.append(rec)
    return results


def delete_saved_search(conn: sqlite3.Connection, search_id: int) -> None:
    """Delete a saved search profile by id."""
    conn.execute("DELETE FROM saved_searches WHERE id = ?", (search_id,))
    conn.commit()


def deduplicate_saved_search_history(conn: sqlite3.Connection) -> int:
    """Remove cross-tab duplicate history entries (is_favorite = 0) sharing identical core criteria.

    - Never deletes favorites (is_favorite = 1).
    - Deletes any is_favorite = 0 row whose core criteria match an existing favorite.
    - Among multiple is_favorite = 0 rows with identical core criteria across tabs,
      keeps the earliest created entry (original tab) and removes duplicate copies.
    """
    deleted = 0
    try:
        rows = conn.execute(
            """SELECT id, tab_target, is_favorite, params_json, created_at
               FROM saved_searches
               ORDER BY is_favorite DESC, created_at ASC, id ASC"""
        ).fetchall()
        if not rows:
            return 0

        def _core_sig(params_json: str) -> tuple | None:
            try:
                p = json.loads(params_json or "{}")
                if not isinstance(p, dict):
                    return None
                origins = tuple(sorted(normalize_iata_list(p.get("origins", []))))
                dests = tuple(sorted(normalize_iata_list(p.get("dests", []))))
                if not origins or not dests:
                    return None
                return (
                    origins,
                    dests,
                    str(p.get("dep_from", ""))[:10],
                    str(p.get("dep_to", ""))[:10],
                    str(p.get("ret_from", ""))[:10],
                    str(p.get("ret_to", ""))[:10],
                    int(p.get("nmin", 3)),
                    int(p.get("nmax", 10)),
                    tuple(p.get("out_weekdays", [])),
                    tuple(p.get("ret_weekdays", [])),
                    bool(p.get("direct_only", False)),
                )
            except Exception:
                return None

        seen_sigs: set[tuple] = set()
        ids_to_delete: list[int] = []
        for row_id, _tab, is_fav, p_json, _created in rows:
            sig = _core_sig(p_json)
            if sig is None:
                continue
            if is_fav == 1:
                seen_sigs.add(sig)
            else:
                if sig in seen_sigs:
                    ids_to_delete.append(int(row_id))
                else:
                    seen_sigs.add(sig)

        if ids_to_delete:
            ph = ",".join("?" for _ in ids_to_delete)
            cur = conn.execute(f"DELETE FROM saved_searches WHERE id IN ({ph}) AND is_favorite = 0", ids_to_delete)
            deleted = cur.rowcount if cur.rowcount is not None and cur.rowcount >= 0 else 0
            conn.commit()
    except Exception:
        return deleted
    return deleted


def backfill_saved_searches_from_cache(conn: sqlite3.Connection) -> int:
    """Reconstruct historical LIVE search profiles from query_cache & flights into saved_searches.

    - Processes ONLY LIVE (is_mock = 0) entries for providers 'kiwi_mcp' and 'serpapi_gf'.
    - Groups entries by (provider, fetched_at[:13]) hour bucket.
    - Idempotent: skips any reconstructed profile whose (tab_target, query_sig) already exists.
    - Preserves original fetched_at timestamp on reconstructed records.
    """
    created = 0
    try:
        rows = conn.execute(
            """SELECT query_hash, provider, params_json, fetched_at
               FROM query_cache
               WHERE is_mock = 0 AND provider IN ('kiwi_mcp', 'serpapi_gf')
               ORDER BY fetched_at ASC"""
        ).fetchall()
        if not rows:
            return 0

        grouped: dict[tuple[str, str], list[tuple[str, str, str]]] = {}
        for qh, prov, p_json, fetched_at in rows:
            bucket = str(fetched_at or "")[:13]
            grouped.setdefault((prov, bucket), []).append((qh, p_json, str(fetched_at or "")))

        all_wds = ["Pn", "Wt", "Śr", "Cz", "Pt", "Sb", "Nd"]

        for (prov, _bucket), entries in grouped.items():
            latest_fetched = max((e[2] for e in entries), default="") or datetime.now(timezone.utc).isoformat()

            if prov == "kiwi_mcp":
                origins_raw: list[str] = []
                dests_raw: list[str] = []
                dep_froms: list[str] = []
                dep_tos: list[str] = []
                ret_froms: list[str] = []
                ret_tos: list[str] = []
                nmins: list[int] = []
                nmaxs: list[int] = []
                direct_flags: list[bool] = []

                for _qh, p_json, _f_at in entries:
                    try:
                        p = json.loads(p_json)
                    except Exception:
                        continue
                    if not isinstance(p, dict):
                        continue
                    if p.get("flyFrom"):
                        origins_raw.append(str(p["flyFrom"]))
                    if p.get("flyTo"):
                        dests_raw.append(str(p["flyTo"]))
                    if p.get("date_from"):
                        dep_froms.append(str(p["date_from"])[:10])
                    if p.get("date_to"):
                        dep_tos.append(str(p["date_to"])[:10])
                    if p.get("return_from"):
                        ret_froms.append(str(p["return_from"])[:10])
                    if p.get("return_to"):
                        ret_tos.append(str(p["return_to"])[:10])
                    if p.get("nmin") is not None:
                        try:
                            nmins.append(int(p["nmin"]))
                        except (ValueError, TypeError):
                            pass
                    if p.get("nmax") is not None:
                        try:
                            nmaxs.append(int(p["nmax"]))
                        except (ValueError, TypeError):
                            pass
                    direct_flags.append(bool(p.get("direct_only", False)))

                origins = normalize_iata_list(origins_raw)
                dests = normalize_iata_list(dests_raw)
                if not origins or not dests or not dep_froms:
                    continue

                dep_from = min(dep_froms)
                dep_to = max(dep_tos) if dep_tos else max(dep_froms)
                nmin = min(nmins) if nmins else 3
                nmax = max(nmaxs) if nmaxs else 10
                if ret_froms:
                    ret_from = min(ret_froms)
                else:
                    try:
                        ret_from = (datetime.strptime(dep_from, "%Y-%m-%d") + timedelta(days=nmin)).strftime("%Y-%m-%d")
                    except ValueError:
                        ret_from = dep_from
                if ret_tos:
                    ret_to = max(ret_tos)
                else:
                    try:
                        ret_to = (datetime.strptime(dep_to, "%Y-%m-%d") + timedelta(days=nmax)).strftime("%Y-%m-%d")
                    except ValueError:
                        ret_to = dep_to

                profile = {
                    "origin_groups": [],
                    "origins": origins,
                    "dest_source": "region",
                    "dest_groups": [],
                    "dests": dests,
                    "dep_from": dep_from,
                    "dep_to": dep_to,
                    "ret_from": ret_from,
                    "ret_to": ret_to,
                    "nmin": nmin,
                    "nmax": nmax,
                    "out_weekdays": list(all_wds),
                    "ret_weekdays": list(all_wds),
                    "max_price": 200,
                    "direct_only": bool(direct_flags and all(direct_flags)),
                }
                tab_target = "kiwi"

            elif prov == "serpapi_gf":
                qhashes = [e[0] for e in entries]
                ph = ",".join("?" for _ in qhashes)
                fl_rows = conn.execute(
                    f"""SELECT query_hash, direction, orig_airport, dest_airport, flight_date
                        FROM flights
                        WHERE is_mock = 0 AND query_hash IN ({ph})
                        ORDER BY id ASC""",
                    qhashes,
                ).fetchall()

                dir_by_qh: dict[str, set[str]] = {}
                fl_out_origs: list[str] = []
                fl_out_dests: list[str] = []
                fl_out_dates: list[str] = []
                fl_in_dates: list[str] = []
                for f_qh, f_dir, f_orig, f_dest, f_date in fl_rows:
                    dir_by_qh.setdefault(f_qh, set()).add(str(f_dir))
                    if f_dir in ("outbound", "roundtrip"):
                        if f_orig:
                            fl_out_origs.append(f_orig)
                        if f_dest:
                            fl_out_dests.append(f_dest)
                        if f_date:
                            fl_out_dates.append(str(f_date)[:10])
                    elif f_dir == "inbound":
                        if f_dest:
                            fl_out_origs.append(f_dest)
                        if f_orig:
                            fl_out_dests.append(f_orig)
                        if f_date:
                            fl_in_dates.append(str(f_date)[:10])

                origins_raw = []
                dests_raw = []
                out_dates = list(fl_out_dates)
                ret_dates = list(fl_in_dates)
                has_rt = False
                has_ow = False
                deferred_unknown_ow: list[tuple[list[str], list[str], str]] = []

                for qh, p_json, _f_at in entries:
                    try:
                        p = json.loads(p_json)
                    except Exception:
                        continue
                    if not isinstance(p, dict):
                        continue
                    dep_codes = normalize_iata_list(str(p.get("departure_id", "")).split(","))
                    arr_codes = normalize_iata_list(str(p.get("arrival_id", "")).split(","))
                    od = str(p.get("outbound_date", ""))[:10] if p.get("outbound_date") else ""
                    rd = str(p.get("return_date", ""))[:10] if p.get("return_date") else ""
                    q_type = p.get("type")

                    if q_type == 1:
                        has_rt = True
                        origins_raw.extend(dep_codes)
                        dests_raw.extend(arr_codes)
                        if od:
                            out_dates.append(od)
                        if rd:
                            ret_dates.append(rd)
                    elif q_type == 2:
                        has_ow = True
                        known_dirs = dir_by_qh.get(qh, set())
                        if "inbound" in known_dirs and "outbound" not in known_dirs:
                            dests_raw.extend(dep_codes)
                            origins_raw.extend(arr_codes)
                            if od:
                                ret_dates.append(od)
                        elif "outbound" in known_dirs:
                            origins_raw.extend(dep_codes)
                            dests_raw.extend(arr_codes)
                            if od:
                                out_dates.append(od)
                        else:
                            deferred_unknown_ow.append((dep_codes, arr_codes, od))

                # Supplement with airports observed in flights rows (preserving initial query order)
                origins_raw.extend(fl_out_origs)
                dests_raw.extend(fl_out_dests)

                # Resolve negative-cached one-way queries (no rows in flights) using known origins/dests & config hubs
                all_cfg_origins = {c for grp in ORIGIN_GROUPS.values() for c in grp}
                all_cfg_dests = {c for grp in DESTINATION_REGIONS.values() for c in grp}
                known_orig_set = set(normalize_iata_list(origins_raw))
                known_dest_set = set(normalize_iata_list(dests_raw))

                for dep_codes, arr_codes, od in deferred_unknown_ow:
                    dep_set = set(dep_codes)
                    arr_set = set(arr_codes)
                    is_inbound_leg = False
                    if known_orig_set and arr_set.issubset(known_orig_set) and not dep_set.issubset(known_orig_set):
                        is_inbound_leg = True
                    elif known_dest_set and dep_set.issubset(known_dest_set) and not arr_set.issubset(known_dest_set):
                        is_inbound_leg = True
                    elif not known_orig_set and arr_set.issubset(all_cfg_origins) and (dep_set.issubset(all_cfg_dests) or not dep_set.issubset(all_cfg_origins)):
                        is_inbound_leg = True

                    if is_inbound_leg:
                        dests_raw.extend(dep_codes)
                        origins_raw.extend(arr_codes)
                        known_dest_set.update(dep_codes)
                        known_orig_set.update(arr_codes)
                        if od:
                            ret_dates.append(od)
                    else:
                        origins_raw.extend(dep_codes)
                        dests_raw.extend(arr_codes)
                        known_orig_set.update(dep_codes)
                        known_dest_set.update(arr_codes)
                        if od:
                            out_dates.append(od)

                origins = normalize_iata_list(origins_raw)
                dests = normalize_iata_list(dests_raw)
                if not origins or not dests or (not out_dates and not ret_dates):
                    continue

                dep_from = min(out_dates) if out_dates else min(ret_dates)
                dep_to = max(out_dates) if out_dates else max(ret_dates)
                if dep_to < dep_from:
                    dep_to = dep_from
                if ret_dates:
                    ret_from = min(ret_dates)
                    ret_to = max(ret_dates)
                else:
                    try:
                        ret_from = (datetime.strptime(dep_from, "%Y-%m-%d") + timedelta(days=2)).strftime("%Y-%m-%d")
                        ret_to = (datetime.strptime(dep_to, "%Y-%m-%d") + timedelta(days=14)).strftime("%Y-%m-%d")
                    except ValueError:
                        ret_from, ret_to = dep_from, dep_to
                if ret_to < dep_from:
                    try:
                        ret_to = (datetime.strptime(dep_to, "%Y-%m-%d") + timedelta(days=14)).strftime("%Y-%m-%d")
                    except ValueError:
                        ret_to = dep_to
                if ret_from > ret_to:
                    ret_from = dep_from

                profile = {
                    "origin_groups": [],
                    "origins": origins,
                    "allow_diff_return": False,
                    "dest_source": "region",
                    "dest_groups": [],
                    "dests": dests,
                    "metro_expand": True,
                    "dep_from": dep_from,
                    "dep_to": dep_to,
                    "ret_from": ret_from,
                    "ret_to": ret_to,
                    "nmin": 2,
                    "nmax": 14,
                    "out_weekdays": list(all_wds),
                    "ret_weekdays": list(all_wds),
                    "search_mode": "rt" if (has_rt and not has_ow) else "oneway",
                    "direct_only": False,
                }
                tab_target = "exact"
            else:
                continue

            q_sig = compute_query_hash(f"profile_{tab_target}", profile)
            exists = conn.execute(
                "SELECT 1 FROM saved_searches WHERE tab_target = ? AND query_sig = ?",
                (tab_target, q_sig),
            ).fetchone()
            if exists is not None:
                continue

            save_search_profile(
                conn,
                tab_target=tab_target,
                params=profile,
                is_favorite=False,
                timestamp_override=latest_fetched,
            )
            created += 1

        if created > 0:
            conn.commit()
    except Exception:
        return created
    return created


# ---------------------------------------------------------------------------
# Subset & Range Coverage Optimization (Set Inclusion Cache)
# ---------------------------------------------------------------------------
def get_covered_kiwi_dates(
    conn: sqlite3.Connection,
    orig: str,
    dest: str,
    req_nmin: int,
    req_nmax: int,
    ttl_hours: int = 24,
    is_mock: bool = False,
    req_ret_from: str | None = None,
    req_ret_to: str | None = None,
    direct_only: bool = False,
) -> set[str]:
    """Zwraca zbiór dat YYYY-MM-DD, które są już pokryte w ważnym cache dla danej trasy Kiwi."""
    orig_clean = normalize_iata_code(orig)
    dest_clean = normalize_iata_code(dest)
    cur = conn.execute(
        "SELECT params_json, fetched_at FROM query_cache WHERE provider = ? AND is_mock = ?",
        ("mock" if is_mock else "kiwi_mcp", 1 if is_mock else 0),
    )
    now_utc = datetime.now(timezone.utc)
    covered: set[str] = set()

    for params_str, fetched_str in cur.fetchall():
        try:
            fetched_dt = datetime.fromisoformat(fetched_str)
            if fetched_dt.tzinfo is None:
                fetched_dt = fetched_dt.replace(tzinfo=timezone.utc)
            if now_utc - fetched_dt >= timedelta(hours=ttl_hours):
                continue
            p = json.loads(params_str)
            if normalize_iata_code(p.get("flyFrom", "")) != orig_clean or normalize_iata_code(p.get("flyTo", "")) != dest_clean:
                continue
            c_nmin = int(p.get("nmin", 1))
            c_nmax = int(p.get("nmax", 14))
            # Pokrycie nocy: zapisany zakres nocy musi pokrywać lub być równy żądanemu
            if c_nmin > req_nmin or c_nmax < req_nmax:
                continue

            # direct_only coverage: cached "direct_only=True" does NOT cover "all flights" requests
            cached_direct = p.get("direct_only", False)
            if not direct_only and cached_direct is True:
                continue

            # Return window coverage: zapisany przedział powrotu musi pokrywać żądany
            if req_ret_from and p.get("return_from") and p["return_from"] > req_ret_from:
                continue
            if req_ret_to and p.get("return_to") and p["return_to"] < req_ret_to:
                continue

            d_from = datetime.strptime(p["date_from"], "%Y-%m-%d").date()
            d_to = datetime.strptime(p["date_to"], "%Y-%m-%d").date()
            curr = d_from
            while curr <= d_to:
                covered.add(curr.strftime("%Y-%m-%d"))
                curr += timedelta(days=1)
        except Exception:
            continue
    return covered


def compute_uncovered_kiwi_range(
    conn: sqlite3.Connection,
    orig: str,
    dest: str,
    date_from: str,
    date_to: str,
    nmin: int,
    nmax: int,
    ttl_hours: int = 24,
    is_mock: bool = False,
    req_ret_from: str | None = None,
    req_ret_to: str | None = None,
    direct_only: bool = False,
) -> tuple[str, str] | None:
    """
    Oblicza z różnicy zbiorów, o jaki podprzedział dat trzeba jeszcze dopytać Kiwi MCP.
    - Jeśli cały przedział [date_from, date_to] jest już w cache -> zwraca None (0 zapytań!).
    - Jeśli brakuje tylko części (np. 5-7 lutego jest w cache, a szukamy 5-8 lutego) ->
      zwraca ("2027-02-08", "2027-02-08").
    """
    covered = get_covered_kiwi_dates(
        conn, orig, dest, nmin, nmax, ttl_hours, is_mock,
        req_ret_from=req_ret_from, req_ret_to=req_ret_to, direct_only=direct_only
    )
    d1 = datetime.strptime(date_from, "%Y-%m-%d").date()
    d2 = datetime.strptime(date_to, "%Y-%m-%d").date()
    req_dates: list[str] = []
    curr = d1
    while curr <= d2:
        req_dates.append(curr.strftime("%Y-%m-%d"))
        curr += timedelta(days=1)

    missing = [d for d in req_dates if d not in covered]
    if not missing:
        return None
    return (min(missing), max(missing))


def query_flights_by_criteria(
    conn: sqlite3.Connection,
    origins: list[str],
    dests: list[str],
    direction: str | None = None,
    provider: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    is_mock: bool | None = None,
) -> list[dict]:
    """Pobiera loty z tabeli flights po lotniskach i zakresie dat (rozpakowując raw_json)."""
    clean_origins = normalize_iata_list(origins)
    clean_dests = normalize_iata_list(dests)
    if not clean_origins or not clean_dests:
        return []
    orig_ph = ",".join("?" for _ in clean_origins)
    dest_ph = ",".join("?" for _ in clean_dests)
    conds = [f"orig_airport IN ({orig_ph})", f"dest_airport IN ({dest_ph})"]
    params: list = [*clean_origins, *clean_dests]

    if direction:
        conds.append("direction = ?")
        params.append(direction)
    if provider:
        conds.append("provider = ?")
        params.append(provider)
    if date_from:
        conds.append("flight_date >= ?")
        params.append(date_from)
    if date_to:
        conds.append("flight_date <= ?")
        params.append(date_to)
    if is_mock is not None:
        conds.append("is_mock = ?")
        params.append(1 if is_mock else 0)

    sql = f"SELECT * FROM flights WHERE {' AND '.join(conds)} ORDER BY price_eur ASC"
    cur = conn.execute(sql, params)
    columns = [desc[0] for desc in cur.description]
    return [_merge_row_with_raw_json(dict(zip(columns, row))) for row in cur.fetchall()]
