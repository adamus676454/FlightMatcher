# FlightMatcher — Multi-Engine Flight Search, Kiwi MCP & SerpApi Google Flights SQLite Matcher

![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-blue)
![Streamlit](https://img.shields.io/badge/UI-Streamlit-FF4B4B)
![SQLite](https://img.shields.io/badge/Database-SQLite3-003B57)
![Kiwi MCP](https://img.shields.io/badge/MCP-Kiwi.com%20SSE-00A991)
![SerpApi](https://img.shields.io/badge/API-SerpApi%20Google%20Flights-4285F4)

**FlightMatcher** is a local-first Python 3.12 & Streamlit multi-engine flight search radar, airfare history tracker, and combinatorial SQLite one-way flight matcher. It integrates the **Kiwi.com MCP Server (Model Context Protocol JSON-RPC 2.0 over SSE)** and the **SerpApi Google Flights API** with a persistent **local SQLite3 caching & analytics engine** to discover cheap round-trip, virtual-interlining, and open-jaw itineraries across metropolitan sibling airports.

---

## System Architecture & Data Flow

```mermaid
flowchart TD
    UI["Streamlit UI (Tab 1: Kiwi MCP · Tab 2: Exact + SQL Matcher · Read-Only SQL Console)"]
    SAFE["Safety Circuit Breaker (engine/safety.py: MOCK_MODE=True · MAX_RETRIES=0 · Cap=12 · api_key=*** Redaction)"]
    PLAN["Incremental Coverage Planner (engine/db.py: query_cache · compute_uncovered_kiwi_range · is_cache_valid)"]

    KIWI["Kiwi.com MCP Server (providers/kiwi_mcp.py: JSON-RPC 2.0 over Streamable HTTP / SSE)"]
    SERP["SerpApi Google Flights REST API (providers/serpapi_client.py: 6x6 IATA Airport Chunking)"]
    MOCK["Deterministic Mock Provider (providers/mock_provider.py: Offline EUR Fixture Generator)"]

    DB[("SQLite3 WAL Storage Engine (data/flights.db)")]
    T_FL["flights (normalized one-way & round-trip legs)"]
    T_QC["query_cache (SHA-256 hashes & negative cache result_count=0)"]
    T_PH["price_history (append-only live airfare snapshots)"]

    MATCH["Combinatorial SQL Self-JOIN Matcher (engine/matcher.py + expand_with_metro_siblings, e.g. FCO -> CIA)"]
    SQLC["Read-Only SQL Console (PRAGMA query_only = ON · SELECT / WITH / PRAGMA · 7 Presets)"]

    UI -->|"1. Dry-Run / Search Request"| SAFE
    SAFE -->|"2. Check Coverage & TTL"| PLAN
    PLAN -->|"Cache Hit (0 HTTP)"| DB
    PLAN -->|"Missing Subrange / Uncached Date"| KIWI
    PLAN -->|"Uncached 6x6 Airport Chunk"| SERP
    PLAN -->|"MOCK_MODE = True"| MOCK

    KIWI -->|"Normalized Itineraries"| DB
    SERP -->|"Full Leg List (stops=None)"| DB
    MOCK -->|"is_mock = 1 Records"| DB

    DB --- T_FL
    DB --- T_QC
    DB --- T_PH

    T_FL -->|"SELF-JOIN Outbound x Inbound"| MATCH
    MATCH -->|"Deduplicated Top 500 Deals"| UI
    DB -->|"Direct Read-Only Analytics"| SQLC
    SQLC --> UI
```

**Execution Pipeline:**
1. **Pre-Flight Cost & Coverage Analysis:** Every query passes through the Safety Circuit Breaker (`engine/safety.py`) and Incremental Coverage Planner (`engine/db.py`). Cached date windows and hashed SerpApi chunks are served directly from `data/flights.db` at **0 HTTP calls**.
2. **Delta Fetching:** Only uncovered date subranges (Kiwi MCP) or uncached `(origin_chunk, dest_chunk, date)` combinations (SerpApi) are dispatched—with single-shot HTTP execution (`MAX_RETRIES = 0`), adaptive jitter, and automatic loop abort on errors.
3. **Persistence & Snapshot Capture:** Successful responses—including empty `0`-flight days—are atomically persisted into `flights` and `query_cache`. Live fetches (`is_mock = False`) simultaneously append immutable price records to `price_history`.
4. **Local Combinatorial Matching & Filtering:** `engine/matcher.py` joins outbound and inbound one-way segments across metropolitan sibling airports inside SQLite, while the UI provides instant zero-API in-memory filtering, Column Value Extraction, and read-only SQL analytics.

---

## Key Engineering Features

### 1. Dual-Provider Hybrid Search (Kiwi MCP + SerpApi Google Flights)

FlightMatcher pairs two complementary flight data backends in a unified local pipeline (plus a deterministic offline Mock Provider):

| Dimension | Tab 1: Kiwi.com MCP (`providers/kiwi_mcp.py`) | Tab 2: SerpApi Google Flights (`providers/serpapi_client.py`) |
| :--- | :--- | :--- |
| **Protocol & Endpoint** | Model Context Protocol (MCP `2025-03-26`), JSON-RPC 2.0 over Streamable HTTP / SSE (`https://mcp.kiwi.com`, tool `search-flight`) | REST JSON over HTTPS (`GET https://serpapi.com/search?engine=google_flights`) |
| **Authentication / Cost** | Keyless / free MCP endpoint (no API key required) | `SERPAPI_API_KEY` (pre-flight `/account` quota check cached 120s) |
| **Airport Batching** | Single `(flyFrom, flyTo)` IATA pair per call | Up to **6 origin × 6 destination IATA codes** per API call (`chunk_airports(airports, 6)`) |
| **Date & Stay Model** | Wide departure & return date ranges (`dd/mm/yyyy`) + `nights_in_dst_from` / `nights_in_dst_to` | Exact departure/return dates (`YYYY-MM-DD`) filtered by weekday & stay bounds (`type=2` one-way or `type=1` round-trip) |
| **Rate-Limit Protection** | Adaptive jitter (`1.2–2.6s`, `2.0–3.5s` after 5th call); aborts on 2 consecutive errors | Jitter (`0.4–1.1s`); fail-fast abort on first `APIError`; real-time 6-slot chunk efficiency hint |
| **Best Engineering Use** | Broad multi-week reconnaissance to locate cheap travel windows at 0 SerpApi credits | High-precision multi-airport one-way scraping for combinatorial virtual interlining & open-jaw matching |

### 2. Combinatorial SQLite One-Way Matcher & Open-Jaw Metro Expansion

`engine/matcher.py` performs a parameterized SQL `SELF-JOIN` over the local `flights` table, pairing outbound legs (`o`, `direction = 'outbound'`) with inbound legs (`r`, `direction = 'inbound'`):

- **Metropolitan Open-Jaw Pairing (`config.expand_with_metro_siblings`):** Outbound and inbound legs are joined on `o.dest_metro_group = r.orig_metro_group`. When a user selects a single destination airport (e.g., `FCO`), the matcher automatically expands return-leg origins with all sibling airports in the same metropolitan area so you can land at Rome Fiumicino (`FCO`) and fly home from Rome Ciampino (`CIA`). Built-in metropolitan groups include:
  - **ROME:** `FCO` / `CIA`
  - **MILAN:** `BGY` / `MXP` / `LIN`
  - **LONDON:** `STN` / `LTN` / `LGW`
  - **PARIS:** `CDG` / `ORY` / `BVA`
  - **STOCKHOLM:** `ARN` / `NYO`
  - **OSLO:** `OSL` / `TRF`
  - **BRUSSELS:** `CRL` / `BRU`
  - *Plus:* `VENICE` (`VCE`/`TSF`), `BARCELONA` (`BCN`/`GRO`/`REU`), `ISTANBUL` (`SAW`/`IST`), `TENERIFE` (`TFS`/`TFN`), `CYPRUS` (`PFO`/`LCA`), `SICILY_EAST` (`CTA`/`CIY`), `SICILY_WEST` (`PMO`/`TPS`), and `UAE_HUB` (`AUH`/`DXB`/`DWC`/`SHJ`).
- **Flexible Origin-Group Return:** Optionally enable `allow_different_return_airport=True` to depart from one home airport and land at another within your origin group (e.g., depart `KRK`, return to `KTW`).
- **Pre-`LIMIT` SQL Filtering:** Stay length (`CAST(julianday(r.flight_date) - julianday(o.flight_date) AS INTEGER)` between `min_nights` and `max_nights`), combined budget (`(o.price_eur + r.price_eur) <= max_price_eur`), destination airports, outbound/return date windows, `stops = 0` (`direct_only`), and `is_mock` are all evaluated **inside SQL before `ORDER BY total_eur ASC LIMIT 5000`**, preventing high-priced or out-of-scope rows from crowding out valid bargains.
- **Deduplication & Post-SQL Filters:** Results are filtered by bilingual EN/PL weekday lists (`Mon..Sun` / `Pn..Nd`) and carrier substrings, deduplicated by full route + flight signature `(out_orig, out_dest, out_date, out_dep_time, out_flight_no, ret_orig, ret_dest, ret_date, ret_dep_time, ret_flight_no)` keeping the lowest `total_eur`, and truncated to the top **500** itineraries.

### 3. Incremental Date-Range Caching & Negative Cache

`engine/db.py` minimizes redundant API calls through two complementary caching strategies:

- **Set-Inclusion & Range-Diffing for Kiwi MCP (`get_covered_kiwi_dates` / `compute_uncovered_kiwi_range`):** Instead of naive exact-key matching, FlightMatcher inspects active `query_cache` entries (matching route, stay range coverage, return window coverage, and `direct_only` compatibility) and computes the exact set difference of uncovered departure days. If Feb 5–7 is already cached, querying Feb 5–6 makes **0 HTTP calls**, and querying Feb 5–8 fetches **only Feb 8** (`("2027-02-08", "2027-02-08")`) before assembling the full dataset from SQLite.
- **Deterministic Query Hashing & Negative Caching (`compute_query_hash` / `is_cache_valid`):** Every query is keyed by a deterministic 16-char SHA-256 digest of `(provider, sorted_params, currency="EUR", adapter="v1")`. Successful API calls returning `0` flights are explicitly stored in `query_cache` with `result_count = 0` (negative caching) so empty dates are not re-queried until TTL expiry (default **72h**, configurable `1–336h`). Network and protocol errors raise exceptions and are **never** cached.
- **Zero-Credit Local Direct-Flight Filtering:** SerpApi requests intentionally fetch the full result set (`stops=None`) and cache all returned legs. Toggling **Direct only** filters `stops = 0` locally in SQLite and Pandas at **0 extra API credits**, while the **`3. Load from SQLite (0 API)`** button lets you re-query and re-match all cached data completely offline.

### 4. Longitudinal Airfare Tracking (`price_history`)

Whenever live flights (`is_mock = False`) are persisted via `db.store_flights(...)`, FlightMatcher automatically inserts append-only price snapshots into `price_history` (`provider`, `direction`, `orig_airport`, `dest_airport`, `flight_date`, `return_date`, `airline`, `flight_no`, `price_eur`, `fetched_at`). Clearing the working cache via `db.clear_cache()` wipes only `flights` and `query_cache`—**preserving `price_history` indefinitely** for longitudinal fare spread (`MAX - MIN`), minimum-fare, and price-drop analysis.

### 5. API Quota Safety & Circuit Breakers (`engine/safety.py`)

FlightMatcher enforces defense-in-depth safeguards against accidental API credit exhaustion:

- **`MOCK_MODE = True` Default:** The application boots in offline mock mode by default, generating realistic deterministic EUR fixtures with zero outbound network traffic until explicitly toggled to LIVE API mode.
- **Dry-Run Cost Preview (`1. Dry-Run`):** Computes exact cache hits, uncovered date subranges, airport chunks, and required HTTP calls—plus SerpApi remaining account credits—before any request is dispatched.
- **Strict Backend Caps & Zero Retries:** `MAX_RETRIES = 0` (no blind retry storms on 4xx/5xx/timeouts) and `HARD_MAX_CALLS_PER_SEARCH = 12` (UI slider `1..12` can lower the cap, never raise it, with explicit risky warnings at `>= 5` calls).
- **Credential Redaction (`_redact_api_key`):** All HTTP and network exceptions are sanitized via regex (`api_key=***`) before surfacing in UI warnings or logs.
- **Fail-Fast Loop Guards & Concurrency Lock:** `st.session_state.search_running` prevents overlapping searches, SerpApi fetch loops abort immediately upon `safety.APIError`, and Kiwi MCP aborts after 2 consecutive request errors.

---

## SQLite Database Schema (`data/flights.db`)

SQLite is initialized in Write-Ahead Logging mode (`PRAGMA journal_mode=WAL`) with `PRAGMA foreign_keys=ON`.

| Table | Purpose | Key Columns | Indexes |
| :--- | :--- | :--- | :--- |
| **`flights`** | Normalized one-way (`outbound` / `inbound`) and `roundtrip` flight records from all providers | `id` (PK), `provider`, `direction`, `orig_airport`, `dest_airport`, `orig_metro_group`, `dest_metro_group`, `flight_date`, `departure_time`, `arrival_time`, `airline`, `flight_no`, `price_eur`, `currency`, `stops`, `duration_min`, `booking_token`, `raw_json`, `query_hash`, `fetched_at`, `is_mock` | `idx_flights_query_hash(query_hash)`<br>`idx_flights_direction(direction)`<br>`idx_flights_date(flight_date)`<br>`idx_flights_metro(dest_metro_group, orig_metro_group)` |
| **`query_cache`** | Hash-based cache ledger tracking TTL freshness, parameter coverage, and negative caches (`result_count = 0`) | `query_hash` (PK), `provider`, `params_json`, `result_count`, `fetched_at`, `is_mock` | Primary key index on `query_hash` |
| **`price_history`** | Append-only longitudinal airfare tracker populated only from live queries (`is_mock = 0`) and preserved across `clear_cache()` | `id` (PK), `provider`, `direction`, `orig_airport`, `dest_airport`, `flight_date`, `return_date`, `airline`, `flight_no`, `price_eur`, `fetched_at` | `idx_price_history_route(orig_airport, dest_airport, flight_date)` |

### Built-In Read-Only SQL Console (`PRAGMA query_only = ON`)

The expandable **SQLite Cache Database — Interactive SQL Console** provides direct analytical querying against `data/flights.db`:

- **Strict Read-Only Enforcement:** Every session executes `PRAGMA query_only = ON` at the SQLite engine level and validates that statements begin with `SELECT`, `WITH`, or `PRAGMA`.
- **Automatic JSON Unpacking & Column Value Extractor:** Automatically extracts `return_date`, `return_airline`, and `nights` from `raw_json` when queried, formats numeric EUR columns (`%.2f €`), and supports interactive multi-column value drill-down.
- **One-Click Analytical Presets:** Ships with built-in SQL query presets covering:
  1. **All LIVE flights (cheapest first)** — sorted real-data feed (`is_mock = 0`)
  2. **Direct LIVE <= 100 EUR** — non-stop budget deals (`stops = 0 AND price_eur <= 100`)
  3. **One-Way Combos (SQL JOIN Matcher)** — whole-DB cross-metro outbound × inbound `JOIN` (2–14 nights)
  4. **Route Price Stats (MIN / AVG / MAX)** — aggregated fare distribution per route and provider
  5. **Price History & Changes (`price_history`)** — snapshot counts, `MIN`/`MAX` prices, and `spread_eur` sorted by volatility
  6. **Query History (`query_cache`)** — audit trail of hashes, hit counts, negative caches, and timestamps
  7. **All Records (including MOCK)** — full table inspection

---

## Repository Structure

```text
.
├── .streamlit/
│   └── config.toml             # Light SaaS Slate & Blue Streamlit theme configuration
├── app.py                      # Streamlit UI: Kiwi MCP tab, Exact + SQL Matcher tab, EN/PL i18n, live filters, Read-Only SQL Console
├── config.py                   # Local IATA dictionaries (150+ airports), ORIGIN_GROUPS, DESTINATION_REGIONS, METRO_GROUPS, metro expansion helpers
├── engine/
│   ├── __init__.py             # Engine package marker
│   ├── db.py                   # SQLite3 WAL schema, SHA-256 query hashing, set-inclusion date-range diffing, negative cache & price_history
│   ├── matcher.py              # Combinatorial SQL SELF-JOIN matcher with metro sibling expansion, pre-LIMIT filtering & deduplication
│   └── safety.py               # Circuit breaker: HARD_MAX_CALLS_PER_SEARCH=12, MAX_RETRIES=0, MOCK_MODE=True, SerpApi /account check & key redaction
├── providers/
│   ├── __init__.py             # Providers package marker
│   ├── kiwi_mcp.py             # Stateful MCP JSON-RPC 2.0 / SSE client for https://mcp.kiwi.com (initialize + search-flight)
│   ├── serpapi_client.py       # SerpApi google_flights parameter builder, 6-airport chunking & response normalizer
│   └── mock_provider.py        # Deterministic offline EUR flight generator for MOCK_MODE and automated testing
├── data/
│   └── flights.db              # Local SQLite3 database (auto-created at runtime; gitignored)
├── test_quick.py               # 13-suite offline unit, integration & static regression test runner
├── probe_kiwi.py               # Diagnostic CLI utility to inspect Kiwi MCP handshake & tool schemas
├── test_kiwi_live.py           # Manual single-call CLI test against live Kiwi MCP
├── requirements.txt            # Python dependencies (streamlit, requests, pandas, python-dotenv)
├── .env.example                # Environment variable configuration template
├── .gitignore                  # Protects .env, .venv/, __pycache__/, and data/*.db*
├── LICENSE                     # PolyForm Noncommercial License 1.0.0
└── README.md                   # Engineering documentation
```

---

## Quick Start & Local Installation

### 1. Prerequisites

- **Python 3.12+** (tested on Linux / WSL)
- *(Optional)* A **SerpApi API Key** for Tab 2 (`Exact + SQL Matcher`). Tab 1 (`Kiwi MCP Flexible`), `Load from SQLite (0 API)`, and `MOCK MODE` require no API key.

### 2. Create Virtual Environment & Install Dependencies

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 3. Configure Environment Variables

```bash
cp .env.example .env
# Edit .env and set your SERPAPI_API_KEY (or enter it in the Streamlit sidebar at runtime)
```

### 4. Run Offline Verification Suite

All 13 test suites run in an isolated temporary SQLite database with **zero live HTTP requests**:

```bash
.venv/bin/python test_quick.py
```

Expected output: `ALL TESTS PASSED`.

### 5. Launch FlightMatcher UI

```bash
.venv/bin/streamlit run app.py
```

Open [http://localhost:8501](http://localhost:8501) in your browser. The app starts in **`MOCK MODE`** by default; toggle **`MOCK MODE`** off in the top header bar when you are ready to run live Kiwi MCP or SerpApi queries.

---

## Environment Configuration (`.env`)

| Variable / Setting | Default | Scope | Description |
| :--- | :--- | :--- | :--- |
| `SERPAPI_API_KEY` *(SerpApi Key)* | `""` | `.env` / UI Sidebar | SerpApi authentication key loaded via `python-dotenv` (`SERPAPI_API_KEY`, also overridable at runtime in the sidebar). Required only for live Tab 2 (`google_flights`) requests; automatically redacted as `api_key=***` in all error messages. |
| `MOCK_MODE` | `True` | `engine/safety.py` & UI Toggle | Safety default that routes searches through `providers/mock_provider.py` with zero external HTTP calls until explicitly disabled in the top header bar. |
| `CACHE_TTL_HOURS` | `72` | UI Sidebar Slider (`1–336h`) | Validity window (hours) for SQLite `query_cache` hits and Kiwi MCP set-inclusion date coverage before stale ranges are refreshed. |
| `HARD_MAX_CALLS_PER_SEARCH` | `12` | `engine/safety.py` (Hard Constant) | Backend circuit-breaker ceiling on live HTTP calls per search execution (`MAX_RETRIES = 0`). The UI slider (`1–12`) can lower this threshold, never exceed it. |

---

## Search Keywords & Topics

`FlightMatcher` · `Flight Search Tool` · `Kiwi.com MCP Server` · `Model Context Protocol` · `MCP Client Python` · `SerpApi Google Flights` · `SQLite Flight Matcher` · `Virtual Interlining SQL` · `Open-Jaw Flight Search` · `Airfare Price History Tracker` · `Streamlit Flight Dashboard` · `Python 3.12`

---

## License

This project is licensed under the **[PolyForm Noncommercial License 1.0.0](LICENSE)**.

You may download, run locally, and modify FlightMatcher for personal, educational, and other non-commercial purposes. Any commercial use—including paid hosting, commercial SaaS deployment, or reselling—requires prior written permission from the author.

*This software is provided "as is", without warranty of any kind.*
