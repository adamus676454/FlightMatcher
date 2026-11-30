"""
engine/db.py – FlightMatcher SQLite cache, clean search history, and Price Watch snapshots.

Tables:
  - flights:          ephemeral working cache of flight legs & round-trip offers (TTL + route-date superseding)
  - query_cache:      hash-based HTTP cache ledger (decoupled from saved_searches)
  - price_history:    append-only longitudinal airfare history (preserved on clear_cache)
  - saved_searches:   explicit Favorites (★) & clean Search History (preserved on clear_cache)
  - saved_snapshots:  user-saved Price Watch snapshot headers (preserved on clear_cache)
  - snapshot_items:   denormalized offer rows belonging to saved_snapshots (preserved on clear_cache)
"""

from __future__ import annotations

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

# Per-process ledger of SQLite file paths whose schema & one-time startup hygiene
# have already executed, eliminating redundant DDL and table-scan overhead on every UI rerun.
_INITIALIZED_DBS: set[str] = set()


def _ensure_dir():
    os.makedirs(os.path.dirname(os.path.abspath(DB_PATH)), exist_ok=True)


def _parse_utc_dt(ts_str: str | None) -> datetime | None:
    if not ts_str:
        return None
    try:
        dt = datetime.fromisoformat(str(ts_str))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def get_connection() -> sqlite3.Connection:
    """Return a connection to the local SQLite database.

    Schema creation and startup hygiene run ONLY once per database file path
    (or when a new database file is created), keeping per-rerun overhead < 1ms.
    """
    _ensure_dir()
    abs_path = os.path.abspath(DB_PATH)
    existed_nonempty = os.path.exists(abs_path) and os.path.getsize(abs_path) > 0

    conn = sqlite3.connect(DB_PATH, timeout=15.0)
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA synchronous=NORMAL")

    if not existed_nonempty or abs_path not in _INITIALIZED_DBS:
        conn.execute("PRAGMA journal_mode=WAL")
        _create_tables(conn)
        _INITIALIZED_DBS.add(abs_path)

    return conn


def _create_tables(conn: sqlite3.Connection):
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS flights (
            id               INTEGER PRIMARY KEY AUTOINCREMENT,
            provider         TEXT    NOT NULL,           -- 'serpapi_gf' | 'kiwi_mcp' | 'mock'
            direction        TEXT    NOT NULL,           -- 'outbound' | 'inbound' | 'roundtrip'
            orig_airport     TEXT    NOT NULL,
            dest_airport     TEXT    NOT NULL,
            orig_metro_group TEXT    NOT NULL,
            dest_metro_group TEXT    NOT NULL,
            flight_date      TEXT    NOT NULL,           -- ISO date YYYY-MM-DD
            departure_time   TEXT,                       -- HH:MM
            arrival_time     TEXT,                       -- HH:MM
            airline          TEXT,
            flight_no        TEXT,
            price_eur        REAL    NOT NULL,
            currency         TEXT    NOT NULL DEFAULT 'EUR',
            stops            INTEGER NOT NULL DEFAULT 0,
            duration_min     INTEGER,
            booking_token    TEXT,
            raw_json         TEXT,
            query_hash       TEXT    NOT NULL,
            fetched_at       TEXT    NOT NULL,           -- ISO datetime UTC
            is_mock          INTEGER NOT NULL DEFAULT 0
        );

        CREATE INDEX IF NOT EXISTS idx_flights_query_hash ON flights(query_hash);
        CREATE INDEX IF NOT EXISTS idx_flights_direction  ON flights(direction);
        CREATE INDEX IF NOT EXISTS idx_flights_date       ON flights(flight_date);
        CREATE INDEX IF NOT EXISTS idx_flights_metro      ON flights(dest_metro_group, orig_metro_group);
        CREATE INDEX IF NOT EXISTS idx_flights_route_date
            ON flights(provider, is_mock, direction, orig_airport, dest_airport, flight_date);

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

        CREATE TABLE IF NOT EXISTS saved_snapshots (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            name         TEXT    NOT NULL,
            tab_source   TEXT    NOT NULL,
            origins      TEXT    NOT NULL DEFAULT '',
            dests        TEXT    NOT NULL DEFAULT '',
            dep_from     TEXT    NOT NULL DEFAULT '',
            dep_to       TEXT    NOT NULL DEFAULT '',
            ret_from     TEXT    NOT NULL DEFAULT '',
            ret_to       TEXT    NOT NULL DEFAULT '',
            row_count    INTEGER NOT NULL DEFAULT 0,
            min_price    REAL,
            created_at   TEXT    NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_saved_snapshots_created
            ON saved_snapshots(created_at DESC, id DESC);

        CREATE TABLE IF NOT EXISTS snapshot_items (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            snapshot_id  INTEGER NOT NULL REFERENCES saved_snapshots(id) ON DELETE CASCADE,
            route_key    TEXT    NOT NULL,
            exact_key    TEXT    NOT NULL,
            total_eur    REAL    NOT NULL,
            out_eur      REAL,
            ret_eur      REAL,
            outbound     TEXT    NOT NULL,
            out_date     TEXT    NOT NULL,
            out_airline  TEXT    NOT NULL DEFAULT '',
            return_leg   TEXT    NOT NULL DEFAULT '',
            ret_date     TEXT    NOT NULL DEFAULT '',
            ret_airline  TEXT    NOT NULL DEFAULT '',
            nights       INTEGER,
            stops        TEXT    NOT NULL DEFAULT '',
            duration     TEXT    NOT NULL DEFAULT '',
            source       TEXT    NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS idx_snapshot_items_snap
            ON snapshot_items(snapshot_id);
    """)
    conn.commit()
    cleanup_corrupted_flights(conn)
    cleanup_ghost_search_history(conn)
    deduplicate_saved_search_history(conn)


def cleanup_corrupted_flights(conn: sqlite3.Connection) -> int:
    """Remove incomplete/corrupted rows from flights while preserving valid One-Way legs."""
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


def purge_expired_cache(conn: sqlite3.Connection, ttl_hours: float) -> int:
    """Remove expired working rows from flights and query_cache older than ttl_hours."""
    if ttl_hours <= 0:
        return 0
    cutoff_iso = (datetime.now(timezone.utc) - timedelta(hours=float(ttl_hours))).isoformat()
    cur = conn.execute("DELETE FROM flights WHERE fetched_at < ?", (cutoff_iso,))
    deleted = cur.rowcount if cur.rowcount is not None and cur.rowcount >= 0 else 0
    conn.execute("DELETE FROM query_cache WHERE fetched_at < ?", (cutoff_iso,))
    conn.commit()
    return deleted


# ---------------------------------------------------------------------------
# Cache key generation & TTL checks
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


def is_cache_valid(conn: sqlite3.Connection, query_hash: str, ttl_hours: float = 24) -> bool:
    """Check if a cached result exists and is younger than *ttl_hours*."""
    row = conn.execute(
        "SELECT fetched_at FROM query_cache WHERE query_hash = ?",
        (query_hash,),
    ).fetchone()
    if row is None:
        return False
    fetched_at = _parse_utc_dt(row[0])
    if fetched_at is None:
        return False
    return datetime.now(timezone.utc) - fetched_at < timedelta(hours=float(ttl_hours))


def is_serpapi_query_covered(
    conn: sqlite3.Connection,
    dep_airports: list[str] | str,
    arr_airports: list[str] | str,
    outbound_date: str,
    trip_type: int = 2,
    return_date: str | None = None,
    ttl_hours: float = 24,
    is_mock: bool = False,
    provider: str | None = None,
) -> bool:
    """Return True if valid cache entries cover dep_airports -> arr_airports on outbound_date."""
    dep_list = normalize_iata_list(dep_airports.split(",") if isinstance(dep_airports, str) else list(dep_airports))
    arr_list = normalize_iata_list(arr_airports.split(",") if isinstance(arr_airports, str) else list(arr_airports))
    if not dep_list or not arr_list or not outbound_date:
        return False

    eff_provider = provider or ("mock" if is_mock else "serpapi_gf")
    eff_mock_int = 1 if is_mock else 0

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
    ttl_delta = timedelta(hours=float(ttl_hours))
    cur = conn.execute(
        "SELECT params_json, fetched_at FROM query_cache WHERE provider = ? AND is_mock = ?",
        (eff_provider, eff_mock_int),
    )
    for params_str, fetched_str in cur.fetchall():
        try:
            fetched_dt = _parse_utc_dt(fetched_str)
            if fetched_dt is None or now_utc - fetched_dt >= ttl_delta:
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
# Storing results (with route-date superseding of stale offers)
# ---------------------------------------------------------------------------
def store_flights(
    conn: sqlite3.Connection,
    provider: str,
    params: dict,
    flights: list[dict],
    is_mock: bool = False,
):
    """Persist a list of flight dicts, supersede stale offers on the same route-date,
    and update query_cache.

    Successful API calls returning 0 flights ARE cached in query_cache (result_count=0),
    and for explicit one-way chunk queries they also clear stale legs for that route-date
    so sold-out flights do not linger in the working table.
    """
    query_hash = compute_query_hash(provider, params)
    now_utc = datetime.now(timezone.utc).isoformat()
    mock_int = 1 if is_mock else 0

    conn.execute("DELETE FROM flights WHERE query_hash = ?", (query_hash,))
    conn.execute("DELETE FROM query_cache WHERE query_hash = ?", (query_hash,))

    prepared: list[tuple[dict, str, str, str, str, float, str, str | None]] = []
    ow_supersede_keys: set[tuple[str, int, str, str, str, str]] = set()
    rt_supersede_keys: set[tuple[str, int, str, str, str, str]] = set()

    # If SerpApi one-way query (type=2), supersede all older legs on those exact (dep, arr, date) pairs
    if isinstance(params, dict) and params.get("type") == 2 and params.get("outbound_date"):
        dep_codes = normalize_iata_list(str(params.get("departure_id", "")).split(","))
        arr_codes = normalize_iata_list(str(params.get("arrival_id", "")).split(","))
        q_date = str(params.get("outbound_date", ""))[:10]
        if dep_codes and arr_codes and q_date:
            d_ph = ",".join("?" for _ in dep_codes)
            a_ph = ",".join("?" for _ in arr_codes)
            conn.execute(
                f"""DELETE FROM flights
                    WHERE provider = ? AND is_mock = ?
                      AND direction IN ('outbound', 'inbound')
                      AND orig_airport IN ({d_ph})
                      AND dest_airport IN ({a_ph})
                      AND flight_date = ?""",
                [provider, mock_int, *dep_codes, *arr_codes, q_date],
            )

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

        ret_date = f.get("return_date")
        if ret_date is None and raw_json_str:
            try:
                ret_date = json.loads(raw_json_str).get("return_date")
            except Exception:
                ret_date = None
        ret_date_clean = str(ret_date)[:10] if ret_date else None

        f_prov = str(f.get("provider") or provider)
        f_dir = str(f.get("direction") or "outbound")

        if f_dir == "roundtrip":
            rt_supersede_keys.add((f_prov, mock_int, orig_code, dest_code, f_date, ret_date_clean or ""))
        else:
            ow_supersede_keys.add((f_prov, mock_int, f_dir, orig_code, dest_code, f_date))

        prepared.append((f, f_prov, f_dir, orig_code, dest_code, price_val, raw_json_str, ret_date_clean))

    # Supersede older offers on the same route-date from prior query_hash chunks BEFORE inserting fresh batch
    for s_prov, s_mock, s_dir, s_orig, s_dest, s_date in ow_supersede_keys:
        conn.execute(
            """DELETE FROM flights
               WHERE provider = ? AND is_mock = ? AND direction = ?
                 AND orig_airport = ? AND dest_airport = ? AND flight_date = ?""",
            (s_prov, s_mock, s_dir, s_orig, s_dest, s_date),
        )

    for s_prov, s_mock, s_orig, s_dest, s_date, s_ret in rt_supersede_keys:
        if s_ret:
            conn.execute(
                """DELETE FROM flights
                   WHERE provider = ? AND is_mock = ? AND direction = 'roundtrip'
                     AND orig_airport = ? AND dest_airport = ? AND flight_date = ?
                     AND (
                         (json_valid(raw_json) AND json_extract(raw_json, '$.return_date') = ?)
                         OR raw_json LIKE ?
                     )""",
                (s_prov, s_mock, s_orig, s_dest, s_date, s_ret, f'%"return_date": "{s_ret}"%'),
            )
        else:
            conn.execute(
                """DELETE FROM flights
                   WHERE provider = ? AND is_mock = ? AND direction = 'roundtrip'
                     AND orig_airport = ? AND dest_airport = ? AND flight_date = ?""",
                (s_prov, s_mock, s_orig, s_dest, s_date),
            )

    for f, f_prov, f_dir, orig_code, dest_code, price_val, raw_json_str, _ret_d in prepared:
        f_date = str(f.get("flight_date") or f.get("outbound_date") or "").strip()[:10]
        orig_metro = f.get("orig_metro_group") or get_metro_group(orig_code)
        dest_metro = f.get("dest_metro_group") or get_metro_group(dest_code)

        dur_raw = f.get("duration_min")
        dur_val: int | None = None
        if dur_raw is not None:
            try:
                dur_int = int(round(float(dur_raw)))
                if dur_int > 0:
                    dur_val = dur_int
            except (ValueError, TypeError):
                dur_val = None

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
                f_prov,
                f_dir,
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
                dur_val,
                f.get("booking_token"),
                raw_json_str,
                query_hash,
                now_utc,
                mock_int,
            ),
        )

    conn.execute(
        """INSERT INTO query_cache (query_hash, provider, params_json, result_count, fetched_at, is_mock)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (query_hash, provider, json.dumps(params, sort_keys=True), len(prepared), now_utc, mock_int),
    )

    if not is_mock and prepared:
        for f, f_prov, f_dir, orig_code, dest_code, price_val, _raw_json_str, ret_date_clean in prepared:
            f_date = str(f.get("flight_date") or f.get("outbound_date") or "").strip()[:10]
            conn.execute(
                """INSERT INTO price_history (provider, direction, orig_airport, dest_airport,
                   flight_date, return_date, airline, flight_no, price_eur, fetched_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    f_prov,
                    f_dir,
                    orig_code,
                    dest_code,
                    f_date,
                    ret_date_clean,
                    f.get("airline") or f.get("outbound_airline"),
                    f.get("flight_no") or f.get("outbound_flight_no"),
                    price_val,
                    now_utc,
                ),
            )

    conn.commit()


def clear_cache(conn: sqlite3.Connection):
    """Remove working flights and query_cache ONLY.

    Strictly preserves price_history, saved_searches, saved_snapshots, and snapshot_items.
    """
    conn.execute("DELETE FROM flights")
    conn.execute("DELETE FROM query_cache")
    conn.commit()


# ---------------------------------------------------------------------------
# Saved Searches (Favorites & Clean Local History — decoupled from query_cache)
# ---------------------------------------------------------------------------
def save_search_profile(
    conn: sqlite3.Connection,
    tab_target: str,
    params: dict,
    name: str | None = None,
    is_favorite: bool = False,
    timestamp_override: str | None = None,
) -> int:
    """Upsert a favorite or recent search profile in saved_searches."""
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


def get_saved_searches(
    conn: sqlite3.Connection,
    tab_target: str | None = None,
    is_favorite: bool | None = None,
) -> list[dict]:
    """Return saved search profiles sorted by is_favorite DESC, last_used_at DESC."""
    conds: list[str] = []
    q_params: list = []
    if tab_target:
        conds.append("tab_target = ?")
        q_params.append(tab_target)
    if is_favorite is not None:
        conds.append("is_favorite = ?")
        q_params.append(1 if is_favorite else 0)

    where_sql = f"WHERE {' AND '.join(conds)}" if conds else ""
    cur = conn.execute(
        f"""SELECT id, name, tab_target, is_favorite, params_json, query_sig, created_at, last_used_at
            FROM saved_searches
            {where_sql}
            ORDER BY is_favorite DESC, last_used_at DESC, id DESC""",
        q_params,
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


def get_favorite_searches(conn: sqlite3.Connection, tab_target: str | None = None) -> list[dict]:
    """Return only starred Favorite search profiles (is_favorite = 1)."""
    return get_saved_searches(conn, tab_target=tab_target, is_favorite=True)


def get_search_history(conn: sqlite3.Connection, tab_target: str | None = None) -> list[dict]:
    """Return only automatic non-favorite Search History profiles (is_favorite = 0)."""
    return get_saved_searches(conn, tab_target=tab_target, is_favorite=False)


def delete_saved_search(conn: sqlite3.Connection, search_id: int) -> None:
    """Delete any saved search profile by id (never resurrected because backfill does not run on connect)."""
    conn.execute("DELETE FROM saved_searches WHERE id = ?", (int(search_id),))
    conn.commit()


def delete_favorite_search(conn: sqlite3.Connection, search_id: int) -> bool:
    """Delete a single ★ Favorite entry (is_favorite = 1) without affecting Search History."""
    cur = conn.execute(
        "DELETE FROM saved_searches WHERE id = ? AND is_favorite = 1",
        (int(search_id),),
    )
    conn.commit()
    return bool(cur.rowcount and cur.rowcount > 0)


def delete_history_search(conn: sqlite3.Connection, search_id: int) -> bool:
    """Delete a single Search History entry (is_favorite = 0) without touching ★ Favorites."""
    cur = conn.execute(
        "DELETE FROM saved_searches WHERE id = ? AND is_favorite = 0",
        (int(search_id),),
    )
    conn.commit()
    return bool(cur.rowcount and cur.rowcount > 0)


def clear_search_history(conn: sqlite3.Connection, tab_target: str | None = None) -> int:
    """Wipe all non-favorite Search History entries (is_favorite = 0), strictly preserving ★ Favorites."""
    if tab_target:
        cur = conn.execute(
            "DELETE FROM saved_searches WHERE is_favorite = 0 AND tab_target = ?",
            (tab_target,),
        )
    else:
        cur = conn.execute("DELETE FROM saved_searches WHERE is_favorite = 0")
    conn.commit()
    return int(cur.rowcount) if (cur.rowcount is not None and cur.rowcount >= 0) else 0


def promote_history_to_favorite(
    conn: sqlite3.Connection,
    search_id: int,
    custom_name: str | None = None,
) -> bool:
    """Promote an existing Search History item (or update an existing entry) to ★ Favorite (is_favorite = 1)."""
    row = conn.execute(
        "SELECT id, name FROM saved_searches WHERE id = ?",
        (int(search_id),),
    ).fetchone()
    if row is None:
        return False
    clean_name = (custom_name or "").strip() or str(row[1] or "")
    now_utc = datetime.now(timezone.utc).isoformat()
    cur = conn.execute(
        """UPDATE saved_searches
           SET is_favorite = 1, name = ?, last_used_at = ?
           WHERE id = ?""",
        (clean_name, now_utc, int(search_id)),
    )
    conn.commit()
    return bool(cur.rowcount and cur.rowcount > 0)


def cleanup_ghost_search_history(conn: sqlite3.Connection) -> int:
    """Purge synthetic ghost history rows that were previously fabricated from query_cache
    alongside a real user search profile within the same search session window."""
    deleted = 0
    try:
        rows = conn.execute(
            """SELECT id, tab_target, is_favorite, params_json, created_at, last_used_at
               FROM saved_searches
               ORDER BY is_favorite DESC, id ASC"""
        ).fetchall()
        if len(rows) < 2:
            return 0

        all_wds = ["Pn", "Wt", "Śr", "Cz", "Pt", "Sb", "Nd"]
        parsed_rows: list[dict] = []
        for row_id, tab_t, is_fav, p_json, created_s, used_s in rows:
            try:
                p = json.loads(p_json or "{}")
            except Exception:
                continue
            if not isinstance(p, dict):
                continue
            origins = set(normalize_iata_list(p.get("origins", [])))
            dests = set(normalize_iata_list(p.get("dests", [])))
            if not origins or not dests:
                continue
            is_synthetic_shape = (
                is_fav == 0
                and p.get("origin_groups") == []
                and p.get("dest_groups") == []
                and p.get("out_weekdays") == all_wds
                and p.get("ret_weekdays") == all_wds
                and (
                    (tab_t == "exact" and p.get("nmin") == 2 and p.get("nmax") == 14)
                    or (tab_t == "kiwi" and p.get("max_price") == 200)
                )
            )
            parsed_rows.append({
                "id": int(row_id),
                "tab": tab_t,
                "is_fav": int(is_fav),
                "origins": origins,
                "dests": dests,
                "dep_from": str(p.get("dep_from", ""))[:10],
                "dep_to": str(p.get("dep_to", ""))[:10],
                "created_dt": _parse_utc_dt(created_s),
                "used_dt": _parse_utc_dt(used_s),
                "created_bucket": str(created_s or "")[:13],
                "synthetic": is_synthetic_shape,
            })

        ids_to_delete: list[int] = []
        for cand in parsed_rows:
            if not cand["synthetic"]:
                continue
            for other in parsed_rows:
                if other["id"] == cand["id"] or other["id"] in ids_to_delete:
                    continue
                if other["synthetic"] and other["is_fav"] == 0:
                    continue
                if not (cand["origins"] & other["origins"]) or not (cand["dests"] & other["dests"]):
                    continue
                same_window = False
                if cand["created_bucket"] and cand["created_bucket"] == other["created_bucket"]:
                    same_window = True
                elif cand["created_dt"] and other["used_dt"]:
                    if abs((cand["created_dt"] - other["used_dt"]).total_seconds()) <= 1800:
                        same_window = True
                elif cand["created_dt"] and other["created_dt"]:
                    if abs((cand["created_dt"] - other["created_dt"]).total_seconds()) <= 1800:
                        same_window = True
                if same_window:
                    ids_to_delete.append(cand["id"])
                    break

        if ids_to_delete:
            ph = ",".join("?" for _ in ids_to_delete)
            cur = conn.execute(
                f"DELETE FROM saved_searches WHERE id IN ({ph}) AND is_favorite = 0",
                ids_to_delete,
            )
            deleted = cur.rowcount if cur.rowcount is not None and cur.rowcount >= 0 else 0
            conn.commit()
    except Exception:
        return deleted
    return deleted


def deduplicate_saved_search_history(conn: sqlite3.Connection) -> int:
    """Remove cross-tab duplicate history entries (is_favorite = 0) sharing identical core criteria."""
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
    """Explicit one-off migration utility to reconstruct LIVE profiles from query_cache.

    NOTE: This function is NEVER called automatically on get_connection(), and it
    additionally skips any hour/session bucket that already has a real user-saved search
    overlapping those airports, preventing ghost duplicate history entries.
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

        existing_profiles = get_saved_searches(conn)

        grouped: dict[tuple[str, str], list[tuple[str, str, str]]] = {}
        for qh, prov, p_json, fetched_at in rows:
            bucket = str(fetched_at or "")[:13]
            grouped.setdefault((prov, bucket), []).append((qh, p_json, str(fetched_at or "")))

        all_wds = ["Pn", "Wt", "Śr", "Cz", "Pt", "Sb", "Nd"]

        for (prov, bucket), entries in grouped.items():
            latest_fetched = max((e[2] for e in entries), default="") or datetime.now(timezone.utc).isoformat()
            latest_dt = _parse_utc_dt(latest_fetched)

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

                origins_raw.extend(fl_out_origs)
                dests_raw.extend(fl_out_dests)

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
                    "metro_expand": False,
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

            # Guard against fabricating ghost duplicates when a real user search already exists
            # in the same session window with overlapping origins & destinations.
            already_covered_by_real_search = False
            cand_orig_set = set(origins)
            cand_dest_set = set(dests)
            for ex in existing_profiles:
                ex_p = ex.get("params") or {}
                ex_orig = set(normalize_iata_list(ex_p.get("origins", [])))
                ex_dest = set(normalize_iata_list(ex_p.get("dests", [])))
                if not (cand_orig_set & ex_orig) or not (cand_dest_set & ex_dest):
                    continue
                ex_created = str(ex.get("created_at") or "")
                ex_used = str(ex.get("last_used_at") or "")
                if bucket and (ex_created[:13] == bucket or ex_used[:13] == bucket):
                    already_covered_by_real_search = True
                    break
                ex_dt = _parse_utc_dt(ex_used) or _parse_utc_dt(ex_created)
                if latest_dt and ex_dt and abs((latest_dt - ex_dt).total_seconds()) <= 1800:
                    already_covered_by_real_search = True
                    break
            if already_covered_by_real_search:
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
# Saved Result Snapshots / Price Watch (decoupled from working flights table)
# ---------------------------------------------------------------------------
def _make_snapshot_keys(row: dict) -> tuple[str, str]:
    """Build (route_key, exact_key) for deterministic Price Watch delta comparison."""
    outbound = str(row.get("Outbound") or "").replace("→", "->").strip()
    out_dt_raw = str(row.get("Out Date") or "").strip()
    out_date_only = out_dt_raw[:10]
    out_dt_16 = out_dt_raw[:16]
    out_al = str(row.get("Out Airline") or "").strip().lower()

    ret_leg = str(row.get("Return") or "").replace("→", "->").strip()
    ret_dt_raw = str(row.get("Ret Date") or "").strip()
    ret_date_only = ret_dt_raw[:10]
    ret_dt_16 = ret_dt_raw[:16]
    ret_al = str(row.get("Ret Airline") or "").strip().lower()

    route_key = f"{outbound}|{out_date_only}|{ret_leg}|{ret_date_only}"
    exact_key = f"{outbound}|{out_dt_16}|{out_al}|{ret_leg}|{ret_dt_16}|{ret_al}"
    return route_key, exact_key


def save_result_snapshot(
    conn: sqlite3.Connection,
    name: str,
    tab_source: str,
    rows: list[dict],
    origins: list[str] | None = None,
    dests: list[str] | None = None,
    dep_from: str = "",
    dep_to: str = "",
    ret_from: str = "",
    ret_to: str = "",
    created_at_override: str | None = None,
) -> int:
    """Persist a deliberate result table snapshot into saved_snapshots + snapshot_items."""
    now_utc = created_at_override or datetime.now(timezone.utc).isoformat()
    clean_origins = ",".join(normalize_iata_list(origins or []))
    clean_dests = ",".join(normalize_iata_list(dests or []))

    # Infer origins/dests from rows if not explicitly supplied
    if not clean_origins or not clean_dests:
        obs_orig: list[str] = []
        obs_dest: list[str] = []
        for r in rows:
            ob = str(r.get("Outbound") or "").replace("→", "->")
            if "->" in ob:
                p0, p1 = ob.split("->", 1)
                obs_orig.append(p0.strip())
                obs_dest.append(p1.strip())
        if not clean_origins:
            clean_origins = ",".join(normalize_iata_list(obs_orig))
        if not clean_dests:
            clean_dests = ",".join(normalize_iata_list(obs_dest))

    valid_items: list[tuple] = []
    prices: list[float] = []
    for r in rows:
        raw_total = r.get("Total EUR") if r.get("Total EUR") is not None else r.get("Price EUR")
        try:
            total_val = round(float(raw_total), 2)
        except (TypeError, ValueError):
            continue
        if total_val <= 0:
            continue

        def _opt_float(v):
            if v is None or v == "":
                return None
            try:
                fv = float(v)
                return None if fv != fv else round(fv, 2)  # guard NaN
            except (TypeError, ValueError):
                return None

        def _opt_int(v):
            if v is None or v == "":
                return None
            try:
                fv = float(v)
                return None if fv != fv else int(round(fv))
            except (TypeError, ValueError):
                return None

        route_key, exact_key = _make_snapshot_keys(r)
        prices.append(total_val)
        valid_items.append((
            route_key,
            exact_key,
            total_val,
            _opt_float(r.get("Out EUR")),
            _opt_float(r.get("Ret EUR")),
            str(r.get("Outbound") or "").strip(),
            str(r.get("Out Date") or "").strip(),
            str(r.get("Out Airline") or "").strip(),
            str(r.get("Return") or "").strip(),
            str(r.get("Ret Date") or "").strip(),
            str(r.get("Ret Airline") or "").strip(),
            _opt_int(r.get("Nights")),
            str(r.get("Stops") or "").strip(),
            str(r.get("Duration") or "").strip(),
            str(r.get("Source") or "").strip(),
        ))

    min_price = min(prices) if prices else None
    clean_name = (name or "").strip()
    if not clean_name:
        ts_short = now_utc[:16].replace("T", " ")
        clean_name = f"{clean_origins or '?'}->{clean_dests or '?'} ({ts_short} UTC)"

    cur = conn.execute(
        """INSERT INTO saved_snapshots (
               name, tab_source, origins, dests,
               dep_from, dep_to, ret_from, ret_to,
               row_count, min_price, created_at
           ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            clean_name,
            tab_source,
            clean_origins,
            clean_dests,
            str(dep_from or ""),
            str(dep_to or ""),
            str(ret_from or ""),
            str(ret_to or ""),
            len(valid_items),
            min_price,
            now_utc,
        ),
    )
    snap_id = int(cur.lastrowid)

    if valid_items:
        conn.executemany(
            """INSERT INTO snapshot_items (
                   snapshot_id, route_key, exact_key,
                   total_eur, out_eur, ret_eur,
                   outbound, out_date, out_airline,
                   return_leg, ret_date, ret_airline,
                   nights, stops, duration, source
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            [(snap_id, *it) for it in valid_items],
        )

    conn.commit()
    return snap_id


def list_result_snapshots(conn: sqlite3.Connection) -> list[dict]:
    """Return all saved Price Watch snapshots ordered newest first."""
    cur = conn.execute(
        """SELECT id, name, tab_source, origins, dests,
                  dep_from, dep_to, ret_from, ret_to,
                  row_count, min_price, created_at
           FROM saved_snapshots
           ORDER BY created_at DESC, id DESC"""
    )
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, row)) for row in cur.fetchall()]


def get_snapshot_items(conn: sqlite3.Connection, snapshot_id: int) -> list[dict]:
    """Return saved snapshot rows formatted with standard UI column names."""
    cur = conn.execute(
        """SELECT route_key, exact_key, total_eur, out_eur, ret_eur,
                  outbound, out_date, out_airline,
                  return_leg, ret_date, ret_airline,
                  nights, stops, duration, source
           FROM snapshot_items
           WHERE snapshot_id = ?
           ORDER BY total_eur ASC, id ASC""",
        (int(snapshot_id),),
    )
    rows: list[dict] = []
    for r in cur.fetchall():
        rows.append({
            "_route_key": r[0],
            "_exact_key": r[1],
            "Total EUR": r[2],
            "Out EUR": r[3],
            "Ret EUR": r[4],
            "Outbound": r[5],
            "Out Date": r[6],
            "Out Airline": r[7],
            "Return": r[8],
            "Ret Date": r[9],
            "Ret Airline": r[10],
            "Nights": r[11],
            "Stops": r[12],
            "Duration": r[13],
            "Source": r[14],
        })
    return rows


def delete_result_snapshot(conn: sqlite3.Connection, snapshot_id: int) -> None:
    """Delete a saved snapshot and all of its items."""
    conn.execute("DELETE FROM snapshot_items WHERE snapshot_id = ?", (int(snapshot_id),))
    conn.execute("DELETE FROM saved_snapshots WHERE id = ?", (int(snapshot_id),))
    conn.commit()


def compare_with_snapshot(
    current_rows: list[dict],
    baseline_items: list[dict],
    lang: str = "EN",
) -> list[dict]:
    """Compare current result rows against an earlier snapshot to compute price deltas.

    Matching precedence:
      1. Exact itinerary match (`exact_key`: same route, dep times & carriers).
      2. Route + date match (`route_key`: cheapest baseline offer on the same route & dates).

    Adds `Prev EUR`, `Delta EUR`, and human-readable `Price Watch` status (`€-15.00 cheaper`,
    `€+22.00 more expensive`, `€0.00 unchanged`, or `NEW`).
    """
    is_pl = lang == "PL"
    by_exact: dict[str, float] = {}
    by_route: dict[str, float] = {}

    for b in baseline_items:
        try:
            b_price = round(float(b.get("Total EUR") if b.get("Total EUR") is not None else b.get("total_eur")), 2)
        except (TypeError, ValueError):
            continue
        r_key = b.get("_route_key")
        e_key = b.get("_exact_key")
        if not r_key or not e_key:
            r_key, e_key = _make_snapshot_keys(b)
        if e_key not in by_exact or b_price < by_exact[e_key]:
            by_exact[e_key] = b_price
        if r_key not in by_route or b_price < by_route[r_key]:
            by_route[r_key] = b_price

    annotated: list[dict] = []
    for row in current_rows:
        out_row = {k: v for k, v in row.items() if not str(k).startswith("_")}
        raw_cur = out_row.get("Total EUR") if out_row.get("Total EUR") is not None else out_row.get("Price EUR")
        try:
            cur_price = round(float(raw_cur), 2)
        except (TypeError, ValueError):
            cur_price = None

        r_key, e_key = _make_snapshot_keys(out_row)
        prev_price = by_exact.get(e_key)
        match_note = ""
        if prev_price is None and r_key in by_route:
            prev_price = by_route[r_key]
            match_note = " [route]" if not is_pl else " [trasa]"

        if cur_price is None or prev_price is None:
            prev_val = None
            delta_val = None
            status_txt = "NOWY" if is_pl else "NEW"
        else:
            prev_val = prev_price
            delta_val = round(cur_price - prev_price, 2)
            if delta_val < -0.005:
                lbl = "taniej" if is_pl else "cheaper"
                status_txt = f"€{delta_val:+.2f} ({lbl}){match_note}"
            elif delta_val > 0.005:
                lbl = "drożej" if is_pl else "more expensive"
                status_txt = f"€{delta_val:+.2f} ({lbl}){match_note}"
            else:
                lbl = "bez zmian" if is_pl else "unchanged"
                status_txt = f"€0.00 ({lbl}){match_note}"

        ordered: dict = {}
        if "Total EUR" in out_row:
            ordered["Total EUR"] = out_row["Total EUR"]
        ordered["Prev EUR"] = prev_val
        ordered["Delta EUR"] = delta_val
        ordered["Price Watch"] = status_txt
        for k, v in out_row.items():
            if k != "Total EUR":
                ordered[k] = v
        annotated.append(ordered)

    return annotated


# ---------------------------------------------------------------------------
# Subset & Range Coverage Optimization (Set Inclusion Cache)
# ---------------------------------------------------------------------------
def get_covered_kiwi_dates(
    conn: sqlite3.Connection,
    orig: str,
    dest: str,
    req_nmin: int,
    req_nmax: int,
    ttl_hours: float = 24,
    is_mock: bool = False,
    req_ret_from: str | None = None,
    req_ret_to: str | None = None,
    direct_only: bool = False,
) -> set[str]:
    """Return set of YYYY-MM-DD dates already covered in valid Kiwi cache for orig->dest."""
    orig_clean = normalize_iata_code(orig)
    dest_clean = normalize_iata_code(dest)
    cur = conn.execute(
        "SELECT params_json, fetched_at FROM query_cache WHERE provider = ? AND is_mock = ?",
        ("mock" if is_mock else "kiwi_mcp", 1 if is_mock else 0),
    )
    now_utc = datetime.now(timezone.utc)
    ttl_delta = timedelta(hours=float(ttl_hours))
    covered: set[str] = set()

    for params_str, fetched_str in cur.fetchall():
        try:
            fetched_dt = _parse_utc_dt(fetched_str)
            if fetched_dt is None or now_utc - fetched_dt >= ttl_delta:
                continue
            p = json.loads(params_str)
            if normalize_iata_code(p.get("flyFrom", "")) != orig_clean or normalize_iata_code(p.get("flyTo", "")) != dest_clean:
                continue
            c_nmin = int(p.get("nmin", 1))
            c_nmax = int(p.get("nmax", 14))
            if c_nmin > req_nmin or c_nmax < req_nmax:
                continue

            cached_direct = p.get("direct_only", False)
            if not direct_only and cached_direct is True:
                continue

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
    ttl_hours: float = 24,
    is_mock: bool = False,
    req_ret_from: str | None = None,
    req_ret_to: str | None = None,
    direct_only: bool = False,
) -> tuple[str, str] | None:
    """Compute uncovered departure subrange for Kiwi MCP (None when 100% covered)."""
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
    ttl_hours: float | None = None,
) -> list[dict]:
    """Query flights table by airports, dates, and optional TTL freshness window.

    Deduplicates overlapping offers from multiple cached chunks by preferring the
    freshest fetched_at timestamp first (preventing stale historical offers from
    overriding current prices), breaking same-batch ties by lowest price_eur.
    """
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

    cutoff_dt: datetime | None = None
    if ttl_hours is not None and ttl_hours > 0:
        cutoff_dt = datetime.now(timezone.utc) - timedelta(hours=float(ttl_hours))
        conds.append("fetched_at >= ?")
        params.append(cutoff_dt.isoformat())

    sql = f"SELECT * FROM flights WHERE {' AND '.join(conds)} ORDER BY fetched_at DESC, price_eur ASC"
    cur = conn.execute(sql, params)
    columns = [desc[0] for desc in cur.description]
    merged_rows = [_merge_row_with_raw_json(dict(zip(columns, row))) for row in cur.fetchall()]

    if cutoff_dt is not None:
        fresh_rows = []
        for r in merged_rows:
            f_dt = _parse_utc_dt(r.get("fetched_at"))
            if f_dt is None or f_dt >= cutoff_dt:
                fresh_rows.append(r)
        merged_rows = fresh_rows

    # Freshness-first deduplication per exact flight signature
    seen: dict[tuple, tuple[datetime | None, dict]] = {}
    for r in merged_rows:
        sig = (
            str(r.get("provider") or ""),
            str(r.get("direction") or ""),
            str(r.get("orig_airport") or ""),
            str(r.get("dest_airport") or ""),
            str(r.get("flight_date") or "")[:10],
            str(r.get("departure_time") or r.get("outbound_dep_time") or ""),
            str(r.get("flight_no") or r.get("outbound_flight_no") or ""),
            str(r.get("return_orig_airport") or r.get("return_orig") or ""),
            str(r.get("return_dest_airport") or r.get("return_dest") or ""),
            str(r.get("return_date") or "")[:10],
            str(r.get("return_dep_time") or ""),
            str(r.get("return_flight_no") or ""),
        )
        r_dt = _parse_utc_dt(r.get("fetched_at"))
        if sig not in seen:
            seen[sig] = (r_dt, r)
        else:
            prev_dt, prev_r = seen[sig]
            # If timestamps differ by > 2s, keep the fresher fetch; otherwise keep lower price
            if r_dt and prev_dt and abs((r_dt - prev_dt).total_seconds()) > 2.0:
                if r_dt > prev_dt:
                    seen[sig] = (r_dt, r)
            else:
                if float(r.get("price_eur", 999999)) < float(prev_r.get("price_eur", 999999)):
                    seen[sig] = (r_dt, r)

    deduped = [pair[1] for pair in seen.values()]
    deduped.sort(key=lambda x: float(x.get("price_eur", 999999)))
    return deduped
