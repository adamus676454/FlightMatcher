# FlightMatcher — Multi-Engine Flight Search, Kiwi MCP & SerpApi Google Flights SQLite Matcher

![Version v1.0.0](https://img.shields.io/badge/Version-v1.0.0-2563EB)
![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-blue)
![Streamlit](https://img.shields.io/badge/UI-Streamlit-FF4B4B)
![SQLite](https://img.shields.io/badge/Database-SQLite3-003B57)
![Kiwi MCP](https://img.shields.io/badge/MCP-Kiwi.com%20SSE-00A991)
![SerpApi](https://img.shields.io/badge/API-SerpApi%20Google%20Flights-4285F4)

**FlightMatcher (`v1.0.0`)** is a local-first Python 3.12 & Streamlit multi-engine flight search radar, **Price Watch snapshot comparator**, and combinatorial SQLite one-way flight matcher. It integrates the **Kiwi.com MCP Server (Model Context Protocol JSON-RPC 2.0 over SSE)** and the **SerpApi Google Flights API** with a fast **local SQLite3 WAL caching & analytics engine** to discover cheap round-trip, virtual-interlining, and open-jaw itineraries across European, UK/Irish, Nordic, Mediterranean, Caucasus, and Middle Eastern low-cost airports.

---

## System Architecture & Data Flow

```mermaid
flowchart TD
    UI["Streamlit UI (3 Synced Tabs: Kiwi MCP · Exact + SQL Matcher · Combined + Price Watch + Read-Only SQL Console)"]
    SAFE["Safety Circuit Breaker (engine/safety.py: Module MOCK_MODE=True · UI LIVE API Toggle · MAX_RETRIES=0 · Cap=50 + Kiwi Risk Guard)"]
    PLAN["Incremental & Superset Cache Planner (engine/db.py: compute_uncovered_kiwi_range · is_serpapi_query_covered · TTL Enforcement)"]

    KIWI["Kiwi.com MCP Server (providers/kiwi_mcp.py: JSON-RPC 2.0 over Streamable HTTP / SSE + Leg Durations)"]
    SERP["SerpApi Google Flights REST API (providers/serpapi_client.py: 6x6 IATA Airport Chunking + Durations)"]
    MOCK["Deterministic Mock Provider (providers/mock_provider.py: Offline EUR Fixture Generator)"]

    DB[("SQLite3 WAL Storage Engine (data/flights.db · One-Time Per-Process Init)")]
    T_FL["flights (ephemeral working cache: route-date superseding + TTL filtering)"]
    T_QC["query_cache (SHA-256 hashes, subset coverage & negative cache result_count=0)"]
    T_PH["price_history (append-only live airfare snapshots)"]
    T_SS["saved_searches (Favorites ★ & Clean Search History — decoupled from query_cache)"]
    T_PW["saved_snapshots & snapshot_items (Deliberate Price Watch Baselines & Delta Comparison)"]

    MATCH["Combinatorial SQL Self-JOIN Matcher & Cross-Engine Merger (engine/matcher.py: Durations, Strict Exclusions & Freshness Priority)"]
    SQLC["Read-Only SQL Console (PRAGMA query_only = ON · Region/Metro Filter · 10 Presets)"]

    UI -->|"1. Dry-Run / Search Request"| SAFE
    SAFE -->|"2. Check Range/Subset Coverage & TTL"| PLAN
    PLAN -->|"Cache Hit / Subset Hit (0 HTTP)"| DB
    PLAN -->|"Missing Date Subrange"| KIWI
    PLAN -->|"Uncached 6x6 Airport Chunk"| SERP
    PLAN -->|"MOCK MODE Enabled"| MOCK

    KIWI -->|"Normalized Itineraries + Durations"| DB
    SERP -->|"Full Leg List (stops=None) + Durations"| DB
    MOCK -->|"is_mock = 1 Records"| DB

    DB --- T_FL
    DB --- T_QC
    DB --- T_PH
    DB --- T_SS
    DB --- T_PW

    T_FL -->|"Freshness-First SELF-JOIN & Dedup"| MATCH
    MATCH -->|"Active-Airport Filtered Deals + Price Watch Deltas"| UI
    DB -->|"Direct Read-Only Analytics"| SQLC
    SQLC --> UI
```

---

## Key Engineering Features

### 1. Three Synchronized Search Tabs & Multi-Engine Deduplication

All three search tabs share a unified 4-column layout (`[2, 2, 2.5, 1.5]`) with **bidirectional real-time state synchronization** (`kb_*` ↔ `ec_*` ↔ `cb_*`) and strict live filtering by the currently active origin and destination multiselects:

| Dimension | Tab 1: Kiwi MCP Flexible (`providers/kiwi_mcp.py`) | Tab 2: Exact + SQL Matcher (`providers/serpapi_client.py`) | Tab 3: Combined — Kiwi + SerpApi (`app.py` + `engine/matcher.py`) |
| :--- | :--- | :--- | :--- |
| **Protocol & Endpoint** | MCP `2025-03-26`, JSON-RPC 2.0 over Streamable HTTP / SSE (`https://mcp.kiwi.com`, tool `search-flight`) | REST JSON over HTTPS (`GET https://serpapi.com/search?engine=google_flights`) | Orchestrates **both** Kiwi MCP and SerpApi sequentially (or loads both from SQLite at 0 API) |
| **Authentication / Cost** | Keyless / free MCP endpoint (no API key required; rate-limit risk warning at `>= 15` HTTP calls) | `SERPAPI_API_KEY` (pre-flight `/account` quota check cached 120s; supports up to `50` calls/search) | Free Kiwi MCP + optional SerpApi credits (`2. Search Both` or `3. Load from SQLite (0 API)`) |
| **Airport Batching** | Single `(flyFrom, flyTo)` IATA pair per call | Up to **6 origin × 6 destination IATA codes** per API call (`chunk_airports(airports, 6)`) | Combined Dry-Run cost breakdown showing Kiwi & SerpApi cache hits vs HTTP calls |
| **Schedule, Stops & Durations** | Wide departure & return date ranges + leg & total durations (`2h 15m + 2h 05m (4h 20m)`) + departure/arrival times | Exact dates filtered by weekday & stay bounds + propagated `out_duration_min` / `ret_duration_min` / `total_duration_min` | Cross-engine deduplication keeping lowest `Total EUR` (`Kiwi + SerpApi (best)`) + local filters for **Max stops / leg** & **Max leg duration** |

### 2. Tactical 3–8 Airport Regions, UK/Ireland/Nordic LCC Hubs & Custom CSV (`config.py`)

- **Granular Destination Regions (`3–8` Airports Each):** All 43 `DESTINATION_REGIONS` presets contain **3 to 7 low-cost airports** so virtually every region maps cleanly to **1 single SerpApi chunk (`<= 6` airports)**, covering Italy (6 sub-regions), Spain & Portugal, France/Benelux/Alpine, **UK Scotland & North** (`EDI`, `GLA`, `PIK`, `ABZ`, `NCL`, `BFS`), **UK Midlands/North** (`MAN`, `LPL`, `BHX`, `EMA`, `LBA`), **UK London & South** (`STN`, `LTN`, `LGW`, `BRS`, `BOH`), **Ireland** (`DUB`, `SNN`, `ORK`, `NOC`, `KIR`), **Norway West/Fjords** (`SVG`, `BGO`, `TRD`, `AES`, `HAU`, `TOS`), **Sweden/Denmark/Finland/Baltics** (`ARN`, `NYO`, `GOT`, `MMX`, `CPH`, `BLL`, `AAR`, `HEL`, `TKU`, `RIX`, `TLL`, `KEF`), Greece, Balkans, Caucasus, Egypt, Gulf, and Maghreb.
- **Bilingual EN/PL Country & City Search:** Dropdowns display `City, Country (IATA)` in English and Polish (`get_country_name`), with ASCII-folded reverse lookup (`normalize_iata_code`).
- **Optional User-Managed Custom Airports CSV (`data/custom_airports.csv`):** Supports `iata,city_en,city_pl,country_code` (template provided in `data/custom_airports.csv.example`). Custom CSV entries become immediately searchable by IATA code, city name, and country in manual selection **without** modifying `DESTINATION_REGIONS` presets (preventing SerpApi chunk bloat).

### 3. Strict Destination Exclusion & Opt-In Metro Expansion

- **Predictable Chunk Counting (`metro_expand = False` Default):** Metro sibling auto-expansion is opt-in (`False` by default), so selecting 1 airport displays `1 airports → 1 chunk(s) of ≤6` and never jumps unexpectedly across chunk boundaries.
- **Explicit Removal Respect (`excluded_dest_airports`):** Removing an airport from a region or metro preset (e.g., removing `CIA` while keeping `FCO`) records the exclusion across both `expand_with_metro_siblings` and `matcher.match_roundtrips`, and immediately filters displayed results across all 3 tabs so removed airports never leak back in.

### 4. Ephemeral Working Cache vs. Deliberate Price Watch Snapshots

- **Clean Ephemeral Working Cache (`flights`):** `db.store_flights` supersedes older offers on the same `(provider, is_mock, direction, orig_airport, dest_airport, flight_date)` route-date across different chunk hashes (including clearing sold-out one-way dates), while `query_flights_by_criteria` and `match_roundtrips` enforce `ttl_hours` and freshness-first deduplication so stale historical prices never override fresh fetches.
- **Saved Result Snapshots / Price Watch (`saved_snapshots` + `snapshot_items`):** Completely decoupled from `flights` and preserved across `clear_cache()`. Save any tab's current results table with one click, inspect historical snapshots, and compare current offers (or newer snapshots) against any baseline snapshot with automatic `Prev EUR`, `Delta EUR`, and `Price Watch` badges (`€-15.00 (cheaper)`, `€+22.00 (more expensive)`, `€0.00 (unchanged)`, `NEW`).
- **Group-By / Cheapest Per Destination Analytics (`_group_results_df`):** Every results tab includes a bilingual **Grouping / View mode** bar supporting `All offers (no grouping)`, `Cheapest per Destination Airport (IATA)`, `Cheapest per City / Metro Area`, and `Cheapest per Destination + Dep Date` (enriched with `Destination`, `Offers` count, `Price Range` min–max/avg, and full Price Watch delta compatibility).
- **Separated `★ Favorites` & `Search History` (`saved_searches`):** Completely decoupled from `query_cache` and split into two dedicated sidebar tabs (`★ Favorites` and `Search History`) with pre-mount `on_click` loading (zero cross-query airport state leaks), individual deletion for both, one-click promotion of history entries to named Favorites, and a **Clear History** action that wipes `HIST` entries while keeping `★ Favorites` intact.

### 5. Low-Latency Per-Rerun Performance & Quota Safety (`engine/safety.py`)

- **Sub-Millisecond DB Reconnects & Event-Driven JS:** `engine/db.py` caches schema initialization per database path (`_INITIALIZED_DBS`), `_inject_calendar_locale_sync` uses an event-driven `MutationObserver` with zero `setInterval` polling, and live HTTP loops sleep **only between requests** (zero delay after the final request).
- **50-Request Cap with Kiwi MCP Risk Guard:** `HARD_MAX_CALLS_PER_SEARCH = 50` (`DEFAULT_MAX_CALLS_PER_SEARCH = 12`, `MAX_RETRIES = 0`, module-level `MOCK_MODE = True` for offline tests while `app.py` boots in `Mode: LIVE API`). Pushing the slider to `>= 15–20` triggers prominent **`VERY RISKY`** warnings explaining Kiwi MCP IP rate-limit / anti-bot ban risks.

---

## SQLite Database Schema (`data/flights.db`)

| Table | Purpose | Preserved on `clear_cache()`? |
| :--- | :--- | :--- |
| **`flights`** | Ephemeral working cache of one-way & round-trip offers (route-date superseding + TTL filtering) | No (cleared) |
| **`query_cache`** | SHA-256 query freshness ledger, Kiwi range coverage, SerpApi subset coverage & negative cache | No (cleared) |
| **`price_history`** | Append-only longitudinal live airfare log | **Yes (preserved)** |
| **`saved_searches`** | Pinned `★ FAV` profiles and clean `HIST` search criteria | **Yes (preserved)** |
| **`saved_snapshots`** | Deliberate **Price Watch** snapshot headers (`name`, `origins`, `dests`, `row_count`, `min_price`, `created_at`) | **Yes (preserved)** |
| **`snapshot_items`** | Denormalized offer rows belonging to `saved_snapshots` for instant delta comparison | **Yes (preserved)** |

---

## Quick Start & Verification

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env  # Optional: add SERPAPI_API_KEY

# Run all 15 offline unit, integration, static guard & headless Streamlit AppTest suites:
.venv/bin/python test_quick.py

# Launch FlightMatcher UI on http://localhost:8501:
.venv/bin/streamlit run app.py
```

---

## License

Licensed under the **[PolyForm Noncommercial License 1.0.0](LICENSE)**. *Provided "as is", without warranty of any kind.*
