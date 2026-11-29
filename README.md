# FlightMatcher — Multi-Engine Flight Search, Kiwi MCP & SerpApi Google Flights SQLite Matcher

![Version v1.0.0](https://img.shields.io/badge/Version-v1.0.0-2563EB)
![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-blue)
![Streamlit](https://img.shields.io/badge/UI-Streamlit-FF4B4B)
![SQLite](https://img.shields.io/badge/Database-SQLite3-003B57)
![Kiwi MCP](https://img.shields.io/badge/MCP-Kiwi.com%20SSE-00A991)
![SerpApi](https://img.shields.io/badge/API-SerpApi%20Google%20Flights-4285F4)

**FlightMatcher (`v1.0.0`)** is a local-first Python 3.12 & Streamlit multi-engine flight search radar, airfare history tracker, and combinatorial SQLite one-way flight matcher. It integrates the **Kiwi.com MCP Server (Model Context Protocol JSON-RPC 2.0 over SSE)** and the **SerpApi Google Flights API** with a persistent **local SQLite3 caching & analytics engine** to discover cheap round-trip, virtual-interlining, and open-jaw itineraries across metropolitan sibling airports—either per engine or merged into a unified, cross-engine deduplicated view.

---

## System Architecture & Data Flow

```mermaid
flowchart TD
    UI["Streamlit UI (3 Synced Tabs: Kiwi MCP · Exact + SQL Matcher · Combined + Read-Only SQL Console)"]
    SAFE["Safety Circuit Breaker (engine/safety.py: Module MOCK_MODE=True · UI LIVE API Toggle · MAX_RETRIES=0 · Cap=12)"]
    PLAN["Incremental & Superset Cache Planner (engine/db.py: compute_uncovered_kiwi_range · is_serpapi_query_covered · is_cache_valid)"]

    KIWI["Kiwi.com MCP Server (providers/kiwi_mcp.py: JSON-RPC 2.0 over Streamable HTTP / SSE)"]
    SERP["SerpApi Google Flights REST API (providers/serpapi_client.py: 6x6 IATA Airport Chunking)"]
    MOCK["Deterministic Mock Provider (providers/mock_provider.py: Offline EUR Fixture Generator)"]

    DB[("SQLite3 WAL Storage Engine (data/flights.db)")]
    T_FL["flights (normalized one-way & round-trip legs + cleanup_corrupted_flights)"]
    T_QC["query_cache (SHA-256 hashes, subset coverage & negative cache result_count=0)"]
    T_PH["price_history (append-only live airfare snapshots)"]
    T_SS["saved_searches (Favorites ★ & Clean Search History + backfill/dedup)"]

    MATCH["Combinatorial SQL Self-JOIN Matcher & Cross-Engine Merger (engine/matcher.py + expand_with_metro_siblings + Kiwi+SerpApi dedup)"]
    SQLC["Read-Only SQL Console (PRAGMA query_only = ON · Region/Metro Filter · 9 Presets incl. UNION ALL)"]

    UI -->|"1. Dry-Run / Search Request"| SAFE
    SAFE -->|"2. Check Range/Subset Coverage & TTL"| PLAN
    PLAN -->|"Cache Hit / Subset Hit (0 HTTP)"| DB
    PLAN -->|"Missing Date Subrange"| KIWI
    PLAN -->|"Uncached 6x6 Airport Chunk"| SERP
    PLAN -->|"MOCK MODE Enabled"| MOCK

    KIWI -->|"Normalized Itineraries"| DB
    SERP -->|"Full Leg List (stops=None)"| DB
    MOCK -->|"is_mock = 1 Records"| DB

    DB --- T_FL
    DB --- T_QC
    DB --- T_PH
    DB --- T_SS

    T_FL -->|"SELF-JOIN & Cross-Engine Dedup"| MATCH
    MATCH -->|"Deduplicated Deals (Kiwi + SerpApi best)"| UI
    DB -->|"Direct Read-Only Analytics"| SQLC
    SQLC --> UI
```

**Execution Pipeline:**
1. **Pre-Flight Cost & Coverage Analysis:** Every query passes through the Safety Circuit Breaker (`engine/safety.py`) and Coverage Planner (`engine/db.py`). Cached Kiwi date windows and SerpApi superset/subset airport chunks are served directly from `data/flights.db` at **0 HTTP calls**.
2. **Delta Fetching:** Only uncovered date subranges (Kiwi MCP) or uncached `(origin_chunk, dest_chunk, date)` combinations (SerpApi) are dispatched—with single-shot HTTP execution (`MAX_RETRIES = 0`), live progress bars, adaptive jitter, and automatic loop abort on errors.
3. **Persistence & Snapshot Capture:** Successful responses—including empty `0`-flight days—are atomically persisted into `flights` and `query_cache`. Live fetches (`is_mock = False`) simultaneously append immutable price records to `price_history`, and actual search runs (`2. Search` / `2. Search Both`) record clean search history in `saved_searches`.
4. **Local Combinatorial Matching & Cross-Engine Deduplication:** `engine/matcher.py` joins outbound and inbound one-way segments across metropolitan sibling airports inside SQLite, while **Tab 3 (`Combined`)** merges Kiwi MCP and SerpApi deals into a single deduplicated table (`Kiwi + SerpApi (best)`). All tables support zero-API in-memory filtering, Column Value Extraction, and read-only SQL analytics.

---

## Key Engineering Features

### 1. Three Synchronized Search Tabs & Multi-Engine Deduplication

All three search tabs share a unified 4-column layout (`[2, 2, 2.5, 1.5]` — `From`, `To`, `When & stay`, `Options & Start`) with **bidirectional real-time state synchronization** (`kb_*` ↔ `ec_*` ↔ `cb_*`) across airports, origin groups, destination regions/metro groups, date ranges, night bounds, weekdays, direct-only flag, and `Reset Query`:

| Dimension | Tab 1: Kiwi MCP Flexible (`providers/kiwi_mcp.py`) | Tab 2: Exact + SQL Matcher (`providers/serpapi_client.py`) | Tab 3: Combined — Kiwi + SerpApi (`app.py` + `engine/matcher.py`) |
| :--- | :--- | :--- | :--- |
| **Protocol & Endpoint** | MCP `2025-03-26`, JSON-RPC 2.0 over Streamable HTTP / SSE (`https://mcp.kiwi.com`, tool `search-flight`) | REST JSON over HTTPS (`GET https://serpapi.com/search?engine=google_flights`) | Orchestrates **both** Kiwi MCP and SerpApi sequentially (or loads both from SQLite at 0 API) |
| **Authentication / Cost** | Keyless / free MCP endpoint (no API key required) | `SERPAPI_API_KEY` (pre-flight `/account` quota check cached 120s) | Free Kiwi MCP + optional SerpApi credits (`2. Search Both` or `3. Load from SQLite (0 API)`) |
| **Airport Batching** | Single `(flyFrom, flyTo)` IATA pair per call | Up to **6 origin × 6 destination IATA codes** per API call (`chunk_airports(airports, 6)`) | Combined Dry-Run cost breakdown showing Kiwi & SerpApi cache hits vs HTTP calls |
| **Date & Stay Model** | Wide departure & return date ranges (`dd/mm/yyyy`) + `nights_in_dst_from` / `nights_in_dst_to` | Exact departure/return dates (`YYYY-MM-DD`) filtered by weekday & stay bounds (`type=2` one-way or `type=1` round-trip) | Unified schedule bounds (`Dep FROM/TO`, `Ret FROM/TO`, min/max nights, weekdays, open-jaw return option) |
| **Result Merging** | Deduplicated Kiwi round-trip offers (`Out EUR`/`Ret EUR` tooltips & `Stops` e.g. `0+1`) | Combinatorial SQL `SELF-JOIN` one-way combos or direct round-trips | **Cross-engine deduplication** by route + date + departure time + flight signature, keeping the lowest `Total EUR` and tagging overlapping itineraries as **`Kiwi + SerpApi (best)`** |
| **Best Engineering Use** | Broad multi-week reconnaissance to locate cheap travel windows at 0 SerpApi credits | High-precision multi-airport one-way scraping for virtual interlining & open-jaw matching | Single-pane price comparison across Kiwi and Google Flights with automatic best-fare selection |

### 2. Bilingual EN/PL Country & Airport Discovery (`config.py`)

FlightMatcher ships with an offline dictionary of **150+ European and regional airports** (`AIRPORT_CITY_NAMES`, `CITY_PL_TO_EN`, `AIRPORT_COUNTRIES`, `ORIGIN_GROUPS`, `DESTINATION_REGIONS`, `METRO_GROUPS`):

- **Country-Aware Multiselect (`City, Country (IATA)`):** Airport dropdowns format labels via `get_country_name(code, lang)` in both English and Polish (e.g., `Hurghada, Egypt (HRG)` / `Hurghada, Egipt (HRG)`, `Rome Fiumicino, Italy (FCO)` / `Rzym Fiumicino, Włochy (FCO)`), allowing instant filtering by country name (`Egypt` / `Egipt`, `Italy` / `Włochy`, `Spain` / `Hiszpania`) directly inside Streamlit multiselect boxes.
- **Strict ASCII IATA & Reverse City Normalization (`normalize_iata_code` / `normalize_iata_list`):** Automatically resolves formatted dropdown labels, Polish or English city names (`"Krakow"` → `"KRK"`, `"Kos"` → `"KGS"`), and comma-separated manual inputs into clean 3-letter ASCII IATA codes while rejecting non-ASCII tokens.

### 3. Combinatorial SQLite One-Way Matcher & Open-Jaw Metro Expansion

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
- **Pre-`LIMIT` SQL Filtering & LIVE/MOCK Isolation:** Stay length (`CAST(julianday(r.flight_date) - julianday(o.flight_date) AS INTEGER)` between `min_nights` and `max_nights`), combined budget (`(o.price_eur + r.price_eur) <= max_price_eur`), destination airports, outbound/return date windows, weekday constraints, `stops = 0` (`direct_only`), and `o.is_mock = r.is_mock` are all evaluated **inside SQL before `ORDER BY total_eur ASC LIMIT 5000`**, preventing high-priced rows from crowding out valid bargains and guaranteeing LIVE legs never mix with MOCK legs.
- **Deduplication & Post-SQL Filters:** Results support bilingual EN/PL weekday lists (`Mon..Sun` / `Pn..Nd`) and carrier substrings, are deduplicated by full route + flight signature `(out_orig, out_dest, out_date, out_dep_time, out_flight_no, ret_orig, ret_dest, ret_date, ret_dep_time, ret_flight_no)` keeping the lowest `total_eur`, and are truncated to the top **500** itineraries.

### 4. Incremental Date-Range, Superset/Subset Airport & Negative Caching

`engine/db.py` minimizes redundant API calls through three complementary caching strategies:

- **SerpApi Superset/Subset Airport Inclusion Cache (`is_serpapi_query_covered`):** If a wider query (e.g., `KRK,KTW,WAW,WMI,LCJ,GDN` → `BGY,MXP,FCO,CIA`) was already fetched within the active TTL, narrowing the search to any airport subset (e.g., `KRK,KTW` → `FCO`) on the same date and mode (`type=1`/`type=2`) triggers a **100% cache hit (`0 HTTP`)** across both Dry-Run and Search in Tab 2 and Tab 3, reading matching legs directly from SQLite.
- **Set-Inclusion & Range-Diffing for Kiwi MCP (`get_covered_kiwi_dates` / `compute_uncovered_kiwi_range`):** Inspects active `query_cache` entries (matching route, stay range coverage, return window coverage, and `direct_only` compatibility) and computes the exact set difference of uncovered departure days. If Feb 5–7 is already cached, querying Feb 5–6 makes **0 HTTP calls**, and querying Feb 5–8 fetches **only Feb 8** (`("2027-02-08", "2027-02-08")`) before assembling the full dataset from SQLite.
- **Deterministic Query Hashing & Negative Caching (`compute_query_hash` / `is_cache_valid`):** Every query is keyed by a deterministic 16-char SHA-256 digest of `(provider, sorted_params, currency="EUR", adapter="v1")`. Successful API calls returning `0` flights are explicitly stored in `query_cache` with `result_count = 0` (negative caching) so empty dates are not re-queried until TTL expiry (default **72h**, configurable `1–336h`). Network and protocol errors raise exceptions and are **never** cached.
- **Zero-Credit Local Direct-Flight Filtering:** SerpApi requests intentionally fetch the full result set (`stops=None`) and cache all returned legs. Toggling **Direct only** filters `stops = 0` locally in SQLite and Pandas at **0 extra API credits**, while the **`3. Load from SQLite (0 API)`** button lets you re-query and re-match all cached data completely offline.

### 5. Longitudinal Airfare Tracking (`price_history`), Favorites (`★`) & Clean Search History (`saved_searches`)

- **Immutable Airfare Snapshots (`price_history`):** Whenever live flights (`is_mock = False`) are persisted via `db.store_flights(...)`, FlightMatcher automatically inserts append-only price snapshots into `price_history` (`provider`, `direction`, `orig_airport`, `dest_airport`, `flight_date`, `return_date`, `airline`, `flight_no`, `price_eur`, `fetched_at`).
- **Favorites (`★`) & Clean Local Search History (`saved_searches`):**
  - Unified sidebar panel (**`★ Favorites & Search History`**) with `All` / `Kiwi` / `Exact` tabs, clickable profile table, parameter preview, and one-click **`Load & Match from SQLite (0 API)`**.
  - **Clean History Policy:** Automatic history entries (`HIST`, `is_favorite = 0`, max 25 per tab) are saved **exclusively when clicking `2. Search` / `2. Search Both`**—never during `1. Dry-Run`, `3. Load from SQLite (0 API)`, or sidebar profile loads. Pinned favorites (`★ FAV`, `is_favorite = 1`) are created explicitly via **`★ Add to Favorites`** / **`★ Save current criteria to Favorites`**.
  - **Historical Backfill & Cross-Tab Deduplication:** On schema initialization, `backfill_saved_searches_from_cache(conn)` reconstructs historical search profiles from existing `query_cache` entries (without evicting newer user history), and `deduplicate_saved_search_history(conn)` removes duplicate non-favorite `HIST` entries sharing identical core criteria across tabs while always preserving `★ FAV` rows.
- **Safe Cache Clearing & Data Sanitization:** Clearing the working cache via `db.clear_cache()` wipes only `flights` and `query_cache`—**preserving both `price_history` and `saved_searches` indefinitely**. Additionally, `db.cleanup_corrupted_flights(conn)` runs automatically on schema startup (and on demand via the sidebar **`Sanitize Incomplete DB Rows`** button) to purge incomplete/zero-price/corrupted records while strictly preserving valid One-Way (`outbound` / `inbound`) legs.

### 6. API Quota Safety & Circuit Breakers (`engine/safety.py`)

FlightMatcher enforces defense-in-depth safeguards against accidental API credit exhaustion:

- **UI LIVE Mode vs. Module-Level Safety Default:** `engine/safety.py` keeps **`MOCK_MODE = True`** at module level so offline scripts and automated tests never trigger live HTTP traffic by accident. The interactive Streamlit UI (`app.py`) boots directly in **`Mode: LIVE API`** (`mock_mode = False`) for immediate productivity, with a prominent **`MOCK MODE`** toggle in the top header bar to switch to deterministic zero-HTTP fixtures at any time.
- **Dry-Run Cost Preview & Live Quota Refresh:** Computes exact cache hits (including SerpApi subset hits and Kiwi range coverage), uncovered date subranges, airport chunks, required HTTP calls, and projected remaining SerpApi credits (`available`, `cost`, `remaining_after = max(0, left - http_needed)`) before any request is dispatched; after live SerpApi fetches (`http_sent > 0`), the cached `/account` balance is immediately invalidated so the sidebar counter updates right away.
- **Strict Backend Caps & Zero Retries:** `MAX_RETRIES = 0` (no blind retry storms on 4xx/5xx/timeouts) and `HARD_MAX_CALLS_PER_SEARCH = 12` (UI slider `1..12` can lower the cap, never raise it, with explicit risky warnings at `>= 5` calls).
- **Credential Redaction (`_redact_api_key`):** All HTTP and network exceptions are sanitized via regex (`api_key=***`) before surfacing in UI warnings or logs.
- **Fail-Fast Loop Guards & Concurrency Lock:** `st.session_state.search_running` prevents overlapping searches, SerpApi fetch loops abort immediately upon `safety.APIError`, and Kiwi MCP aborts after 2 consecutive request errors.

---

## SQLite Database Schema (`data/flights.db`)

SQLite is initialized in Write-Ahead Logging mode (`PRAGMA journal_mode=WAL`) with `PRAGMA foreign_keys=ON`.

| Table | Purpose | Key Columns | Indexes |
| :--- | :--- | :--- | :--- |
| **`flights`** | Normalized one-way (`outbound` / `inbound`) and `roundtrip` flight records from all providers (auto-sanitized via `cleanup_corrupted_flights`) | `id` (PK), `provider`, `direction`, `orig_airport`, `dest_airport`, `orig_metro_group`, `dest_metro_group`, `flight_date`, `departure_time`, `arrival_time`, `airline`, `flight_no`, `price_eur`, `currency`, `stops`, `duration_min`, `booking_token`, `raw_json`, `query_hash`, `fetched_at`, `is_mock` | `idx_flights_query_hash(query_hash)`<br>`idx_flights_direction(direction)`<br>`idx_flights_date(flight_date)`<br>`idx_flights_metro(dest_metro_group, orig_metro_group)` |
| **`query_cache`** | Hash-based cache ledger tracking TTL freshness, Kiwi range coverage, SerpApi superset/subset airport coverage, and negative caches (`result_count = 0`) | `query_hash` (PK), `provider`, `params_json`, `result_count`, `fetched_at`, `is_mock` | Primary key index on `query_hash` |
| **`price_history`** | Append-only longitudinal airfare tracker populated only from live queries (`is_mock = 0`) and preserved across `clear_cache()` | `id` (PK), `provider`, `direction`, `orig_airport`, `dest_airport`, `flight_date`, `return_date`, `airline`, `flight_no`, `price_eur`, `fetched_at` | `idx_price_history_route(orig_airport, dest_airport, flight_date)` |
| **`saved_searches`** | Persistent Favorites (`★`) and deduplicated search history profiles (recorded on `2. Search` / `2. Search Both`, max 25 non-favorites per tab), preserved across `clear_cache()` | `id` (PK), `name`, `tab_target`, `is_favorite`, `params_json`, `query_sig`, `created_at`, `last_used_at` | `idx_saved_searches_tab(tab_target, is_favorite DESC, last_used_at DESC)` |

### Built-In Read-Only SQL Console (`PRAGMA query_only = ON`)

The expandable **SQLite Cache Database — Interactive SQL Console** provides direct analytical querying against `data/flights.db`:

- **Strict Read-Only Enforcement:** Every session executes `PRAGMA query_only = ON` at the SQLite engine level and validates that statements begin with `SELECT`, `WITH`, or `PRAGMA`.
- **Smart `raw_json` Unpacking:** Extracts `return_date`, `return_airline`, and `nights` from `raw_json` **only when at least one row contains a non-empty `return_date`**—keeping pure One-Way query tables clean without empty return columns.
- **Target Region / Metro Group Filter & Column Value Extractor:** All result tables (Tabs 1–3) and the SQL Console include a **`Target Region / Metro Group filter`** multiselect (covering all `DESTINATION_REGIONS` and `METRO: <group>` options) alongside multi-column value extraction so you can isolate deals for an entire region (e.g., `ITALY_NORTH`, `SPAIN_MAINLAND`, `METRO: ROME`) in one click.
- **One-Click Analytical Presets (9 Built-In Queries):**
  1. **All LIVE flights (cheapest first)** — sorted real-data feed (`is_mock = 0`)
  2. **Direct LIVE <= 100 EUR** — non-stop budget deals (`stops = 0 AND price_eur <= 100`)
  3. **One-Way Combos (SQL JOIN Matcher from whole DB)** — whole-DB cross-metro outbound × inbound `JOIN` (2–14 nights)
  4. **Combined Kiwi + SerpApi Deals (`UNION ALL`)** — unified cross-engine SQL view merging Kiwi MCP round-trips, SerpApi round-trips, and SerpApi One-Way Matcher combos
  5. **Route Price Stats (MIN / AVG / MAX)** — aggregated fare distribution per route and provider
  6. **Price History & Changes (`price_history`)** — snapshot counts, `MIN`/`MAX` prices, and `spread_eur` sorted by volatility
  7. **Query History (`query_cache` table)** — audit trail of hashes, hit counts, negative caches, and timestamps
  8. **Saved & Recent Searches (`saved_searches`)** — audit of pinned `★ FAV` and `HIST` search profiles
  9. **All Records (including MOCK)** — full table inspection

---

## Repository Structure

```text
.
├── .streamlit/
│   └── config.toml             # Light SaaS Slate & Blue Streamlit theme configuration
├── app.py                      # Streamlit UI: 3 synced search tabs (Kiwi MCP, Exact + SQL Matcher, Combined), EN/PL i18n, live filters, Read-Only SQL Console (9 presets)
├── config.py                   # Local IATA dictionaries (150+ airports), AIRPORT_COUNTRIES (EN/PL), ORIGIN_GROUPS, DESTINATION_REGIONS, METRO_GROUPS, metro expansion & IATA normalization helpers
├── engine/
│   ├── __init__.py             # Engine package marker
│   ├── db.py                   # SQLite3 WAL schema, SHA-256 query hashing, Kiwi range-diffing, SerpApi superset/subset coverage, negative cache, price_history, saved_searches backfill/dedup & cleanup_corrupted_flights
│   ├── matcher.py              # Combinatorial SQL SELF-JOIN matcher with metro sibling expansion, pre-LIMIT filtering, LIVE/MOCK isolation & deduplication
│   └── safety.py               # Circuit breaker: HARD_MAX_CALLS_PER_SEARCH=12, MAX_RETRIES=0, module MOCK_MODE=True, SerpApi /account check & key redaction
├── providers/
│   ├── __init__.py             # Providers package marker
│   ├── kiwi_mcp.py             # Stateful MCP JSON-RPC 2.0 / SSE client for https://mcp.kiwi.com (initialize v1.0.0 + search-flight)
│   ├── serpapi_client.py       # SerpApi google_flights parameter builder, 6-airport chunking & response normalizer
│   └── mock_provider.py        # Deterministic offline EUR flight generator for MOCK_MODE and automated testing
├── data/
│   └── flights.db              # Local SQLite3 database (auto-created at runtime; gitignored)
├── test_quick.py               # 14-suite offline unit, integration, static regression & headless Streamlit AppTest runner
├── probe_kiwi.py               # Diagnostic CLI utility to inspect Kiwi MCP handshake & tool schemas
├── test_kiwi_live.py           # Manual single-call CLI test against live Kiwi MCP
├── requirements.txt            # Python dependencies (streamlit, requests, pandas, python-dotenv)
├── .env.example                # Environment variable configuration template
├── .gitignore                  # Protects .env, .venv/, __pycache__/, and data/*.db*
├── LICENSE                     # PolyForm Noncommercial License 1.0.0
└── README.md                   # Engineering documentation (v1.0.0)
```

---

## Quick Start & Local Installation

### 1. Prerequisites

- **Python 3.12+** (tested on Linux / WSL)
- *(Optional)* A **SerpApi API Key** for live SerpApi queries in Tab 2 (`Exact + SQL Matcher`) and Tab 3 (`Combined`). Tab 1 (`Kiwi MCP Flexible`), `Load from SQLite (0 API)`, and `MOCK MODE` require no API key.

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

### 4. Run Offline Verification Suite (14 Suites incl. Headless UI AppTest)

All **14 test suites**—covering SQLite caching (including SerpApi superset/subset inclusion & Kiwi date diffing), combinatorial matcher regressions, cross-engine deduplication, history backfill/deduplication, static UI/branding guards, and headless **`streamlit.testing.v1.AppTest`** UI integration flows—run in an isolated temporary SQLite database with **zero live HTTP requests**:

```bash
.venv/bin/python test_quick.py
```

Expected output: `ALL TESTS PASSED`.

### 5. Launch FlightMatcher UI

```bash
.venv/bin/streamlit run app.py
```

Open [http://localhost:8501](http://localhost:8501) in your browser. The Streamlit UI starts in **`Mode: LIVE API`** (`mock_mode = False`) so you can search Kiwi MCP immediately or use SerpApi with your key; toggle **`MOCK MODE`** on in the top header bar whenever you want offline zero-HTTP fixture testing (note that `engine/safety.py` keeps `MOCK_MODE = True` at the module level for offline test safety).

---

## Environment Configuration (`.env`)

| Variable / Setting | Default | Scope | Description |
| :--- | :--- | :--- | :--- |
| `SERPAPI_API_KEY` *(SerpApi Key)* | `""` | `.env` / UI Sidebar | SerpApi authentication key loaded via `python-dotenv` (`SERPAPI_API_KEY`, also overridable at runtime in the sidebar). Required only for live Tab 2 / Tab 3 SerpApi (`google_flights`) requests; automatically redacted as `api_key=***` in all error messages. |
| `MOCK_MODE` | `True` (module) / `False` (UI) | `engine/safety.py` & UI Header Toggle | `engine/safety.py` defaults to `MOCK_MODE = True` at module level for safe offline scripts/tests, while `app.py` starts in **`Mode: LIVE API`** with a header **`MOCK MODE`** toggle routing searches through `providers/mock_provider.py` at zero HTTP calls. |
| `CACHE_TTL_HOURS` | `72` | UI Sidebar Slider (`1–336h`) | Validity window (hours) for SQLite `query_cache` hits, SerpApi superset/subset airport coverage, and Kiwi MCP set-inclusion date coverage before stale ranges are refreshed. |
| `HARD_MAX_CALLS_PER_SEARCH` | `12` | `engine/safety.py` (Hard Constant) | Backend circuit-breaker ceiling on live HTTP calls per search execution (`MAX_RETRIES = 0`). The UI slider (`1–12`) can lower this threshold, never exceed it. |

---

## Search Keywords & Topics

`FlightMatcher` · `Flight Search Tool` · `Kiwi.com MCP Server` · `Model Context Protocol` · `MCP Client Python` · `SerpApi Google Flights` · `SQLite Flight Matcher` · `Virtual Interlining SQL` · `Open-Jaw Flight Search` · `Airfare Price History Tracker` · `Streamlit Flight Dashboard` · `Python 3.12`

---

## License

This project is licensed under the **[PolyForm Noncommercial License 1.0.0](LICENSE)**.

You may download, run locally, and modify FlightMatcher for personal, educational, and other non-commercial purposes. Any commercial use—including paid hosting, commercial SaaS deployment, or reselling—requires prior written permission from the author.

*This software is provided "as is", without warranty of any kind.*
