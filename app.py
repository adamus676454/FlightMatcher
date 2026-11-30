"""
FlightMatcher v1.0.0 — Local Multi-Engine Flight Search, Kiwi MCP & SerpApi Google Flights SQLite Matcher

Unified 3-tab search layout with bidirectional state sync:
  1. Kiwi MCP Flexible
  2. Exact + SQL Matcher
  3. Combined (Kiwi + SerpApi)
plus an expandable Read-Only SQLite SQL Console (9 presets).
UI starts in LIVE API mode (header toggle for MOCK MODE); engine/safety.py retains
MOCK_MODE = True at module level for offline test safety.
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import re
import time
import uuid
from datetime import datetime, timedelta, timezone

import pandas as pd
import streamlit as st
from dotenv import load_dotenv

from config import (
    AIRPORT_CITY_NAMES,
    CITY_PL_TO_EN,
    CURRENCY,
    DESTINATION_REGIONS,
    METRO_GROUPS,
    ORIGIN_GROUPS,
    expand_with_metro_siblings,
    get_city_name,
    get_country_name,
    get_metro_group,
    normalize_iata_list,
)
from engine import db, safety
from engine.matcher import match_roundtrips
from providers.mock_provider import (
    generate_mock_flights,
    generate_mock_kiwi_flights,
)
from providers import serpapi_client, kiwi_mcp

# ---------------------------------------------------------------------------
# Load .env
# ---------------------------------------------------------------------------
load_dotenv()
SERPAPI_API_KEY = os.getenv("SERPAPI_API_KEY", "")

# ---------------------------------------------------------------------------
# Page config
# ---------------------------------------------------------------------------
st.set_page_config(
    page_title="FlightMatcher — Multi-Engine Flight Search & SQL Matcher",
    page_icon=None,
    layout="wide",
)

# ---------------------------------------------------------------------------
# Modern SaaS Slate & Blue CSS (FlightMatcher)
# ---------------------------------------------------------------------------
st.markdown("""
<style>
    @import url('https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@400;500;600&family=Plus+Jakarta+Sans:wght@400;500;600;700&display=swap');

    html, body, .stApp, [data-testid="stAppViewContainer"] {
        font-family: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, sans-serif !important;
        background-color: #f8fafc !important;
        color: #0f172a !important;
    }

    [data-testid="stHeader"] {
        background-color: #ffffff !important;
        border-bottom: 1px solid #e2e8f0 !important;
    }

    [data-testid="stSidebar"] {
        background-color: #ffffff !important;
        border-right: 1px solid #e2e8f0 !important;
    }

    .block-container {
        padding-top: 2.8rem !important;
        padding-bottom: 2rem !important;
        max-width: 1440px !important;
    }

    /* Segmented Tabs */
    .stTabs [data-baseweb="tab-list"] {
        gap: 4px;
        background-color: #e2e8f0;
        padding: 4px;
        border-radius: 10px;
        width: fit-content;
    }
    .stTabs [data-baseweb="tab"] {
        padding: 7px 16px;
        font-size: 0.82rem;
        font-weight: 600;
        border-radius: 7px;
        color: #475569 !important;
        background-color: transparent !important;
        border: none !important;
    }
    .stTabs [aria-selected="true"] {
        background-color: #ffffff !important;
        color: #0f172a !important;
        box-shadow: 0 1px 2px rgba(15, 23, 42, 0.08);
    }

    /* Karty zakładek i formularzy */
    div[data-testid="stVerticalBlockBorderWrapper"] {
        background-color: #ffffff !important;
        border: 1px solid #e2e8f0 !important;
        border-radius: 12px !important;
        padding: 1rem !important;
        box-shadow: 0 1px 2px rgba(15, 23, 42, 0.03) !important;
    }

    /* Przyciski */
    .stButton > button {
        border-radius: 8px !important;
        font-weight: 600 !important;
        font-size: 0.80rem !important;
        border: 1px solid #cbd5e1 !important;
        background-color: #ffffff !important;
        color: #0f172a !important;
        transition: all 0.15s ease !important;
    }
    .stButton > button:hover {
        background-color: #f1f5f9 !important;
        border-color: #94a3b8 !important;
    }
    .stButton > button[kind="primary"] {
        background-color: #2563eb !important;
        color: #ffffff !important;
        border-color: #2563eb !important;
    }
    .stButton > button[kind="primary"]:hover {
        background-color: #1d4ed8 !important;
        border-color: #1d4ed8 !important;
    }

    /* Etykiety pól */
    .stSelectbox label, .stMultiselect label, .stDateInput label,
    .stNumberInput label, .stCheckbox label, .stRadio label, .stSlider label {
        font-size: 0.78rem !important;
        font-weight: 600 !important;
        color: #334155 !important;
    }

    /* Tabele danych */
    .stDataFrame, [data-testid="stTable"] {
        font-family: 'JetBrains Mono', monospace !important;
        font-variant-numeric: tabular-nums !important;
        font-size: 0.80rem !important;
        background-color: #ffffff !important;
        border: 1px solid #e2e8f0 !important;
        border-radius: 10px !important;
    }

    /* Expander SQL */
    div[data-testid="stExpander"] {
        background-color: #ffffff !important;
        border: 1px solid #e2e8f0 !important;
        border-radius: 12px !important;
    }
    div[data-testid="stExpander"] summary {
        font-weight: 700 !important;
        font-size: 0.88rem !important;
        color: #0f172a !important;
        background-color: #f8fafc !important;
        padding: 0.75rem 1rem !important;
    }
</style>
""", unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Weekday Constants and Index Maps
# ---------------------------------------------------------------------------
WEEKDAYS_PL = ["Pn", "Wt", "Śr", "Cz", "Pt", "Sb", "Nd"]
WEEKDAYS_EN = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
WEEKDAY_PL_TO_EN = dict(zip(WEEKDAYS_PL, WEEKDAYS_EN))
WEEKDAY_INDEX_MAP = {
    "Pn": 0, "Wt": 1, "Śr": 2, "Cz": 3, "Pt": 4, "Sb": 5, "Nd": 6,
    "Mon": 0, "Tue": 1, "Wed": 2, "Thu": 3, "Fri": 4, "Sat": 5, "Sun": 6,
}
WEEKDAY_MAP = {0: "Pn", 1: "Wt", 2: "Śr", 3: "Cz", 4: "Pt", 5: "Sb", 6: "Nd"}

def get_localized_city_name(code_or_name: str) -> str:
    raw = get_city_name(code_or_name)
    if st.session_state.get("lang", "EN") == "EN":
        return CITY_PL_TO_EN.get(raw, raw)
    return raw


# ---------------------------------------------------------------------------
# UI Translations (EN default, PL alternative)
# ---------------------------------------------------------------------------
UI_TEXT = {
    "EN": {
        "page_title": "FlightMatcher — Multi-Engine Flight Search & SQL Matcher",
        "header_subtitle": "Flexible low-cost flight radar & SQLite cache",
        "mode_mock": "Mode: Mock Data (MOCK)",
        "mode_live": "Mode: LIVE API",
        "lock_mock": "MOCK MODE",
        "settings": "Settings",
        "max_http": "Max HTTP requests / search",
        "max_http_calls": "Max HTTP requests / search",
        "cache_ttl": "Cache TTL (hours)",
        "clear_cache": "Clear SQLite Cache",
        "cache_cleared": "Cache cleared.",
        "sanitize_db": "Sanitize Incomplete DB Rows",
        "serpapi_key": "SerpApi Key",
        "api_key_help": "Or set SERPAPI_API_KEY in .env",
        "searches_left": "Remaining searches",
        "set_api_key": "Set SERPAPI_API_KEY.",
        "currency": "Currency",
        "limit": "Limit",
        "tab_b": "1. Kiwi MCP Flexible",
        "tab_c": "2. Exact + SQL Matcher",
        "tab_d": "3. Combined (Kiwi + SerpApi)",
        "tab_b_sub": "Kiwi MCP Streamable HTTP – flexible date & stay ranges with return date bounds",
        "tab_c_sub": "SerpApi google_flights + local SQL Matcher – date ranges FROM–TO, min/max nights",
        "tab_d_sub": "Unified Kiwi MCP + SerpApi (SQL Matcher & Round-Trip) — search or load both engines from SQLite into one deduplicated table",
        "from": "From",
        "to": "To",
        "origin_group": "Origin group",
        "airports": "Airports",
        "airports_label": "Airports",
        "manual_iata": "Manual (IATA)",
        "direct_only": "Direct only",
        "source": "Source",
        "region": "Region",
        "metro": "Metro",
        "target_region": "Target region",
        "metro_group": "Metro group",
        "when_stay": "When & stay",
        "dep_from": "Dep FROM",
        "dep_to": "Dep TO",
        "ret_from": "Ret FROM",
        "ret_to": "Ret TO",
        "min_nights": "Min nights",
        "max_nights": "Max nights",
        "dep_weekdays": "Departure weekdays",
        "ret_weekdays": "Return weekdays",
        "mode_cost": "Mode & Cost",
        "btn_dryrun": "1. Dry-Run",
        "btn_search": "2. Search",
        "btn_search_both": "2. Search Both",
        "btn_load_sql": "3. Load from SQLite (0 API)",
        "btn_add_favorite": "★ Add to Favorites",
        "btn_reset_query": "Reset Query",
        "allow_diff_return": "Allow return to another airport in origin group (e.g. KRK<->KTW)",
        "max_price": "Max price (€)",
        "options_start": "Options & Start",
        "select_airports_err": "Select airports.",
        "search_in_progress": "Another search in progress.",
        "no_out_dates": "No departure dates in selected range and weekdays.",
        "no_results": "No results matching criteria.",
        "schedule_filters": "Schedule filters (date ranges, nights, weekdays)",
        "flt_dep_range": "Filter Dep FROM – TO",
        "flt_ret_range": "Filter Ret FROM – TO",
        "flt_nights": "Filter Nights (Min – Max)",
        "flt_max_price": "Max price (€)",
        "flt_airports": "Destination / Airport filter (e.g. BCN, CTA)",
        "flt_region_metro": "Target Region / Metro Group filter",
        "flt_airlines": "Carriers",
        "flt_direct": "Direct flights only (0 stops)",
        "col_filter_title": "Column Value Extractor (e.g. filter only BCN, CTA in any column)",
        "col_filter_select_cols": "Select columns to filter by specific values",
        "sql_expander_title": "SQLite Cache Database — Interactive SQL Console & Quick Filters (click to expand)",
        "sql_caption": "Control the table using presets or enter your own SQL query (available tables: `flights`, `query_cache`, `price_history`, `saved_searches`).",
        "sql_editor_label": "SQL Query (SELECT / WITH / PRAGMA only — press Ctrl+Enter to run):",
        "sql_rows_displayed": "Rows displayed:",
        "preset_all_live": "All LIVE flights (cheapest first)",
        "preset_direct_100": "Direct LIVE <= 100 EUR",
        "preset_oneway_matcher": "One-Way Combos (SQL JOIN Matcher from whole DB)",
        "preset_combined_union": "Combined Kiwi + SerpApi Deals (UNION ALL)",
        "preset_price_stats": "Route Price Stats (MIN / AVG / MAX)",
        "preset_price_history": "Price History & Changes (price_history)",
        "preset_query_history": "Query History (query_cache table)",
        "preset_saved_searches": "Saved & Recent Searches (saved_searches)",
        "preset_all_records": "All Records (including MOCK)",
        "fav_panel_title": "★ Favorites & Search History (Local SQLite — 0 API)",
        "fav_tab_label": "★ Favorites",
        "hist_tab_label": "Search History",
        "fav_select_label": "Saved ★ Favorites",
        "hist_select_label": "Recent Search History",
        "fav_load_btn": "Load & Match from SQLite (0 API)",
        "fav_delete_btn": "Delete Favorite",
        "hist_delete_btn": "Delete History Item",
        "hist_clear_btn": "Clear History (keep ★ Favorites)",
        "hist_promote_btn": "★ Promote to Favorites",
        "hist_promote_name_ph": "Optional custom name for ★ Favorite",
        "fav_name_label": "Optional custom name for Favorite",
        "fav_save_btn": "★ Save current criteria to Favorites",
        "fav_empty": "No ★ Favorites saved yet for this filter.",
        "hist_empty": "Search history is empty for this filter.",
        "grp_mode_label": "Grouping / View mode",
        "grp_opt_all": "All offers (no grouping)",
        "grp_opt_dest_iata": "Cheapest per Destination Airport (IATA)",
        "grp_opt_dest_metro": "Cheapest per City / Metro Area",
        "grp_opt_dest_date": "Cheapest per Destination + Dep Date",
        "col_total_eur": "Total (€)",
        "col_out_eur": "Outbound (€)",
        "col_ret_eur": "Return (€)",
        "col_price_eur": "Price (€)",
        "col_nights": "Nights",
        "col_stops": "Stops",
        "col_duration": "Duration",
        "flt_max_stops": "Max stops / leg",
        "flt_max_dur": "Max leg duration",
        "snap_save_btn": "Save Snapshot (Price Watch)",
        "snap_name_placeholder": "Optional snapshot label (e.g. Friday baseline)",
        "snap_compare_label": "Price Watch — Compare against saved snapshot",
        "snap_none_opt": "None (current offers only)",
        "snap_expander_title": "Price Watch — Saved Result Snapshots & Price Delta Comparison (click to expand)",
        "preset_snapshots": "Saved Snapshots (Price Watch)",
        "mode": "Mode",
        "mode_oneway": "One-Way + Matcher",
        "mode_rt": "Round-Trip",
        "offers": "offers",
        "combos": "combos (SQL Matcher)",
        "results": "results",
        "footer_info": "FlightMatcher v1.0.0",
    },
    "PL": {
        "page_title": "FlightMatcher — Multi-Engine Flight Search & SQL Matcher",
        "header_subtitle": "Elastyczny radar tanich lotów i pamięć podręczna SQLite",
        "mode_mock": "Tryb: Dane testowe (MOCK)",
        "mode_live": "Tryb: LIVE API",
        "lock_mock": "MOCK MODE",
        "settings": "Ustawienia",
        "max_http": "Maks. zapytań HTTP / wyszukiwanie",
        "max_http_calls": "Maks. zapytań HTTP / wyszukiwanie",
        "cache_ttl": "Cache TTL (godziny)",
        "clear_cache": "Wyczyść cache SQLite",
        "cache_cleared": "Cache wyczyszczony.",
        "sanitize_db": "Wyczyść niepełne rekordy SQL",
        "serpapi_key": "Klucz SerpApi",
        "api_key_help": "Lub ustaw SERPAPI_API_KEY w .env",
        "searches_left": "Zapytania pozostałe",
        "set_api_key": "Ustaw SERPAPI_API_KEY.",
        "currency": "Waluta",
        "limit": "Limit",
        "tab_b": "1. Kiwi MCP Elastyczne",
        "tab_c": "2. Exact + SQL Matcher",
        "tab_d": "3. Połączone (Kiwi + SerpApi)",
        "tab_b_sub": "Kiwi MCP Streamable HTTP – elastyczne zakresy dat i pobytu z ograniczeniem daty powrotu",
        "tab_c_sub": "SerpApi google_flights + lokalny SQL Matcher – zakresy dat OD–DO, min/maks nocy",
        "tab_d_sub": "Połączone wyniki Kiwi MCP + SerpApi (SQL Matcher & Round-Trip) — szukaj lub wczytaj oba silniki z SQLite do jednej wspólnej tabeli",
        "from": "Skąd",
        "to": "Dokąd",
        "origin_group": "Grupa wylotu",
        "airports": "Lotniska",
        "airports_label": "Lotniska",
        "manual_iata": "Ręcznie (IATA)",
        "direct_only": "Bezpośrednie",
        "source": "Źródło",
        "region": "Region",
        "metro": "Metro",
        "target_region": "Region docelowy",
        "metro_group": "Grupa metro",
        "when_stay": "Kiedy & pobyt",
        "dep_from": "Wylot OD",
        "dep_to": "Wylot DO",
        "ret_from": "Powrót OD",
        "ret_to": "Powrót DO",
        "min_nights": "Min nocy",
        "max_nights": "Max nocy",
        "dep_weekdays": "Dni tygodnia wylotu",
        "ret_weekdays": "Dni tygodnia powrotu",
        "mode_cost": "Tryb & Koszt",
        "btn_dryrun": "1. Dry-Run",
        "btn_search": "2. Pobierz",
        "btn_search_both": "2. Pobierz oba",
        "btn_load_sql": "3. Wczytaj z SQLite (0 API)",
        "btn_add_favorite": "★ Dodaj do Ulubionych",
        "btn_reset_query": "Resetuj formularz",
        "allow_diff_return": "Powrót na inne lotnisko z grupy (np. KRK<->KTW)",
        "max_price": "Max cena (€)",
        "options_start": "Opcje & Start",
        "select_airports_err": "Wybierz lotniska.",
        "search_in_progress": "Inne wyszukiwanie w toku.",
        "no_out_dates": "Brak dat wylotu w wybranym zakresie i dniach tygodnia.",
        "no_results": "Brak wyników spełniających kryteria.",
        "schedule_filters": "Filtry harmonogramu (zakres dat, noce, dni tygodnia)",
        "flt_dep_range": "Zawęź Wylot OD – DO",
        "flt_ret_range": "Zawęź Powrót OD – DO",
        "flt_nights": "Zawęź Noce (Min – Max)",
        "flt_max_price": "Max cena (€)",
        "flt_airports": "Filtruj lotniska (np. BCN, CTA)",
        "flt_region_metro": "Filtruj po Regionie Docelowym / Grupie Metro",
        "flt_airlines": "Przewoźnicy",
        "flt_direct": "Tylko bezpośrednie (0 przesiadek)",
        "col_filter_title": "Wyodrębnij wartości w kolumnach (np. tylko BCN, CTA w dowolnej kolumnie)",
        "col_filter_select_cols": "Wybierz kolumny do filtrowania",
        "sql_expander_title": "Baza Cache SQLite — Interaktywna Konsola SQL i Szybkie Filtry (kliknij, aby rozwinąć)",
        "sql_caption": "Steruj tabelą za pomocą przycisków lub wpisz własne zapytanie SQL (dostępne tabele: `flights`, `query_cache`, `price_history`, `saved_searches`, `saved_snapshots`, `snapshot_items`).",
        "sql_editor_label": "Zapytanie SQL (tylko SELECT / WITH / PRAGMA — zatwierdź Ctrl+Enter):",
        "sql_rows_displayed": "Wyświetlono wierszy:",
        "preset_all_live": "Wszystkie loty LIVE (od najtańszych)",
        "preset_direct_100": "Bezpośrednie LIVE <= 100 EUR",
        "preset_oneway_matcher": "Składaki One-Way (SQL JOIN Matcher z całej bazy)",
        "preset_combined_union": "Połączone okazje Kiwi + SerpApi (UNION ALL)",
        "preset_price_stats": "Statystyki cen wg trasy (MIN / AVG / MAX)",
        "preset_price_history": "Historia zmian cen (price_history)",
        "preset_query_history": "Historia zapytań (tabela query_cache)",
        "preset_saved_searches": "Ulubione i Historia Wyszukiwań (saved_searches)",
        "preset_all_records": "Wszystkie rekordy (łącznie z MOCK)",
        "fav_panel_title": "★ Ulubione i Historia Wyszukiwań (Local SQLite — 0 API)",
        "fav_tab_label": "★ Ulubione",
        "hist_tab_label": "Historia",
        "fav_select_label": "Zapisane ★ Ulubione",
        "hist_select_label": "Ostatnia Historia Wyszukiwań",
        "fav_load_btn": "Wczytaj i dopasuj z SQLite (0 API)",
        "fav_delete_btn": "Usuń z Ulubionych",
        "hist_delete_btn": "Usuń wpis z historii",
        "hist_clear_btn": "Wyczyść historię (zachowaj ★)",
        "hist_promote_btn": "★ Dodaj do Ulubionych",
        "hist_promote_name_ph": "Opcjonalna nazwa dla ★ Ulubionego",
        "fav_name_label": "Opcjonalna nazwa dla Ulubionego",
        "fav_save_btn": "★ Zapisz obecne w Ulubionych",
        "fav_empty": "Brak zapisanych ★ Ulubionych dla tego filtra.",
        "hist_empty": "Historia wyszukiwań jest pusta dla tego filtra.",
        "grp_mode_label": "Grupowanie / Tryb widoku",
        "grp_opt_all": "Wszystkie oferty (bez grupowania)",
        "grp_opt_dest_iata": "Najtańsza wg lotniska docelowego (IATA)",
        "grp_opt_dest_metro": "Najtańsza wg miasta / grupy Metro",
        "grp_opt_dest_date": "Najtańsza wg lotniska + daty wylotu",
        "col_total_eur": "Total (€)",
        "col_out_eur": "Wylot (€)",
        "col_ret_eur": "Powrót (€)",
        "col_price_eur": "Cena (€)",
        "col_nights": "Noce",
        "col_stops": "Przesiadki",
        "col_duration": "Czas lotu",
        "flt_max_stops": "Maks. przesiadek / odc.",
        "flt_max_dur": "Maks. czas odcinka",
        "snap_save_btn": "Zapisz Snapshot (Price Watch)",
        "snap_name_placeholder": "Opcjonalna nazwa snapshotu (np. baza piątek)",
        "snap_compare_label": "Price Watch — Porównaj z zapisanym snapshotem",
        "snap_none_opt": "Brak (tylko bieżące oferty)",
        "snap_expander_title": "Price Watch — Zapisane Snapshoty Wyników i Porównanie Zmian Cen (kliknij, aby rozwinąć)",
        "preset_snapshots": "Zapisane Snapshoty (Price Watch)",
        "mode": "Tryb",
        "mode_oneway": "One-Way + Matcher",
        "mode_rt": "Round-Trip",
        "offers": "ofert",
        "combos": "kombinacji (SQL Matcher)",
        "results": "wyników",
        "footer_info": "FlightMatcher v1.0.0",
    },
}


def t(key: str) -> str:
    lang = st.session_state.get("lang", "EN")
    return UI_TEXT.get(lang, UI_TEXT["EN"]).get(key, key)


# ---------------------------------------------------------------------------
# Session state
# ---------------------------------------------------------------------------
_TAB_PREFIXES = ("kb", "ec", "cb")


def _sanitize_multiselect_state(state_key: str, valid_options: list) -> None:
    """Ensure every stored value in st.session_state[state_key] exists in valid_options."""
    if state_key in st.session_state:
        allowed = set(valid_options)
        raw_val = st.session_state[state_key]
        if isinstance(raw_val, (list, tuple)):
            cleaned = [x for x in raw_val if x in allowed]
            if cleaned != list(raw_val):
                st.session_state[state_key] = cleaned
        else:
            st.session_state[state_key] = []


def _clear_local_filter_state() -> None:
    """Clear dynamic post-search local filter and column extractor keys."""
    stale_keys = [
        k for k in list(st.session_state.keys())
        if re.match(r"^(kb|ec|ec_rt|ec_rtl|cb)_(flt_|col_ext_)", str(k))
    ]
    for k in stale_keys:
        st.session_state.pop(k, None)


def _normalize_weekday_list(raw_wds: list[str] | None) -> list[str]:
    """Normalize PL/EN weekday labels to canonical WEEKDAYS_PL order."""
    if raw_wds is None:
        return list(WEEKDAYS_PL)
    indices = {WEEKDAY_INDEX_MAP[w] for w in raw_wds if w in WEEKDAY_INDEX_MAP}
    return [WEEKDAY_MAP[i] for i in range(7) if i in indices]


def _init_state():
    today = datetime.now().date()
    default_df = today + timedelta(days=14)
    default_dt = today + timedelta(days=20)
    default_rf = today + timedelta(days=17)
    default_rt = today + timedelta(days=30)
    defaults: dict = {
        "search_running": False,
        "dry_run_result": None,
        "search_results": None,
        "kiwi_results": None,
        "exact_results": None,
        "combined_results": None,
        "mock_mode": False,
        "mock_toggle_main": False,
        "lang": "EN",
        "lang_selector_top": "EN",
        "sidebar_max_http_calls": safety.DEFAULT_MAX_CALLS_PER_SEARCH,
        "sidebar_cache_ttl": 72,
        "sidebar_serpapi_key": SERPAPI_API_KEY,
        "last_active_engine_tab": "kiwi",
        "kb_maxp": 200,
        "cb_maxp": 200,
        "ec_flex": False,
        "cb_flex": False,
        "ec_metro_expand": False,
        "cb_metro_expand": False,
        "ec_mode": "One-Way + Matcher",
    }
    for p in _TAB_PREFIXES:
        defaults.update({
            f"{p}_dsrc": "Region",
            f"{p}_orig_groups": [],
            f"{p}_orig_prev_groups": [],
            f"{p}_orig_airports_ms": [],
            f"_saved_{p}_orig_groups": [],
            f"_saved_{p}_orig_airports": [],
            f"_removed_{p}_orig_airports": [],
            f"{p}_dreg_groups": [],
            f"{p}_dreg_prev_groups": [],
            f"{p}_dreg_airports_ms": [],
            f"_saved_{p}_dreg_groups": [],
            f"_saved_{p}_dreg_airports": [],
            f"_removed_{p}_dreg_airports": [],
            f"{p}_dmet_groups": [],
            f"{p}_dmet_prev_groups": [],
            f"{p}_dmet_airports_ms": [],
            f"_saved_{p}_dmet_groups": [],
            f"_saved_{p}_dmet_airports": [],
            f"_removed_{p}_dmet_airports": [],
            f"{p}_df": default_df,
            f"{p}_dt": default_dt,
            f"{p}_rf": default_rf,
            f"{p}_rt": default_rt,
            f"{p}_owd": list(WEEKDAYS_PL),
            f"{p}_rwd": list(WEEKDAYS_PL),
            f"{p}_nmin": 3,
            f"{p}_nmax": 10,
            f"{p}_dir": False,
            f"{p}_form_fav_name": "",
        })
    # Restore unmounted multiselect widget keys from persistent shadow keys BEFORE applying empty defaults
    for p in _TAB_PREFIXES:
        for kind in ("orig", "dreg", "dmet"):
            g_key = f"{p}_{kind}_groups"
            pg_key = f"{p}_{kind}_prev_groups"
            a_key = f"{p}_{kind}_airports_ms"
            if g_key not in st.session_state and st.session_state.get(f"_saved_{p}_{kind}_groups"):
                saved_g = list(st.session_state[f"_saved_{p}_{kind}_groups"])
                st.session_state[g_key] = saved_g
                st.session_state[pg_key] = list(saved_g)
            if a_key not in st.session_state and st.session_state.get(f"_saved_{p}_{kind}_airports"):
                st.session_state[a_key] = list(st.session_state[f"_saved_{p}_{kind}_airports"])

    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v


# ---------------------------------------------------------------------------
# 3-Way Bidirectional Form Synchronization (kb_* <-> ec_* <-> cb_*) & Reset
# ---------------------------------------------------------------------------
def _on_mock_toggle_change() -> None:
    """Sync mock_mode with header toggle and clear cross-mode results."""
    new_mock = bool(st.session_state.get("mock_toggle_main", False))
    st.session_state.mock_mode = new_mock
    safety.MOCK_MODE = new_mock
    st.session_state["kiwi_results"] = None
    st.session_state["exact_results"] = None
    st.session_state["combined_results"] = None
    for pfx in ("kb", "ec", "ec_rt", "ec_rtl", "cb"):
        st.session_state.pop(f"{pfx}_group_mode", None)
    _clear_local_filter_state()


def _on_ec_mode_change() -> None:
    """Clear Tab 2 results when switching between One-Way + Matcher and Round-Trip."""
    st.session_state["exact_results"] = None
    _clear_local_filter_state()


def _sync_shared_field(src_prefix: str, suffix: str) -> None:
    """Copy a shared scalar/list widget value from src_prefix to all other tabs (kb/ec/cb)."""
    val = st.session_state.get(f"{src_prefix}_{suffix}")
    for p in _TAB_PREFIXES:
        if p != src_prefix:
            st.session_state[f"{p}_{suffix}"] = list(val) if isinstance(val, list) else val


def _sync_widget_value(src_key: str, dst_key: str) -> None:
    """Copy a scalar or list widget value between specific tab keys."""
    val = st.session_state.get(src_key)
    st.session_state[dst_key] = list(val) if isinstance(val, list) else val


def _sync_shared_weekdays(
    src_prefix: str,
    wd_suffix: str,
    df_suffix: str,
    dt_suffix: str,
    prev_range_suffix: str,
) -> None:
    """Copy manually edited weekdays to all peer tabs and lock peers' range trackers."""
    val = list(st.session_state.get(f"{src_prefix}_{wd_suffix}", WEEKDAYS_PL))
    for p in _TAB_PREFIXES:
        if p != src_prefix:
            st.session_state[f"{p}_{wd_suffix}"] = list(val)
            d_from = st.session_state.get(f"{p}_{df_suffix}")
            d_to = st.session_state.get(f"{p}_{dt_suffix}")
            if d_from and d_to:
                st.session_state[f"{p}_{prev_range_suffix}"] = (str(d_from), str(d_to))


def _on_airport_groups_change(
    src_prefix: str,
    peer_prefixes: tuple[str, ...],
    groups: dict[str, list[str]],
) -> None:
    """Apply group add/remove delta to airports multiselect and sync to all peer tabs."""
    groups_key = f"{src_prefix}_groups"
    prev_groups_key = f"{src_prefix}_prev_groups"
    apts_key = f"{src_prefix}_airports_ms"
    rem_key = f"_removed_{src_prefix}_airports"

    selected_groups = [g for g in st.session_state.get(groups_key, []) if g in groups]
    prev_groups = list(st.session_state.get(prev_groups_key, []))
    current_apts = normalize_iata_list(st.session_state.get(apts_key, []))
    removed_manual = set(normalize_iata_list(st.session_state.get(rem_key, [])))

    if selected_groups != prev_groups:
        added_groups = [g for g in selected_groups if g not in prev_groups]
        removed_groups = [g for g in prev_groups if g not in selected_groups]

        for g in added_groups:
            for code in normalize_iata_list(groups.get(g, [])):
                if code not in current_apts:
                    current_apts.append(code)
                removed_manual.discard(code)

        removed_codes = {code for g in removed_groups for code in normalize_iata_list(groups.get(g, []))}
        still_active_codes = {code for g in selected_groups for code in normalize_iata_list(groups.get(g, []))}
        codes_to_remove = removed_codes - still_active_codes
        current_apts = [c for c in current_apts if c not in codes_to_remove]
        removed_manual -= codes_to_remove

        st.session_state[apts_key] = current_apts
        st.session_state[prev_groups_key] = list(selected_groups)

    rem_clean = sorted(removed_manual)
    st.session_state[rem_key] = rem_clean
    st.session_state[f"_saved_{src_prefix}_groups"] = list(selected_groups)
    st.session_state[f"_saved_{src_prefix}_airports"] = list(current_apts)

    for peer in peer_prefixes:
        st.session_state[f"{peer}_groups"] = list(selected_groups)
        st.session_state[f"{peer}_prev_groups"] = list(selected_groups)
        st.session_state[f"{peer}_airports_ms"] = list(current_apts)
        st.session_state[f"_saved_{peer}_groups"] = list(selected_groups)
        st.session_state[f"_saved_{peer}_airports"] = list(current_apts)
        st.session_state[f"_removed_{peer}_airports"] = list(rem_clean)


def _on_airports_ms_change(src_prefix: str, peer_prefixes: tuple[str, ...]) -> None:
    """Sync manual airport multiselect edits (including explicit removals) to all peer tabs."""
    prev_apts = set(normalize_iata_list(st.session_state.get(f"_saved_{src_prefix}_airports", [])))
    current_apts = normalize_iata_list(st.session_state.get(f"{src_prefix}_airports_ms", []))
    cur_set = set(current_apts)

    removed_set = set(normalize_iata_list(st.session_state.get(f"_removed_{src_prefix}_airports", [])))
    newly_removed = prev_apts - cur_set
    removed_set.update(newly_removed)
    removed_set -= cur_set  # re-adding an airport clears its exclusion
    rem_clean = sorted(removed_set)

    st.session_state[f"{src_prefix}_airports_ms"] = current_apts
    st.session_state[f"_saved_{src_prefix}_airports"] = list(current_apts)
    st.session_state[f"_removed_{src_prefix}_airports"] = rem_clean
    for peer in peer_prefixes:
        st.session_state[f"{peer}_airports_ms"] = list(current_apts)
        st.session_state[f"{peer}_prev_groups"] = list(st.session_state.get(f"{peer}_groups", []))
        st.session_state[f"_saved_{peer}_airports"] = list(current_apts)
        st.session_state[f"_removed_{peer}_airports"] = list(rem_clean)


def _resolve_active_dests(
    selected_dests: list[str],
    metro_expand: bool,
    key_prefix: str,
    groups_dict: dict[str, list[str]],
) -> tuple[list[str], list[str]]:
    """Compute (active_dests, excluded_dests) respecting explicit user airport removals."""
    clean_sel = normalize_iata_list(selected_dests)
    sel_set = set(clean_sel)
    active_groups = [g for g in st.session_state.get(f"{key_prefix}_groups", []) if g in groups_dict]
    preset_codes = set(normalize_iata_list([c for g in active_groups for c in groups_dict.get(g, [])]))
    manual_removed = set(normalize_iata_list(st.session_state.get(f"_removed_{key_prefix}_airports", [])))
    excluded = sorted((preset_codes - sel_set) | (manual_removed - sel_set))
    if metro_expand:
        active = expand_with_metro_siblings(clean_sel, excluded_airports=excluded)
    else:
        active = clean_sel
    return active, excluded


def _reset_query_forms() -> None:
    """Reset all search form fields in ALL 3 tabs to defaults and clear displayed results (callback)."""
    today = datetime.now().date()
    default_df = today + timedelta(days=14)
    default_dt = today + timedelta(days=20)
    default_rf = today + timedelta(days=17)
    default_rt = today + timedelta(days=30)

    for p in _TAB_PREFIXES:
        for kind in ("orig", "dreg", "dmet"):
            st.session_state[f"{p}_{kind}_groups"] = []
            st.session_state[f"{p}_{kind}_prev_groups"] = []
            st.session_state[f"{p}_{kind}_airports_ms"] = []
            st.session_state[f"_saved_{p}_{kind}_groups"] = []
            st.session_state[f"_saved_{p}_{kind}_airports"] = []
            st.session_state[f"_removed_{p}_{kind}_airports"] = []

    default_src = t("region")
    for p in _TAB_PREFIXES:
        st.session_state[f"{p}_dsrc"] = default_src
        st.session_state[f"{p}_df"] = default_df
        st.session_state[f"{p}_dt"] = default_dt
        st.session_state[f"{p}_rf"] = default_rf
        st.session_state[f"{p}_rt"] = default_rt
        st.session_state[f"{p}_prev_out_range"] = (str(default_df), str(default_dt))
        st.session_state[f"{p}_prev_ret_range"] = (str(default_rf), str(default_rt))
        st.session_state[f"{p}_owd"] = list(WEEKDAYS_PL)
        st.session_state[f"{p}_rwd"] = list(WEEKDAYS_PL)
        st.session_state[f"{p}_nmin"] = 3
        st.session_state[f"{p}_nmax"] = 10
        st.session_state[f"{p}_dir"] = False
        st.session_state[f"{p}_form_fav_name"] = ""
        st.session_state.pop(f"{p}_trigger_sql_load", None)

    st.session_state["kb_maxp"] = 200
    st.session_state["cb_maxp"] = 200
    st.session_state["ec_flex"] = False
    st.session_state["cb_flex"] = False
    st.session_state["ec_metro_expand"] = False
    st.session_state["cb_metro_expand"] = False
    st.session_state["ec_mode"] = t("mode_oneway")
    st.session_state["kiwi_results"] = None
    st.session_state["exact_results"] = None
    st.session_state["combined_results"] = None
    for pfx in ("kb", "ec", "ec_rt", "ec_rtl", "cb"):
        st.session_state.pop(f"{pfx}_group_mode", None)
    _clear_local_filter_state()


def _inject_calendar_locale_sync(lang: str) -> None:
    """Event-driven calendar popup locale sync (zero background setInterval polling)."""
    html_code = f"""
        <script>
        (function() {{
            const pWin = window.parent;
            const pDoc = pWin.document;
            const prevLang = pWin._fmTargetLang;
            pWin._fmTargetLang = "{lang}";
            pDoc.documentElement.lang = "{lang}" === "EN" ? "en" : "pl";

            if (pWin._fmCalInstalled && prevLang === "{lang}") {{
                return;
            }}

            if (!pWin._origDateTimeFormat) {{
                pWin._origDateTimeFormat = pWin.Intl.DateTimeFormat;
            }}
            const OrigDTF = pWin._origDateTimeFormat;
            function PatchedDTF(locales, options) {{
                const loc = pWin._fmTargetLang === "EN" ? "en-US" : "pl-PL";
                return new OrigDTF(loc, options);
            }}
            PatchedDTF.prototype = OrigDTF.prototype;
            PatchedDTF.supportedLocalesOf = OrigDTF.supportedLocalesOf.bind(OrigDTF);
            pWin.Intl.DateTimeFormat = PatchedDTF;

            const plToEnMonths = [
                [/stycznia|styczeń|styczen/gi, "January"],
                [/lutego|luty/gi, "February"],
                [/marca|marzec/gi, "March"],
                [/kwietnia|kwiecień|kwiecien/gi, "April"],
                [/maja|maj/gi, "May"],
                [/czerwca|czerwiec/gi, "June"],
                [/lipca|lipiec/gi, "July"],
                [/sierpnia|sierpień|sierpien/gi, "August"],
                [/września|wrzesień|wrzesien/gi, "September"],
                [/października|październik|pazdziernik/gi, "October"],
                [/listopada|listopad/gi, "November"],
                [/grudnia|grudzień|grudzien/gi, "December"]
            ];
            const enToPlMonths = [
                [/january/gi, "Styczeń"],
                [/february/gi, "Luty"],
                [/march/gi, "Marzec"],
                [/april/gi, "Kwiecień"],
                [/\\bmay\\b/gi, "Maj"],
                [/june/gi, "Czerwiec"],
                [/july/gi, "Lipiec"],
                [/august/gi, "Sierpień"],
                [/september/gi, "Wrzesień"],
                [/october/gi, "Październik"],
                [/november/gi, "Listopad"],
                [/december/gi, "Grudzień"]
            ];
            const plToEnDays = {{
                "Pn": "Mo", "Pon": "Mo", "Wt": "Tu", "Wto": "Tu",
                "Śr": "We", "Śro": "We", "Cz": "Th", "Czw": "Th",
                "Pt": "Fr", "Pią": "Fr", "So": "Sa", "Sob": "Sa", "Sb": "Sa",
                "Nd": "Su", "Niedz": "Su", "Nie": "Su"
            }};
            const enToPlDays = {{
                "Mo": "Pn", "Mon": "Pn", "Tu": "Wt", "Tue": "Wt",
                "We": "Śr", "Wed": "Śr", "Th": "Cz", "Thu": "Cz",
                "Fr": "Pt", "Fri": "Pt", "Sa": "Sb", "Sat": "Sb",
                "Su": "Nd", "Sun": "Nd"
            }};

            function translateCalendarRoot(root) {{
                const curLang = pWin._fmTargetLang || "EN";
                const monthRules = curLang === "EN" ? plToEnMonths : enToPlMonths;
                const dayMap = curLang === "EN" ? plToEnDays : enToPlDays;

                const walker = pDoc.createTreeWalker(root, NodeFilter.SHOW_TEXT, null, false);
                let node;
                while ((node = walker.nextNode())) {{
                    let txt = node.nodeValue;
                    if (!txt || !txt.trim()) continue;
                    let updated = txt;
                    for (const [regex, replacement] of monthRules) {{
                        updated = updated.replace(regex, replacement);
                    }}
                    const trimmed = updated.trim();
                    if (dayMap[trimmed]) {{
                        updated = dayMap[trimmed];
                    }}
                    if (updated !== txt) {{
                        node.nodeValue = updated;
                    }}
                }}
            }}

            function scanPopovers() {{
                pWin._fmCalRafPending = false;
                const roots = pDoc.querySelectorAll(
                    '[data-baseweb="calendar"], [data-baseweb="calendar-header"]'
                );
                if (roots.length > 0) {{
                    roots.forEach(translateCalendarRoot);
                }}
            }}

            if (pWin._fmCalInterval) {{
                clearInterval(pWin._fmCalInterval);
                pWin._fmCalInterval = null;
            }}
            if (pWin._fmCalObserver) {{
                pWin._fmCalObserver.disconnect();
            }}
            pWin._fmCalObserver = new MutationObserver(() => {{
                if (pWin._fmCalRafPending) return;
                if (!pDoc.querySelector('[data-baseweb="calendar"], [data-baseweb="calendar-header"]')) {{
                    return;
                }}
                pWin._fmCalRafPending = true;
                pWin.requestAnimationFrame(scanPopovers);
            }});
            pWin._fmCalObserver.observe(pDoc.body, {{
                childList: true,
                subtree: true
            }});
            pWin._fmCalInstalled = true;
            scanPopovers();
        }})();
        </script>
    """
    html_renderer = getattr(st, "iframe", None)
    if html_renderer is not None:
        try:
            html_renderer(html_code, height=0)
        except Exception:
            html_renderer(html_code, height=1)
    else:
        try:
            import streamlit.components.v1 as components
            components.html(html_code, height=0)
        except Exception:
            pass


_init_state()

# Synchronize language and mock_mode BEFORE rendering header columns so there is zero 1-rerun lag
if st.session_state.get("lang_selector_top") in ("EN", "PL"):
    st.session_state.lang = st.session_state["lang_selector_top"]
else:
    st.session_state["lang_selector_top"] = st.session_state.get("lang", "EN")

st.session_state.mock_mode = bool(st.session_state.get("mock_toggle_main", st.session_state.mock_mode))
safety.MOCK_MODE = st.session_state.mock_mode

# ---------------------------------------------------------------------------
# Header (compact, with EN/PL language selector)
# ---------------------------------------------------------------------------
hdr_col1, hdr_col2, hdr_col3, hdr_col4 = st.columns([3.5, 2, 2, 1.5])
with hdr_col1:
    st.markdown("### ✈️ FlightMatcher — Multi-Engine Flight Search & SQL Matcher")
with hdr_col2:
    mock_toggle = st.toggle(
        t("lock_mock"),
        key="mock_toggle_main",
        on_change=_on_mock_toggle_change,
    )
    st.session_state.mock_mode = bool(mock_toggle)
    safety.MOCK_MODE = bool(mock_toggle)
with hdr_col3:
    if st.session_state.mock_mode:
        st.info(t("mode_mock"))
    else:
        st.success(t("mode_live"))
with hdr_col4:
    lang_choice = st.radio(
        "Language / Język",
        options=["EN", "PL"],
        horizontal=True,
        key="lang_selector_top",
    )
    st.session_state.lang = lang_choice

_inject_calendar_locale_sync(st.session_state.get("lang", "EN"))


@st.cache_data(ttl=120, show_spinner=False)
def _get_cached_serpapi_account(api_key: str, is_mock: bool) -> dict:
    """Cache SerpApi account check for 120s to prevent HTTP calls on every UI rerun."""
    return safety.check_serpapi_account(api_key)


def _format_age(fetched_at_str: str | None) -> str:
    """Parse ISO timestamp UTC and return concise age relative to current UTC time."""
    if not fetched_at_str:
        return ""
    try:
        dt = datetime.fromisoformat(fetched_at_str)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        diff = datetime.now(timezone.utc) - dt
        total_seconds = int(diff.total_seconds())
        if total_seconds < 0:
            return "<1m"
        mins = total_seconds // 60
        if mins < 1:
            return "<1m"
        if mins < 60:
            return f"{mins}m"
        hours = mins // 60
        if hours < 24:
            return f"{hours}h"
        days = hours // 24
        return f"{days}d"
    except Exception:
        return ""


def _parse_iso_date(val: str | None, fallback_date):
    """Safely parse YYYY-MM-DD string into a date object."""
    if not val:
        return fallback_date
    try:
        return datetime.strptime(str(val)[:10], "%Y-%m-%d").date()
    except (ValueError, TypeError):
        return fallback_date


# Legacy region presets preserved for accurate removed-airport exclusion on older history rows
_LEGACY_DESTINATION_REGIONS: dict[str, list[str]] = {
    "ITALY_ISLANDS": ["CTA", "CIY", "PMO", "TPS", "CAG", "AHO", "OLB", "LMP"],
    "GREECE_ISLANDS": ["CHQ", "HER", "RHO", "KGS", "JTR", "JMK", "CFU", "ZTH", "EFL", "JSI", "MJT", "SMI"],
    "MAGHREB_MOROCCO": ["RAK", "AGA", "ESU", "CMN", "RBA", "FEZ", "TNG", "NDR", "OUD", "TTU"],
}


def _apply_saved_profile_to_session(tab_target: str, params: dict) -> None:
    """Populate Streamlit session_state deterministically across ALL 3 tabs (kb/ec/cb) and queue 0-API SQLite load."""
    today = datetime.now().date()
    orig_groups = [g for g in params.get("origin_groups", []) if g in ORIGIN_GROUPS]
    orig_apts = normalize_iata_list(params.get("origins", []))
    dest_src = "metro" if params.get("dest_source") == "metro" else "region"
    dest_src_label = t("region") if dest_src == "region" else t("metro")
    dest_apts = normalize_iata_list(params.get("dests", []))
    dest_set = set(dest_apts)
    raw_dest_groups = list(params.get("dest_groups", []) or [])
    explicit_excl = set(normalize_iata_list(params.get("excluded_dests", [])))

    # Only enable metro_expand when explicitly marked by user; legacy rows saved under the old True default
    # must NEVER silently re-inject unselected metro siblings (e.g. TPS -> PMO via SICILY_WEST).
    me_val = bool(params.get("metro_expand", False)) if params.get("metro_expand_explicit") else False

    df_d = _parse_iso_date(params.get("dep_from"), today + timedelta(days=14))
    dt_d = max(df_d, _parse_iso_date(params.get("dep_to"), today + timedelta(days=20)))
    rf_d = _parse_iso_date(params.get("ret_from"), today + timedelta(days=17))
    rt_d = max(df_d, rf_d, _parse_iso_date(params.get("ret_to"), today + timedelta(days=30)))
    owd_list = _normalize_weekday_list(params.get("out_weekdays")) or list(WEEKDAYS_PL)
    rwd_list = _normalize_weekday_list(params.get("ret_weekdays")) or list(WEEKDAYS_PL)
    nmin_val = max(1, int(params.get("nmin", 3)))
    nmax_val = max(nmin_val, int(params.get("nmax", 10)))
    dir_val = bool(params.get("direct_only", False))

    # Clear all prior displayed results BEFORE loading new profile so stale airports can never leak across queries
    st.session_state["kiwi_results"] = None
    st.session_state["exact_results"] = None
    st.session_state["combined_results"] = None
    st.session_state["dry_run_result"] = None
    st.session_state["search_results"] = None

    # Sync all shared criteria to ALL 3 tabs so switching tabs preserves identical filters
    for p in _TAB_PREFIXES:
        st.session_state[f"{p}_orig_groups"] = list(orig_groups)
        st.session_state[f"{p}_orig_prev_groups"] = list(orig_groups)
        st.session_state[f"{p}_orig_airports_ms"] = list(orig_apts)
        st.session_state[f"_saved_{p}_orig_groups"] = list(orig_groups)
        st.session_state[f"_saved_{p}_orig_airports"] = list(orig_apts)
        st.session_state[f"_removed_{p}_orig_airports"] = []
        st.session_state[f"{p}_dsrc"] = dest_src_label
        if dest_src == "region":
            d_groups = [g for g in raw_dest_groups if g in DESTINATION_REGIONS]
            preset_c = set(normalize_iata_list([
                c for g in raw_dest_groups
                for c in (DESTINATION_REGIONS.get(g) or _LEGACY_DESTINATION_REGIONS.get(g, []))
            ]))
            rem_c = sorted((preset_c | explicit_excl) - dest_set)
            st.session_state[f"{p}_dreg_groups"] = list(d_groups)
            st.session_state[f"{p}_dreg_prev_groups"] = list(d_groups)
            st.session_state[f"{p}_dreg_airports_ms"] = list(dest_apts)
            st.session_state[f"_saved_{p}_dreg_groups"] = list(d_groups)
            st.session_state[f"_saved_{p}_dreg_airports"] = list(dest_apts)
            st.session_state[f"_removed_{p}_dreg_airports"] = rem_c
            st.session_state[f"{p}_dmet_groups"] = []
            st.session_state[f"{p}_dmet_prev_groups"] = []
            st.session_state[f"{p}_dmet_airports_ms"] = []
            st.session_state[f"_saved_{p}_dmet_groups"] = []
            st.session_state[f"_saved_{p}_dmet_airports"] = []
            st.session_state[f"_removed_{p}_dmet_airports"] = []
        else:
            d_groups = [g for g in raw_dest_groups if g in METRO_GROUPS]
            preset_c = set(normalize_iata_list([c for g in raw_dest_groups for c in METRO_GROUPS.get(g, [])]))
            rem_c = sorted((preset_c | explicit_excl) - dest_set)
            st.session_state[f"{p}_dmet_groups"] = list(d_groups)
            st.session_state[f"{p}_dmet_prev_groups"] = list(d_groups)
            st.session_state[f"{p}_dmet_airports_ms"] = list(dest_apts)
            st.session_state[f"_saved_{p}_dmet_groups"] = list(d_groups)
            st.session_state[f"_saved_{p}_dmet_airports"] = list(dest_apts)
            st.session_state[f"_removed_{p}_dmet_airports"] = rem_c
            st.session_state[f"{p}_dreg_groups"] = []
            st.session_state[f"{p}_dreg_prev_groups"] = []
            st.session_state[f"{p}_dreg_airports_ms"] = []
            st.session_state[f"_saved_{p}_dreg_groups"] = []
            st.session_state[f"_saved_{p}_dreg_airports"] = []
            st.session_state[f"_removed_{p}_dreg_airports"] = []

        st.session_state[f"{p}_df"] = df_d
        st.session_state[f"{p}_dt"] = dt_d
        st.session_state[f"{p}_rf"] = rf_d
        st.session_state[f"{p}_rt"] = rt_d
        st.session_state[f"{p}_prev_out_range"] = (str(df_d), str(dt_d))
        st.session_state[f"{p}_prev_ret_range"] = (str(rf_d), str(rt_d))
        st.session_state[f"{p}_owd"] = list(owd_list)
        st.session_state[f"{p}_rwd"] = list(rwd_list)
        st.session_state[f"{p}_nmin"] = nmin_val
        st.session_state[f"{p}_nmax"] = nmax_val
        st.session_state[f"{p}_dir"] = dir_val

    mp_val = max(0, int(params.get("max_price", 200)))
    st.session_state["kb_maxp"] = mp_val
    st.session_state["cb_maxp"] = mp_val

    flex_val = bool(params.get("allow_diff_return", False))
    st.session_state["ec_flex"] = flex_val
    st.session_state["cb_flex"] = flex_val

    st.session_state["ec_metro_expand"] = me_val
    st.session_state["cb_metro_expand"] = me_val

    saved_mode = params.get("search_mode", "oneway")
    st.session_state["ec_mode"] = t("mode_oneway") if saved_mode == "oneway" else t("mode_rt")

    _clear_local_filter_state()

    st.session_state["kb_trigger_sql_load"] = True
    st.session_state["ec_trigger_sql_load"] = True
    st.session_state["cb_trigger_sql_load"] = True


def _build_profile_from_session(tab_target: str) -> dict:
    """Read the current form values for the chosen tab ('kiwi', 'exact', 'combined') from st.session_state."""
    today = datetime.now().date()
    default_df = today + timedelta(days=14)
    default_dt = today + timedelta(days=20)
    default_rf = today + timedelta(days=17)
    default_rt = today + timedelta(days=30)

    prefix = "kb" if tab_target == "kiwi" else ("ec" if tab_target == "exact" else "cb")
    dsrc_raw = st.session_state.get(f"{prefix}_dsrc", t("region"))
    dest_src = "region" if dsrc_raw in (t("region"), "Region") else "metro"
    dest_prefix = f"{prefix}_dreg" if dest_src == "region" else f"{prefix}_dmet"
    dest_groups_dict = DESTINATION_REGIONS if dest_src == "region" else METRO_GROUPS
    sel_dests = normalize_iata_list(st.session_state.get(f"{dest_prefix}_airports_ms", []))
    _act_d, excl_dests = _resolve_active_dests(sel_dests, False, dest_prefix, dest_groups_dict)

    base_profile = {
        "origin_groups": list(st.session_state.get(f"{prefix}_orig_groups", [])),
        "origins": normalize_iata_list(st.session_state.get(f"{prefix}_orig_airports_ms", [])),
        "dest_source": dest_src,
        "dest_groups": list(st.session_state.get(f"{dest_prefix}_groups", [])),
        "dests": sel_dests,
        "excluded_dests": excl_dests,
        "dep_from": str(st.session_state.get(f"{prefix}_df", default_df)),
        "dep_to": str(st.session_state.get(f"{prefix}_dt", default_dt)),
        "ret_from": str(st.session_state.get(f"{prefix}_rf", default_rf)),
        "ret_to": str(st.session_state.get(f"{prefix}_rt", default_rt)),
        "nmin": int(st.session_state.get(f"{prefix}_nmin", 3)),
        "nmax": int(st.session_state.get(f"{prefix}_nmax", 10)),
        "out_weekdays": list(st.session_state.get(f"{prefix}_owd", WEEKDAYS_PL)),
        "ret_weekdays": list(st.session_state.get(f"{prefix}_rwd", WEEKDAYS_PL)),
        "direct_only": bool(st.session_state.get(f"{prefix}_dir", False)),
    }
    if tab_target == "kiwi":
        base_profile["max_price"] = int(st.session_state.get("kb_maxp", 200))
    elif tab_target == "exact":
        mode_raw = st.session_state.get("ec_mode", t("mode_oneway"))
        me_ec = bool(st.session_state.get("ec_metro_expand", False))
        base_profile["allow_diff_return"] = bool(st.session_state.get("ec_flex", False))
        base_profile["metro_expand"] = me_ec
        base_profile["metro_expand_explicit"] = me_ec
        base_profile["search_mode"] = (
            "oneway" if ("One-Way" in str(mode_raw) or mode_raw == t("mode_oneway")) else "rt"
        )
    else:
        me_cb = bool(st.session_state.get("cb_metro_expand", False))
        base_profile["max_price"] = int(st.session_state.get("cb_maxp", 200))
        base_profile["allow_diff_return"] = bool(st.session_state.get("cb_flex", False))
        base_profile["metro_expand"] = me_cb
        base_profile["metro_expand_explicit"] = me_cb
    return base_profile


def _cb_load_saved_search(sel_key: str) -> None:
    """Callback: load selected Favorite or History profile BEFORE widgets mount on rerun."""
    sid = st.session_state.get(sel_key)
    if sid is None:
        return
    conn = db.get_connection()
    try:
        all_rows = db.get_saved_searches(conn)
    finally:
        conn.close()
    target_item = next((r for r in all_rows if r["id"] == sid), None)
    if target_item is None:
        return
    _apply_saved_profile_to_session(
        target_item.get("tab_target", "exact"),
        target_item.get("params", {}),
    )
    is_en = st.session_state.get("lang", "EN") == "EN"
    st.session_state["sidebar_fav_msg"] = (
        "Loaded form & SQLite results (0 API) across all 3 tabs (Kiwi, Exact, Combined)."
        if is_en
        else "Wczytano formularz i wyniki z SQLite (0 API) we wszystkich 3 zakładkach (Kiwi, Exact, Połączone)."
    )


def _cb_delete_favorite(sel_key: str) -> None:
    """Callback: delete a single ★ Favorite entry without unmounting main-area widgets."""
    sid = st.session_state.get(sel_key)
    if sid is None:
        return
    conn = db.get_connection()
    try:
        removed = db.delete_favorite_search(conn, int(sid))
    finally:
        conn.close()
    if removed:
        is_en = st.session_state.get("lang", "EN") == "EN"
        st.session_state["sidebar_fav_msg"] = (
            "★ Favorite removed." if is_en else "Usunięto wpis z ★ Ulubionych."
        )


def _cb_save_favorite_from_sidebar(selected_filter: str, name_key: str) -> None:
    """Callback: save current form criteria into ★ Favorites."""
    save_target = "combined" if selected_filter == "all" else selected_filter
    current_params = _build_profile_from_session(save_target)
    if not current_params.get("origins") or not current_params.get("dests"):
        st.session_state["sidebar_fav_err"] = t("select_airports_err")
        return
    custom_name = str(st.session_state.get(name_key) or "")
    conn = db.get_connection()
    try:
        db.save_search_profile(
            conn,
            tab_target=save_target,
            params=current_params,
            name=custom_name,
            is_favorite=True,
        )
    finally:
        conn.close()
    st.session_state[name_key] = ""
    is_en = st.session_state.get("lang", "EN") == "EN"
    st.session_state["sidebar_fav_msg"] = (
        "★ Saved current criteria to Favorites."
        if is_en
        else "★ Zapisano obecne kryteria w Ulubionych."
    )


def _cb_promote_history_item(sel_key: str, prom_name_key: str) -> None:
    """Callback: promote a Search History entry to ★ Favorites."""
    sid = st.session_state.get(sel_key)
    if sid is None:
        return
    custom_name = str(st.session_state.get(prom_name_key) or "")
    conn = db.get_connection()
    try:
        ok = db.promote_history_to_favorite(conn, int(sid), custom_name=custom_name)
    finally:
        conn.close()
    st.session_state[prom_name_key] = ""
    if ok:
        is_en = st.session_state.get("lang", "EN") == "EN"
        st.session_state["sidebar_fav_msg"] = (
            "★ Promoted history query to Favorites."
            if is_en
            else "★ Przeniesiono zapytanie z historii do Ulubionych."
        )


def _cb_delete_history_item(sel_key: str) -> None:
    """Callback: delete a single Search History entry."""
    sid = st.session_state.get(sel_key)
    if sid is None:
        return
    conn = db.get_connection()
    try:
        removed = db.delete_history_search(conn, int(sid))
    finally:
        conn.close()
    if removed:
        is_en = st.session_state.get("lang", "EN") == "EN"
        st.session_state["sidebar_fav_msg"] = (
            "History entry deleted." if is_en else "Usunięto wpis z historii wyszukiwań."
        )


def _cb_clear_search_history(selected_filter: str) -> None:
    """Callback: wipe non-favorite Search History while keeping all ★ Favorites intact."""
    scope_tab = None if selected_filter == "all" else selected_filter
    conn = db.get_connection()
    try:
        cleared_n = db.clear_search_history(conn, tab_target=scope_tab)
    finally:
        conn.close()
    is_en = st.session_state.get("lang", "EN") == "EN"
    st.session_state["sidebar_fav_msg"] = (
        f"Cleared {cleared_n} history item(s). ★ Favorites preserved."
        if is_en
        else f"Wyczyszczono {cleared_n} wpis(ów) historii. ★ Ulubione zachowane."
    )


def _render_saved_query_details_table(sel_item: dict, is_en: bool, _fmt_wd_list) -> None:
    """Render concise 2-column details table for the selected Favorite or History query."""
    sel_tab_target = sel_item.get("tab_target", "exact")
    sp = sel_item.get("params", {})
    age_str = _format_age(sel_item.get("last_used_at"))
    if sel_item.get("is_favorite") == 1:
        name_type_val = f"★ FAV — {sel_item.get('name', '')}"
    else:
        age_part = f" ({age_str})" if age_str else ""
        name_type_val = f"HIST{age_part} — {sel_item.get('name', '')}"

    orig_grps_s = ", ".join(sp.get("origin_groups", []))
    orig_apts_s = ", ".join(sp.get("origins", []))
    from_full = f"{orig_apts_s} ({orig_grps_s})" if orig_grps_s else (orig_apts_s or "-")

    dest_grps_s = ", ".join(sp.get("dest_groups", []))
    dest_apts_s = ", ".join(sp.get("dests", []))
    to_full = f"{dest_grps_s}: {dest_apts_s}" if dest_grps_s and dest_apts_s else (dest_apts_s or dest_grps_s or "-")

    dep_full = f"{sp.get('dep_from', '')} .. {sp.get('dep_to', '')} | {_fmt_wd_list(sp.get('out_weekdays', []))}"
    ret_full = f"{sp.get('ret_from', '')} .. {sp.get('ret_to', '')} | {_fmt_wd_list(sp.get('ret_weekdays', []))}"
    nights_full = f"{sp.get('nmin', '')} .. {sp.get('nmax', '')}"

    yes_lbl = "Yes" if is_en else "Tak"
    no_lbl = "No" if is_en else "Nie"
    dir_lbl = yes_lbl if sp.get("direct_only") else no_lbl
    eff_metro = bool(sp.get("metro_expand", False)) and bool(sp.get("metro_expand_explicit", False))
    if sel_tab_target == "kiwi":
        opts_full = (
            f"Kiwi Flexible | Direct only: {dir_lbl} | Max price: {sp.get('max_price', 200)} EUR"
        )
    elif sel_tab_target == "combined":
        metro_lbl = yes_lbl if eff_metro else no_lbl
        diff_lbl = yes_lbl if sp.get("allow_diff_return", False) else no_lbl
        opts_full = (
            f"Combined | Direct only: {dir_lbl} | Max price: {sp.get('max_price', 200)} EUR | Metro: {metro_lbl} | Diff return: {diff_lbl}"
        )
    else:
        mode_lbl = "One-Way + Matcher" if sp.get("search_mode", "oneway") == "oneway" else "Round-Trip"
        metro_lbl = yes_lbl if eff_metro else no_lbl
        diff_lbl = yes_lbl if sp.get("allow_diff_return", False) else no_lbl
        opts_full = (
            f"{mode_lbl} | Direct only: {dir_lbl} | Metro siblings: {metro_lbl} | Diff return: {diff_lbl}"
        )

    col_param = "Parameter" if is_en else "Parametr"
    col_val = "Value" if is_en else "Wartość"
    details_df = pd.DataFrame([
        {col_param: "Name / Type" if is_en else "Nazwa / Typ", col_val: name_type_val},
        {col_param: "From (Origins)" if is_en else "Skąd (Wylot)", col_val: from_full},
        {col_param: "To (Destinations)" if is_en else "Dokąd (Cel)", col_val: to_full},
        {col_param: "Departure Range" if is_en else "Zakres wylotu", col_val: dep_full},
        {col_param: "Return Range" if is_en else "Zakres powrotu", col_val: ret_full},
        {col_param: "Stay (Nights)" if is_en else "Pobyt (Noce)", col_val: nights_full},
        {col_param: "Mode & Options" if is_en else "Tryb i Opcje", col_val: opts_full},
    ])
    st.caption("Selected Query Details" if is_en else "Szczegóły wybranego zapytania")
    st.dataframe(details_df, width="stretch", hide_index=True)


def _render_saved_searches_sidebar_panel() -> None:
    """Render separated ★ Favorites and Search History sections inside st.sidebar BEFORE tabs."""
    is_en = st.session_state.get("lang", "EN") == "EN"
    flash_msg = st.session_state.pop("sidebar_fav_msg", None)
    if flash_msg:
        st.success(flash_msg)
    flash_err = st.session_state.pop("sidebar_fav_err", None)
    if flash_err:
        st.error(flash_err)

    conn = db.get_connection()
    try:
        all_favs = db.get_favorite_searches(conn)
        all_hist = db.get_search_history(conn)
    finally:
        conn.close()

    panel_label = f"{t('fav_panel_title')} (★ {len(all_favs)} | {len(all_hist)})"
    with st.expander(panel_label, expanded=False):
        filter_options = ["all", "kiwi", "exact", "combined"]
        if "sidebar_saved_tab_filter" in st.session_state and st.session_state["sidebar_saved_tab_filter"] not in filter_options:
            st.session_state["sidebar_saved_tab_filter"] = "all"

        selected_filter = st.radio(
            "Filter" if is_en else "Filtr",
            options=filter_options,
            format_func=lambda x: (
                ("All" if is_en else "Wszystkie") if x == "all"
                else ("Kiwi" if x == "kiwi" else ("Exact" if x == "exact" else ("Combined" if is_en else "Połączone")))
            ),
            horizontal=True,
            key="sidebar_saved_tab_filter",
        )

        if selected_filter == "all":
            fav_items = all_favs
            hist_items = all_hist
        else:
            fav_items = [it for it in all_favs if it.get("tab_target") == selected_filter]
            hist_items = [it for it in all_hist if it.get("tab_target") == selected_filter]

        def _fmt_wd_list(wds: list[str]) -> str:
            if not wds:
                return "-"
            if is_en:
                return ",".join(WEEKDAY_PL_TO_EN.get(w, w) for w in wds)
            return ",".join(wds)

        sb_tab_fav, sb_tab_hist = st.tabs([
            f"{t('fav_tab_label')} ({len(fav_items)})",
            f"{t('hist_tab_label')} ({len(hist_items)})",
        ])

        # -----------------------------------------------------------------
        # SUB-TAB 1: ★ FAVORITES (is_favorite = 1)
        # -----------------------------------------------------------------
        with sb_tab_fav:
            if fav_items:
                fav_map = {item["id"]: item for item in fav_items}
                fav_ids = list(fav_map.keys())
                fav_rows = []
                for it in fav_items:
                    p = it.get("params", {})
                    dest_codes = ",".join(p.get("dests", []))
                    dest_grps = ",".join(p.get("dest_groups", []))
                    to_col = f"{dest_codes} ({dest_grps})" if dest_grps and dest_codes else (dest_codes or dest_grps)
                    tab_short = {"kiwi": "Kiwi", "exact": "Exact", "combined": "Comb"}.get(it.get("tab_target", ""), it.get("tab_target", ""))
                    fav_rows.append({
                        "ID": it["id"],
                        "Name": it.get("name", ""),
                        "Tab": tab_short,
                        "From": ",".join(p.get("origins", [])),
                        "To": to_col,
                        "Dep": f"{p.get('dep_from', '')} -> {p.get('dep_to', '')}",
                        "Nights": f"{p.get('nmin', '')}-{p.get('nmax', '')}n",
                        "Age": _format_age(it.get("last_used_at")),
                    })

                df_favs = pd.DataFrame(fav_rows)
                fav_tbl_h = min(220, 42 + 35 * len(fav_items))
                fav_df_event = None
                try:
                    fav_df_event = st.dataframe(
                        df_favs,
                        width="stretch",
                        hide_index=True,
                        height=fav_tbl_h,
                        on_select="rerun",
                        selection_mode="single-row",
                        key=f"sb_fav_df_{selected_filter}",
                    )
                except TypeError:
                    st.dataframe(df_favs, width="stretch", hide_index=True, height=fav_tbl_h)

                fav_sel_key = f"sb_fav_sel_{selected_filter}"
                fav_last_sel_key = f"sb_fav_df_last_sel_{selected_filter}"
                fav_clicked: list[int] = []
                if fav_df_event is not None:
                    try:
                        fav_clicked = list(fav_df_event.selection.rows)
                    except Exception:
                        fav_clicked = []
                if fav_clicked != st.session_state.get(fav_last_sel_key):
                    st.session_state[fav_last_sel_key] = list(fav_clicked)
                    if fav_clicked and 0 <= fav_clicked[0] < len(fav_ids):
                        st.session_state[fav_sel_key] = fav_ids[fav_clicked[0]]

                if fav_sel_key not in st.session_state or st.session_state[fav_sel_key] not in fav_ids:
                    st.session_state[fav_sel_key] = fav_ids[0]

                def _fmt_fav_option(sid: int) -> str:
                    it = fav_map[sid]
                    p = it.get("params", {})
                    orig_s = ",".join(p.get("origins", [])[:2]) or "?"
                    dest_s = ",".join(p.get("dests", [])[:3]) or "?"
                    return f"#{sid} ★ {it.get('name', '')} | {orig_s} -> {dest_s}"

                selected_fav_id = st.selectbox(
                    t("fav_select_label"),
                    options=fav_ids,
                    format_func=_fmt_fav_option,
                    key=fav_sel_key,
                )

                _render_saved_query_details_table(fav_map[selected_fav_id], is_en, _fmt_wd_list)

                st.button(
                    t("fav_load_btn"),
                    key=f"sb_fav_load_{selected_filter}",
                    width="stretch",
                    type="primary",
                    on_click=_cb_load_saved_search,
                    args=(fav_sel_key,),
                )
                st.button(
                    t("fav_delete_btn"),
                    key=f"sb_fav_del_{selected_filter}",
                    width="stretch",
                    on_click=_cb_delete_favorite,
                    args=(fav_sel_key,),
                )
            else:
                st.caption(t("fav_empty"))

            st.divider()
            fav_name_key = f"sb_fav_name_{selected_filter}"
            st.text_input(
                t("fav_name_label"),
                placeholder=t("fav_name_label"),
                key=fav_name_key,
                label_visibility="collapsed",
            )
            st.button(
                t("fav_save_btn"),
                key=f"sb_fav_save_{selected_filter}",
                width="stretch",
                on_click=_cb_save_favorite_from_sidebar,
                args=(selected_filter, fav_name_key),
            )

        # -----------------------------------------------------------------
        # SUB-TAB 2: SEARCH HISTORY (is_favorite = 0)
        # -----------------------------------------------------------------
        with sb_tab_hist:
            if hist_items:
                hist_map = {item["id"]: item for item in hist_items}
                hist_ids = list(hist_map.keys())
                hist_rows = []
                for it in hist_items:
                    p = it.get("params", {})
                    dest_codes = ",".join(p.get("dests", []))
                    dest_grps = ",".join(p.get("dest_groups", []))
                    to_col = f"{dest_codes} ({dest_grps})" if dest_grps and dest_codes else (dest_codes or dest_grps)
                    tab_short = {"kiwi": "Kiwi", "exact": "Exact", "combined": "Comb"}.get(it.get("tab_target", ""), it.get("tab_target", ""))
                    hist_rows.append({
                        "ID": it["id"],
                        "Tab": tab_short,
                        "From": ",".join(p.get("origins", [])),
                        "To": to_col,
                        "Dep": f"{p.get('dep_from', '')} -> {p.get('dep_to', '')}",
                        "Ret": f"{p.get('ret_from', '')} -> {p.get('ret_to', '')}",
                        "Nights": f"{p.get('nmin', '')}-{p.get('nmax', '')}n",
                        "Days": f"Out:{_fmt_wd_list(p.get('out_weekdays', []))} | Ret:{_fmt_wd_list(p.get('ret_weekdays', []))}",
                        "Age": _format_age(it.get("last_used_at")),
                    })

                df_hist = pd.DataFrame(hist_rows)
                hist_tbl_h = min(240, 42 + 35 * len(hist_items))
                hist_df_event = None
                try:
                    hist_df_event = st.dataframe(
                        df_hist,
                        width="stretch",
                        hide_index=True,
                        height=hist_tbl_h,
                        on_select="rerun",
                        selection_mode="single-row",
                        key=f"sb_hist_df_{selected_filter}",
                    )
                except TypeError:
                    st.dataframe(df_hist, width="stretch", hide_index=True, height=hist_tbl_h)

                hist_sel_key = f"sb_hist_sel_{selected_filter}"
                hist_last_sel_key = f"sb_hist_df_last_sel_{selected_filter}"
                hist_clicked: list[int] = []
                if hist_df_event is not None:
                    try:
                        hist_clicked = list(hist_df_event.selection.rows)
                    except Exception:
                        hist_clicked = []
                if hist_clicked != st.session_state.get(hist_last_sel_key):
                    st.session_state[hist_last_sel_key] = list(hist_clicked)
                    if hist_clicked and 0 <= hist_clicked[0] < len(hist_ids):
                        st.session_state[hist_sel_key] = hist_ids[hist_clicked[0]]

                if hist_sel_key not in st.session_state or st.session_state[hist_sel_key] not in hist_ids:
                    st.session_state[hist_sel_key] = hist_ids[0]

                def _fmt_hist_option(sid: int) -> str:
                    it = hist_map[sid]
                    p = it.get("params", {})
                    orig_s = ",".join(p.get("origins", [])[:2]) or "?"
                    dest_s = ",".join(p.get("dests", [])[:4]) or "?"
                    dep_s = f"{p.get('dep_from', '')}..{p.get('dep_to', '')}"
                    n_s = f"{p.get('nmin', '')}-{p.get('nmax', '')}n"
                    return f"#{sid} | {orig_s} -> {dest_s} | {dep_s} | {n_s}"

                selected_hist_id = st.selectbox(
                    t("hist_select_label"),
                    options=hist_ids,
                    format_func=_fmt_hist_option,
                    key=hist_sel_key,
                )

                _render_saved_query_details_table(hist_map[selected_hist_id], is_en, _fmt_wd_list)

                st.button(
                    t("fav_load_btn"),
                    key=f"sb_hist_load_{selected_filter}",
                    width="stretch",
                    type="primary",
                    on_click=_cb_load_saved_search,
                    args=(hist_sel_key,),
                )

                prom_name_key = f"sb_hist_prom_name_{selected_filter}"
                st.text_input(
                    t("hist_promote_name_ph"),
                    placeholder=t("hist_promote_name_ph"),
                    key=prom_name_key,
                    label_visibility="collapsed",
                )
                st.button(
                    t("hist_promote_btn"),
                    key=f"sb_hist_promote_{selected_filter}",
                    width="stretch",
                    on_click=_cb_promote_history_item,
                    args=(hist_sel_key, prom_name_key),
                )
                st.button(
                    t("hist_delete_btn"),
                    key=f"sb_hist_del_{selected_filter}",
                    width="stretch",
                    on_click=_cb_delete_history_item,
                    args=(hist_sel_key,),
                )
                st.divider()
                st.button(
                    t("hist_clear_btn"),
                    key=f"sb_hist_clear_{selected_filter}",
                    width="stretch",
                    on_click=_cb_clear_search_history,
                    args=(selected_filter,),
                )
            else:
                st.caption(t("hist_empty"))


# ---------------------------------------------------------------------------
# Sidebar – settings
# ---------------------------------------------------------------------------
with st.sidebar:
    st.header(t("settings"))

    is_en_sb = st.session_state.get("lang", "EN") == "EN"
    risky_suffix = " (risky)" if is_en_sb else " (ryzykowne)"
    very_risky_suffix = " (VERY RISKY)" if is_en_sb else " (BARDZO RYZYKOWNE)"
    allowed_http_opts = list(range(1, safety.HARD_MAX_CALLS_PER_SEARCH + 1))
    if st.session_state.get("sidebar_max_http_calls") not in allowed_http_opts:
        st.session_state["sidebar_max_http_calls"] = safety.DEFAULT_MAX_CALLS_PER_SEARCH

    def _fmt_max_http_opt(v: int) -> str:
        if v >= 20:
            return f"{v}{very_risky_suffix}"
        if v >= 13:
            return f"{v}{risky_suffix}"
        return str(v)

    user_max_calls = st.select_slider(
        t("max_http_calls"),
        options=allowed_http_opts,
        format_func=_fmt_max_http_opt,
        help=f"Hard backend limit: {safety.HARD_MAX_CALLS_PER_SEARCH} (default: {safety.DEFAULT_MAX_CALLS_PER_SEARCH})",
        key="sidebar_max_http_calls",
    )
    active_eng_tab = st.session_state.get("last_active_engine_tab", "kiwi")
    if user_max_calls >= 15 and (active_eng_tab in ("kiwi", "combined") or user_max_calls >= 20):
        st.warning(
            f"**VERY RISKY (Kiwi MCP — {user_max_calls} HTTP/search):** Sending >= 15 sequential requests to "
            f"`mcp.kiwi.com` in one batch carries a high risk of **IP rate-limiting or temporary anti-bot ban**! "
            f"Keep slider <= 12 when using Kiwi MCP (high values up to {safety.HARD_MAX_CALLS_PER_SEARCH} are intended for paid SerpApi quota)."
            if is_en_sb
            else f"**BARDZO RYZYKOWNE (Kiwi MCP — {user_max_calls} HTTP/wyszukiwanie):** Wysłanie >= 15 zapytań z rzędu "
            f"do `mcp.kiwi.com` w jednej serii wiąże się z wysokim ryzykiem **blokady IP / bana anty-botowego**! "
            f"Dla Kiwi MCP zalecany limit <= 12 (wyższe wartości do {safety.HARD_MAX_CALLS_PER_SEARCH} służą głównie dla płatnego pakietu SerpApi)."
        )
    elif user_max_calls >= 8:
        st.caption(
            "Note: >= 8 requests per search may consume SerpApi quota faster or trigger Kiwi MCP throttling."
            if is_en_sb
            else "Uwaga: >= 8 zapytań na wyszukiwanie szybciej zużywa pakiet SerpApi i może spowolnić Kiwi MCP."
        )

    cache_ttl = st.slider(
        t("cache_ttl"),
        min_value=1,
        max_value=336,
        help="72h (3 days) recommended to preserve multi-session searches without wasting API quota.",
        key="sidebar_cache_ttl",
    )

    if st.button(t("clear_cache"), width="stretch"):
        conn = db.get_connection()
        try:
            db.clear_cache(conn)
        finally:
            conn.close()
        st.success(t("cache_cleared"))

    if st.button(t("sanitize_db"), width="stretch"):
        conn = db.get_connection()
        try:
            deleted_rows = db.cleanup_corrupted_flights(conn)
            expired_rows = db.purge_expired_cache(conn, cache_ttl)
        finally:
            conn.close()
        st.success(
            f"Removed {deleted_rows} corrupted row(s) and {expired_rows} expired row(s) from SQLite."
            if st.session_state.get("lang", "EN") == "EN"
            else f"Usunięto {deleted_rows} uszkodzonych oraz {expired_rows} wygasłych rekordów z SQLite."
        )

    st.divider()
    _render_saved_searches_sidebar_panel()

    st.divider()
    st.subheader(t("serpapi_key"))
    serpapi_key_input = st.text_input(
        "API Key",
        type="password",
        help=t("api_key_help"),
        key="sidebar_serpapi_key",
    )
    effective_api_key = serpapi_key_input or SERPAPI_API_KEY

    if effective_api_key:
        account = _get_cached_serpapi_account(effective_api_key, st.session_state.mock_mode)
        left = account.get("plan_searches_left", "?")
        st.metric(t("searches_left"), left)
    else:
        st.info(t("set_api_key"))

    st.divider()
    st.caption(
        f"{t('currency')}: {CURRENCY} | Cache: {cache_ttl}h | "
        f"{t('limit')}: {safety.HARD_MAX_CALLS_PER_SEARCH}/search"
    )


# ---------------------------------------------------------------------------
# Helper: airport multiselect with groups
# ---------------------------------------------------------------------------
def _compact_airport_selector(
    label_group: str,
    groups: dict[str, list[str]],
    key_prefix: str,
    manual_label: str | None = None,
    show_manual: bool = True,
    peer_prefixes: tuple[str, ...] = (),
) -> list[str]:
    """Interactive group/region selector + searchable airport multiselect with 3-tab sync."""
    group_names = list(groups.keys())
    groups_state_key = f"{key_prefix}_groups"
    prev_groups_key = f"{key_prefix}_prev_groups"
    apts_state_key = f"{key_prefix}_airports_ms"
    saved_groups_key = f"_saved_{key_prefix}_groups"
    saved_apts_key = f"_saved_{key_prefix}_airports"

    if groups_state_key not in st.session_state:
        restored_groups = [g for g in st.session_state.get(saved_groups_key, []) if g in group_names]
        st.session_state[groups_state_key] = restored_groups
        st.session_state[prev_groups_key] = list(restored_groups)
    else:
        _sanitize_multiselect_state(groups_state_key, group_names)

    if prev_groups_key not in st.session_state:
        st.session_state[prev_groups_key] = list(st.session_state.get(groups_state_key, []))
    if apts_state_key not in st.session_state:
        st.session_state[apts_state_key] = normalize_iata_list(st.session_state.get(saved_apts_key, []))

    selected_groups = st.multiselect(
        label_group,
        options=group_names,
        key=groups_state_key,
        on_change=_on_airport_groups_change,
        args=(key_prefix, peer_prefixes, groups),
    )

    st.session_state[apts_state_key] = normalize_iata_list(st.session_state.get(apts_state_key, []))

    prev_groups = st.session_state[prev_groups_key]
    if selected_groups != prev_groups:
        added_groups = [g for g in selected_groups if g not in prev_groups]
        removed_groups = [g for g in prev_groups if g not in selected_groups]
        current_apts = list(st.session_state[apts_state_key])

        for g in added_groups:
            for code in normalize_iata_list(groups.get(g, [])):
                if code not in current_apts:
                    current_apts.append(code)

        removed_codes = {code for g in removed_groups for code in normalize_iata_list(groups.get(g, []))}
        still_active_codes = {code for g in selected_groups for code in normalize_iata_list(groups.get(g, []))}
        codes_to_remove = removed_codes - still_active_codes
        current_apts = [c for c in current_apts if c not in codes_to_remove]

        st.session_state[apts_state_key] = normalize_iata_list(current_apts)
        st.session_state[prev_groups_key] = list(selected_groups)

    st.session_state[saved_groups_key] = list(selected_groups)
    st.session_state[saved_apts_key] = list(st.session_state[apts_state_key])

    group_airports = normalize_iata_list([c for g in selected_groups for c in groups.get(g, [])])
    all_known = list(dict.fromkeys(group_airports + st.session_state[apts_state_key] + sorted(AIRPORT_CITY_NAMES.keys())))

    is_en = st.session_state.get("lang", "EN") == "EN"
    box_label = (
        "Airports (type city, country or IATA, e.g. Egypt, Italy, KRK)"
        if is_en
        else "Lotniska (wpisz miasto, kraj lub kod, np. Egipt, Włochy, KRK)"
    )

    def _format_airport_option(code: str) -> str:
        lang = st.session_state.get("lang", "EN")
        city = get_localized_city_name(code)
        country = get_country_name(code, lang=lang)
        if country and country.lower() != city.lower():
            return f"{city}, {country} ({code})"
        return f"{city} ({code})"

    selected_airports = st.multiselect(
        box_label,
        options=all_known,
        format_func=_format_airport_option,
        key=apts_state_key,
        on_change=_on_airports_ms_change,
        args=(key_prefix, peer_prefixes),
    )

    clean_selected = normalize_iata_list(selected_airports)
    st.session_state[saved_apts_key] = list(clean_selected)
    return clean_selected


def _format_chunk_caption(airports: list[str], raw_selected_count: int | None = None) -> str:
    """Unified SerpApi 6-airport chunk efficiency caption (transparently notes metro expansion if enabled)."""
    clean = normalize_iata_list(airports)
    n_chunks = len(serpapi_client.chunk_airports(clean, 6))
    rem = len(clean) % 6
    free_slots = (6 - rem) if rem != 0 else 0
    extra_metro = (len(clean) - raw_selected_count) if (raw_selected_count is not None and len(clean) > raw_selected_count) else 0
    if st.session_state.get("lang", "EN") == "EN":
        prefix_txt = (
            f"{raw_selected_count} selected (+{extra_metro} metro) = {len(clean)} airports"
            if extra_metro > 0
            else f"{len(clean)} airports"
        )
        slot_hint = (
            f" — you can add {free_slots} more airport(s) for 0 extra API calls!"
            if free_slots > 0
            else " — full chunk of 6 (optimal API efficiency!)"
        )
        return f"{prefix_txt} → {n_chunks} chunk(s) of ≤6{slot_hint}"
    prefix_txt = (
        f"{raw_selected_count} wybrane (+{extra_metro} metro) = {len(clean)} lotnisk"
        if extra_metro > 0
        else f"{len(clean)} lotnisk"
    )
    slot_hint = (
        f" — możesz dodać jeszcze {free_slots} lotnisk(a) za 0 dodatkowych zapytań API!"
        if free_slots > 0
        else " — pełna paczka 6/6 (optymalne zużycie API!)"
    )
    return f"{prefix_txt} → {n_chunks} paczek po ≤6{slot_hint}"


def _format_combined_airport_caption(airports: list[str], peer_airports: list[str] | None = None, raw_selected_count: int | None = None) -> str:
    """Accurate dual-engine caption for Tab 3 (Combined): SerpApi ≤6 chunks + Kiwi origin×dest pairs."""
    clean = normalize_iata_list(airports)
    n_chunks = len(serpapi_client.chunk_airports(clean, 6))
    extra_metro = (len(clean) - raw_selected_count) if (raw_selected_count is not None and len(clean) > raw_selected_count) else 0
    pair_info = ""
    if peer_airports:
        clean_peer = normalize_iata_list(peer_airports)
        n_pairs = kiwi_mcp.count_kiwi_queries(clean_peer, clean)
        if st.session_state.get("lang", "EN") == "EN":
            pair_info = f" ({n_pairs} origin×dest pairs)"
        else:
            pair_info = f" ({n_pairs} par wylot×cel)"
    if st.session_state.get("lang", "EN") == "EN":
        cnt_lbl = f"{raw_selected_count}+{extra_metro}={len(clean)} airport(s)" if extra_metro > 0 else f"{len(clean)} airport(s)"
        return (
            f"{cnt_lbl} — SerpApi: {n_chunks} chunk(s) of ≤6 | "
            f"Kiwi MCP: each airport adds separate origin×dest pairs{pair_info}"
        )
    cnt_lbl = f"{raw_selected_count}+{extra_metro}={len(clean)} lotnisk(a)" if extra_metro > 0 else f"{len(clean)} lotnisk(a)"
    return (
        f"{cnt_lbl} — SerpApi: {n_chunks} paczek po ≤6 | "
        f"Kiwi MCP: każde lotnisko dodaje osobne pary wylot×cel{pair_info}"
    )


# ---------------------------------------------------------------------------
# Global Column Configuration for Tables (No "Book" column)
# ---------------------------------------------------------------------------
def get_column_config() -> dict:
    is_pl = st.session_state.get("lang", "EN") == "PL"
    total_help = (
        "Łączna cena podróży w obie strony w EUR (skonsolidowana cena pakietu dla Kiwi MCP / Round-Trip lub suma Wylot EUR + Powrót EUR dla składaków One-Way SQL Matcher)."
        if is_pl
        else "Total round-trip itinerary price in EUR (consolidated package price for Kiwi MCP / Round-Trip, or Out EUR + Ret EUR for One-Way SQL Matcher combos)."
    )
    out_help = (
        "Cena odcinka wylotowego One-Way w EUR. Dostępna dla składaków One-Way (SerpApi [Matcher]); pusta dla ofert Kiwi MCP / Round-Trip, które podają wyłącznie łączną cenę pakietu w Total EUR."
        if is_pl
        else "Outbound one-way leg price in EUR. Populated for One-Way combos (SerpApi [Matcher]); blank for Kiwi MCP / Round-Trip offers which only provide a consolidated Total EUR."
    )
    ret_help = (
        "Cena odcinka powrotnego One-Way w EUR. Dostępna dla składaków One-Way (SerpApi [Matcher]); pusta dla ofert Kiwi MCP / Round-Trip, które podają wyłącznie łączną cenę pakietu w Total EUR."
        if is_pl
        else "Return one-way leg price in EUR. Populated for One-Way combos (SerpApi [Matcher]); blank for Kiwi MCP / Round-Trip offers which only provide a consolidated Total EUR."
    )
    dur_help = (
        "Czas lotu: wylot + powrót (łącznie), np. 2h 15m + 2h 10m (4h 25m)."
        if is_pl
        else "Flight duration: outbound + return (total), e.g. 2h 15m + 2h 10m (4h 25m)."
    )
    return {
        "Destination": st.column_config.TextColumn("Kierunek" if is_pl else "Destination"),
        "Offers": st.column_config.NumberColumn("Oferty" if is_pl else "Offers", format="%d"),
        "Price Range": st.column_config.TextColumn("Rozpiętość cen" if is_pl else "Price Range"),
        "Price EUR": st.column_config.NumberColumn("Cena EUR" if is_pl else "Price EUR", format="%.2f €"),
        "Total EUR": st.column_config.NumberColumn("Total EUR", format="%.2f €", help=total_help),
        "Prev EUR": st.column_config.NumberColumn("Poprz. EUR" if is_pl else "Prev EUR", format="%.2f €"),
        "Delta EUR": st.column_config.NumberColumn("Zmiana EUR" if is_pl else "Delta EUR", format="%+.2f €"),
        "Price Watch": st.column_config.TextColumn("Zmiana ceny" if is_pl else "Price Watch"),
        "Out EUR": st.column_config.NumberColumn("Wylot EUR" if is_pl else "Out EUR", format="%.2f €", help=out_help),
        "Ret EUR": st.column_config.NumberColumn("Powrót EUR" if is_pl else "Ret EUR", format="%.2f €", help=ret_help),
        "Cena EUR": st.column_config.NumberColumn("Cena EUR" if is_pl else "Price EUR", format="%.2f €"),
        "Nights": st.column_config.NumberColumn("Noce" if is_pl else "Nights", format="%d"),
        "Stops": st.column_config.TextColumn("Przesiadki" if is_pl else "Stops"),
        "Duration": st.column_config.TextColumn("Czas lotu" if is_pl else "Duration", help=dur_help),
        "Age": st.column_config.TextColumn("Wiek" if is_pl else "Age"),
    }


def _format_carrier(airline: str, flight_no: str) -> str:
    """Format carrier and flight number without duplicating airline name."""
    airline = (airline or "").strip()
    flight_no = (flight_no or "").strip()
    if not airline:
        return flight_no
    if not flight_no:
        return airline
    if flight_no.lower().startswith(airline.lower()):
        return flight_no
    return f"{airline} {flight_no}".strip()


def _extract_clean_carrier_name(val: str) -> str:
    """Extract clean airline/carrier name by removing [MOCK] prefix and trailing flight number."""
    if val is None:
        return ""
    cleaned = re.sub(r"^\[MOCK\]\s*", "", str(val).strip(), flags=re.IGNORECASE).strip()
    if not cleaned:
        return ""
    stripped = re.sub(r"\s+(?:MOCK-)?(?:[A-Z0-9]{2,3}\s*)?\d+[A-Z]?$", "", cleaned, flags=re.IGNORECASE).strip()
    return stripped or cleaned


def _format_duration(out_min, ret_min=None, total_min=None) -> str:
    """Format leg and total durations readably (e.g. '2h 15m + 2h 05m (4h 20m)')."""
    def _hm(val) -> str:
        if val is None or val == "":
            return ""
        try:
            m_int = int(round(float(val)))
        except (TypeError, ValueError):
            return ""
        if m_int <= 0:
            return ""
        h, m = divmod(m_int, 60)
        if h > 0 and m > 0:
            return f"{h}h {m:02d}m"
        if h > 0:
            return f"{h}h 00m"
        return f"{m}m"

    o_s = _hm(out_min)
    r_s = _hm(ret_min)
    if o_s and r_s:
        tot_s = _hm(int(round(float(out_min))) + int(round(float(ret_min))))
        return f"{o_s} + {r_s} ({tot_s})" if tot_s else f"{o_s} + {r_s}"
    t_s = _hm(total_min)
    if t_s:
        return t_s
    return o_s or r_s


# ---------------------------------------------------------------------------
# Helper: format results tables (No "Book" column; includes Duration & arrival times)
# ---------------------------------------------------------------------------
def _format_matched_results(rows: list[dict]) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame()
    records = []
    for r in rows:
        mock_flag = " [MOCK]" if r.get("is_mock") else ""
        fetched_candidates = [r[k] for k in ("out_fetched_at", "ret_fetched_at") if r.get(k)]
        oldest_fetched = min(fetched_candidates) if fetched_candidates else None
        out_dep = str(r.get("out_dep_time") or "").strip()
        out_arr = str(r.get("out_arr_time") or "").strip()
        ret_dep = str(r.get("ret_dep_time") or "").strip()
        ret_arr = str(r.get("ret_arr_time") or "").strip()
        out_dt_str = f"{r['out_date']} {out_dep}-{out_arr}" if (out_dep and out_arr) else f"{r['out_date']} {out_dep}".strip()
        ret_dt_str = f"{r['ret_date']} {ret_dep}-{ret_arr}" if (ret_dep and ret_arr) else f"{r['ret_date']} {ret_dep}".strip()
        dur_str = _format_duration(
            r.get("out_duration_min"),
            r.get("ret_duration_min"),
            r.get("total_duration_min"),
        )
        records.append({
            "Total EUR": round(float(r["total_eur"]), 2),
            "Out EUR": round(float(r["price_out_eur"]), 2),
            "Ret EUR": round(float(r["price_ret_eur"]), 2),
            "Outbound": f"{r['out_orig']}->{r['out_dest']}",
            "Out Date": out_dt_str,
            "Out Airline": _format_carrier(r.get("out_airline", ""), r.get("out_flight_no", "")),
            "Return": f"{r['ret_orig']}->{r['ret_dest']}",
            "Ret Date": ret_dt_str,
            "Ret Airline": _format_carrier(r.get("ret_airline", ""), r.get("ret_flight_no", "")),
            "Nights": int(r["nights"]) if r.get("nights") is not None else None,
            "Stops": f"{r.get('out_stops', 0)}+{r.get('ret_stops', 0)}",
            "Duration": dur_str,
            "Source": f"{r.get('out_provider', '')}{mock_flag}",
            "Age": _format_age(oldest_fetched),
        })
    return pd.DataFrame(records)


def _format_kiwi_results(rows: list[dict]) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame()

    def _hm_local(val) -> str:
        if val is None or val == "":
            return ""
        try:
            mi = int(round(float(val)))
        except (TypeError, ValueError):
            return ""
        if mi <= 0:
            return ""
        h, m = divmod(mi, 60)
        return f"{h}h {m:02d}m" if h > 0 else f"{m}m"

    def _infer_mins(dep_s: str, arr_s: str) -> int | None:
        if len(dep_s) >= 5 and len(arr_s) >= 5 and ":" in dep_s and ":" in arr_s:
            try:
                d_h, d_m = int(dep_s[:2]), int(dep_s[3:5])
                a_h, a_m = int(arr_s[:2]), int(arr_s[3:5])
                diff = (a_h * 60 + a_m) - (d_h * 60 + d_m)
                if diff <= 0:
                    diff += 1440
                return diff if 15 <= diff <= 1440 else None
            except ValueError:
                return None
        return None

    records = []
    for r in rows:
        mock_flag = " [MOCK]" if r.get("is_mock") else ""
        ret_orig = r.get("return_orig_airport") or r.get("return_orig") or r.get("dest_airport") or ""
        ret_dest = r.get("return_dest_airport") or r.get("return_dest") or r.get("orig_airport") or ""

        total_price = round(float(r.get("price_eur", 0)), 2)
        out_price = round(float(r["price_outbound_eur"]), 2) if r.get("price_outbound_eur") is not None else None
        ret_price = round(float(r["price_return_eur"]), 2) if r.get("price_return_eur") is not None else None

        out_d = r.get("outbound_date") or r.get("flight_date") or ""
        out_dep = str(r.get("outbound_dep_time") or r.get("departure_time") or "").strip()
        out_arr = str(r.get("outbound_arr_time") or r.get("arrival_time") or "").strip()
        out_airline = r.get("outbound_airline") or r.get("airline") or ""
        out_fno = r.get("outbound_flight_no") or r.get("flight_no") or ""

        ret_d = r.get("return_date") or ""
        ret_dep = str(r.get("return_dep_time") or "").strip()
        ret_arr = str(r.get("return_arr_time") or "").strip()
        ret_airline = r.get("return_airline") or ""
        ret_fno = r.get("return_flight_no") or ""

        nights_val = r.get("nights")
        if nights_val in (None, "?") and out_d and ret_d:
            try:
                nights_val = (
                    datetime.strptime(str(ret_d)[:10], "%Y-%m-%d")
                    - datetime.strptime(str(out_d)[:10], "%Y-%m-%d")
                ).days
            except (ValueError, TypeError):
                nights_val = None
        else:
            try:
                nights_val = int(nights_val) if nights_val not in (None, "?") else None
            except (ValueError, TypeError):
                nights_val = None

        try:
            out_s = int(r.get("stops", 0) or 0)
        except (ValueError, TypeError):
            out_s = 0
        try:
            ret_s = int(r.get("return_stops", 0) or 0)
        except (ValueError, TypeError):
            ret_s = 0

        out_dur = r.get("outbound_duration_min") or _infer_mins(out_dep, out_arr)
        ret_dur = r.get("return_duration_min") or _infer_mins(ret_dep, ret_arr)
        tot_dur = r.get("duration_min")
        o_hm, r_hm, t_hm = _hm_local(out_dur), _hm_local(ret_dur), _hm_local(tot_dur)
        if o_hm and r_hm:
            sum_hm = _hm_local(int(round(float(out_dur))) + int(round(float(ret_dur))))
            dur_str = f"{o_hm} + {r_hm} ({sum_hm})"
        else:
            dur_str = t_hm or o_hm or r_hm

        out_dt_str = f"{out_d} {out_dep}-{out_arr}" if (out_d and out_dep and out_arr) else f"{out_d} {out_dep}".strip()
        ret_dt_str = f"{ret_d} {ret_dep}-{ret_arr}" if (ret_d and ret_dep and ret_arr) else f"{ret_d} {ret_dep}".strip()

        prov_raw = str(r.get("provider", ""))
        src_label = f"SerpApi [RT]{mock_flag}" if prov_raw.startswith("serpapi") else f"Kiwi{mock_flag}"

        rec = {
            "Total EUR": total_price,
            "Outbound": f"{r.get('orig_airport', '')}->{r.get('dest_airport', '')}",
            "Out Date": out_dt_str,
            "Out Airline": _format_carrier(out_airline, out_fno),
            "Return": f"{ret_orig}->{ret_dest}",
            "Ret Date": ret_dt_str,
            "Ret Airline": _format_carrier(ret_airline, ret_fno),
            "Nights": nights_val,
            "Stops": f"{out_s}+{ret_s}",
            "Duration": dur_str,
            "Source": src_label,
            "Age": _format_age(r.get("fetched_at")),
        }
        if out_price is not None:
            rec["Out EUR"] = out_price
        if ret_price is not None:
            rec["Ret EUR"] = ret_price

        records.append(rec)
    return pd.DataFrame(records)


_REGION_METRO_OPTIONS: list[str] = (
    list(DESTINATION_REGIONS.keys()) + [f"METRO: {m}" for m in METRO_GROUPS.keys()]
)


def _extract_dest_airports_from_regions_and_metros(selected_groups: list[str]) -> set[str]:
    """Resolve selected DESTINATION_REGIONS and METRO_GROUPS names into a set of IATA codes."""
    allowed: set[str] = set()
    for group_name in selected_groups:
        if group_name.startswith("METRO: "):
            metro_key = group_name[len("METRO: "):].strip()
            allowed.update(METRO_GROUPS.get(metro_key, []))
        elif group_name in DESTINATION_REGIONS:
            allowed.update(DESTINATION_REGIONS[group_name])
        elif group_name in METRO_GROUPS:
            allowed.update(METRO_GROUPS[group_name])
    return allowed


def _filter_df_by_dest_iata(df: pd.DataFrame, allowed_iata: set[str]) -> pd.DataFrame:
    """Keep rows whose destination airport matches any IATA code in allowed_iata."""
    if df.empty or not allowed_iata:
        return df

    def _matches_dest(row) -> bool:
        for col in ("dest_airport", "destination_airport", "IATA"):
            if col in row and str(row[col]).strip().upper() in allowed_iata:
                return True
        for col in ("Outbound", "outbound"):
            if col in row:
                parts = str(row[col]).replace("→", "->").split("->")
                if len(parts) == 2 and parts[1].strip().upper() in allowed_iata:
                    return True
        for col in ("Return", "inbound"):
            if col in row:
                parts = str(row[col]).replace("→", "->").split("->")
                if len(parts) == 2 and parts[0].strip().upper() in allowed_iata:
                    return True
        return False

    return df[df.apply(_matches_dest, axis=1)]


def _apply_column_value_extractor(df: pd.DataFrame, key_prefix: str) -> pd.DataFrame:
    """Pozwala wybrać jedną lub więcej kolumn oraz region/metro i wyodrębnić z nich tylko wskazane wartości."""
    if df.empty:
        return df
    with st.expander(t("col_filter_title"), expanded=False):
        filtered = df.copy()
        reg_key = f"{key_prefix}_col_ext_reg_metro"
        _sanitize_multiselect_state(reg_key, _REGION_METRO_OPTIONS)
        sel_reg_metro = st.multiselect(
            t("flt_region_metro"),
            options=_REGION_METRO_OPTIONS,
            key=reg_key,
        )
        if sel_reg_metro:
            allowed_iata = _extract_dest_airports_from_regions_and_metros(sel_reg_metro)
            filtered = _filter_df_by_dest_iata(filtered, allowed_iata)

        avail_cols = list(filtered.columns)
        cols_key = f"{key_prefix}_col_ext_cols"
        _sanitize_multiselect_state(cols_key, avail_cols)
        cols_to_filter = st.multiselect(
            t("col_filter_select_cols"),
            options=avail_cols,
            key=cols_key,
        )
        if cols_to_filter:
            base_filtered = filtered
            active_selections: list[tuple[str, list[str]]] = []
            f_cols = st.columns(min(len(cols_to_filter), 4))
            for idx, col_name in enumerate(cols_to_filter):
                with f_cols[idx % len(f_cols)]:
                    unique_vals = sorted(base_filtered[col_name].dropna().astype(str).unique().tolist())
                    val_key = f"{key_prefix}_col_ext_val_{col_name}"
                    _sanitize_multiselect_state(val_key, unique_vals)
                    selected_vals = st.multiselect(
                        f"{col_name}",
                        options=unique_vals,
                        key=val_key,
                    )
                    if selected_vals:
                        active_selections.append((col_name, selected_vals))
            for col_name, selected_vals in active_selections:
                filtered = filtered[filtered[col_name].astype(str).isin(selected_vals)]
        return filtered


def _extract_max_leg_stops(val) -> int | None:
    """Return max single-leg stops from '0+1', '0', etc."""
    if val is None:
        return None
    s = str(val).strip()
    if not s:
        return None
    nums = [int(x) for x in re.findall(r"\d+", s)]
    return max(nums) if nums else None


def _extract_max_leg_duration_min(val) -> int | None:
    """Return max single-leg duration in minutes from '2h 15m + 2h 05m (4h 20m)' or '2h 30m'."""
    if val is None:
        return None
    if isinstance(val, (int, float)):
        return int(round(val)) if val > 0 else None
    s = str(val).strip()
    if not s:
        return None
    # Strip parenthesized total '(4h 20m)' when per-leg durations precede it
    legs_part = s.split("(")[0].strip() or s
    leg_chunks = [c.strip() for c in legs_part.split("+") if c.strip()]
    parsed_legs: list[int] = []
    for chunk in leg_chunks:
        if chunk.isdigit():
            v_i = int(chunk)
            if v_i > 0:
                parsed_legs.append(v_i)
            continue
        hm = re.search(r"(?:(\d+)\s*h)?\s*(?:(\d+)\s*m)?", chunk.lower())
        if hm and (hm.group(1) or hm.group(2)):
            mins = int(hm.group(1) or 0) * 60 + int(hm.group(2) or 0)
            if mins > 0:
                parsed_legs.append(mins)
    return max(parsed_legs) if parsed_legs else None


def _apply_local_filters(df: pd.DataFrame, key_prefix: str) -> pd.DataFrame:
    if df.empty:
        return df

    filtered = df.copy()
    is_en = st.session_state.get("lang", "EN") == "EN"

    out_date_col = next((c for c in ["Out Date", "Wylot", "out_date", "flight_date"] if c in df.columns), None)
    ret_date_col = next((c for c in ["Ret Date", "Powrót", "ret_date", "return_date"] if c in df.columns), None)
    nights_col = next((c for c in ["Nights", "Noce", "nights"] if c in df.columns), None)
    price_col = next((c for c in ["Total EUR", "Price EUR", "Cena EUR", "price_eur", "total_eur"] if c in df.columns), None)
    airline_cols = [c for c in df.columns if any(k in c for k in ["Airline", "Linia", "airline"])]
    stops_col = next((c for c in ["Stops", "stops"] if c in df.columns), None)
    dur_col = next((c for c in ["Duration", "duration_min"] if c in df.columns), None)

    min_out_d, max_out_d = None, None
    if out_date_col:
        try:
            valid_out_dates = [
                datetime.strptime(str(v)[:10], "%Y-%m-%d").date()
                for v in df[out_date_col].dropna()
                if len(str(v)) >= 10 and str(v)[:10].replace("-", "").isdigit()
            ]
            if valid_out_dates:
                min_out_d = min(valid_out_dates)
                max_out_d = max(valid_out_dates)
        except Exception:
            pass

    min_ret_d, max_ret_d = None, None
    if ret_date_col:
        try:
            valid_ret_dates = [
                datetime.strptime(str(v)[:10], "%Y-%m-%d").date()
                for v in df[ret_date_col].dropna()
                if len(str(v)) >= 10 and str(v)[:10].replace("-", "").isdigit()
            ]
            if valid_ret_dates:
                min_ret_d = min(valid_ret_dates)
                max_ret_d = max(valid_ret_dates)
        except Exception:
            pass

    min_n_val, max_n_val = 1, 30
    if nights_col:
        numeric_nights = pd.to_numeric(df[nights_col], errors="coerce").dropna()
        if not numeric_nights.empty:
            min_n_val = max(0, int(numeric_nights.min()))
            max_n_val = max(min_n_val, int(numeric_nights.max()))

    max_p_val = 500
    if price_col:
        num_p = pd.to_numeric(df[price_col], errors="coerce").dropna()
        if not num_p.empty:
            max_p_val = max(500, int(num_p.max()) + 10)

    min_dur_m, max_dur_m = None, None
    if dur_col:
        obs_durs = [
            d for d in (df[dur_col].apply(_extract_max_leg_duration_min).tolist())
            if d is not None and d > 0
        ]
        if obs_durs:
            min_dur_m = max(30, (min(obs_durs) // 15) * 15)
            max_dur_m = ((max(obs_durs) + 14) // 15) * 15

    avail_airports: set[str] = set()
    if "Outbound" in df.columns:
        for val in df["Outbound"].dropna():
            parts = str(val).replace("→", "->").split("->")
            if len(parts) == 2 and parts[1].strip():
                avail_airports.add(parts[1].strip())
    if "Return" in df.columns:
        for val in df["Return"].dropna():
            parts = str(val).replace("→", "->").split("->")
            if len(parts) == 2 and parts[0].strip():
                avail_airports.add(parts[0].strip())
    if "dest_airport" in df.columns:
        avail_airports.update(str(x).strip() for x in df["dest_airport"].dropna() if str(x).strip())
    if "IATA" in df.columns:
        avail_airports.update(str(x).strip() for x in df["IATA"].dropna() if str(x).strip())
    if "destination_airport" in df.columns:
        avail_airports.update(str(x).strip() for x in df["destination_airport"].dropna() if str(x).strip())

    all_airlines: set[str] = set()
    for c in airline_cols:
        for v in df[c].dropna().unique():
            clean_carrier = _extract_clean_carrier_name(v)
            if clean_carrier:
                all_airlines.add(clean_carrier)

    sorted_avail_apts = sorted(avail_airports)
    sorted_all_airlines = sorted(all_airlines)

    sig_payload = json.dumps(
        [list(df.columns), sorted_avail_apts, sorted_all_airlines],
        ensure_ascii=True,
    )
    sig_hash = hashlib.sha256(sig_payload.encode()).hexdigest()[:8]
    data_sig = (
        f"{len(df)}_{min_out_d}_{max_out_d}_{min_ret_d}_{max_ret_d}_"
        f"{min_n_val}_{max_n_val}_{max_p_val}_{max_dur_m}_{sig_hash}"
    )

    # ROW 1: Dep range, Ret range, Nights, Max price (€), Max stops / leg, Max leg duration
    r1_c1, r1_c2, r1_c3, r1_c4, r1_c5, r1_c6 = st.columns([2.1, 2.1, 1.8, 1.3, 1.3, 1.8])

    with r1_c1:
        if min_out_d and max_out_d and min_out_d < max_out_d:
            flt_out_range = st.date_input(
                t("flt_dep_range"),
                value=(min_out_d, max_out_d),
                min_value=min_out_d,
                max_value=max_out_d,
                format="YYYY-MM-DD",
                key=f"{key_prefix}_flt_out_{data_sig}",
            )
        elif min_out_d:
            st.caption(f"{t('dep_from')}: {min_out_d}")
            flt_out_range = (min_out_d, min_out_d)
        else:
            flt_out_range = None

    with r1_c2:
        if min_ret_d and max_ret_d and min_ret_d < max_ret_d:
            flt_ret_range = st.date_input(
                t("flt_ret_range"),
                value=(min_ret_d, max_ret_d),
                min_value=min_ret_d,
                max_value=max_ret_d,
                format="YYYY-MM-DD",
                key=f"{key_prefix}_flt_ret_{data_sig}",
            )
        elif min_ret_d:
            st.caption(f"{t('ret_from')}: {min_ret_d}")
            flt_ret_range = (min_ret_d, min_ret_d)
        else:
            flt_ret_range = None

    with r1_c3:
        if nights_col and min_n_val < max_n_val:
            flt_nights = st.slider(
                t("flt_nights"),
                min_value=min_n_val,
                max_value=max_n_val,
                value=(min_n_val, max_n_val),
                step=1,
                key=f"{key_prefix}_flt_n_{data_sig}",
            )
        elif nights_col:
            flt_nights = (min_n_val, max_n_val)
            st.caption(f"{t('min_nights')}: {min_n_val}")
        else:
            flt_nights = None

    with r1_c4:
        flt_max_price = st.number_input(
            t("flt_max_price"),
            min_value=0,
            max_value=max(2000, max_p_val + 100),
            value=max_p_val,
            step=10,
            key=f"{key_prefix}_flt_maxp_{data_sig}",
        )

    with r1_c5:
        stops_opts = ["any", "0", "1", "2"]
        flt_max_stops_sel = st.selectbox(
            t("flt_max_stops"),
            options=stops_opts,
            index=0,
            format_func=lambda s: (
                ("Any" if is_en else "Dowolnie") if s == "any"
                else (("0 (Direct)" if is_en else "0 (Bezp.)") if s == "0" else f"<= {s}")
            ),
            key=f"{key_prefix}_flt_maxstops_{data_sig}",
        )

    with r1_c6:
        if dur_col and min_dur_m is not None and max_dur_m is not None and min_dur_m < max_dur_m:
            dur_step = 15
            dur_opts = list(range(min_dur_m, max_dur_m + dur_step, dur_step))
            if max_dur_m not in dur_opts:
                dur_opts.append(max_dur_m)
            flt_max_dur = st.select_slider(
                t("flt_max_dur"),
                options=dur_opts,
                value=dur_opts[-1],
                format_func=lambda m: f"{m // 60}h {m % 60:02d}m",
                key=f"{key_prefix}_flt_maxdur_{data_sig}",
            )
            max_dur_bound = dur_opts[-1]
        elif dur_col and max_dur_m is not None:
            st.caption(f"{t('flt_max_dur')}: {max_dur_m // 60}h {max_dur_m % 60:02d}m")
            flt_max_dur = max_dur_m
            max_dur_bound = max_dur_m
        else:
            flt_max_dur = None
            max_dur_bound = None

    # ROW 2: Region/Metro, Airports, Dep weekdays, Ret weekdays, Carriers, Direct only shortcut
    r2_c0, r2_c1, r2_c2, r2_c3, r2_c4, r2_c5 = st.columns([2.2, 1.8, 1.8, 1.8, 2.0, 1.4])

    with r2_c0:
        rm_key = f"{key_prefix}_flt_reg_metro_{data_sig}"
        _sanitize_multiselect_state(rm_key, _REGION_METRO_OPTIONS)
        sel_reg_metro = st.multiselect(
            t("flt_region_metro"),
            options=_REGION_METRO_OPTIONS,
            key=rm_key,
        )

    with r2_c1:
        apt_key = f"{key_prefix}_flt_airports_{data_sig}"
        _sanitize_multiselect_state(apt_key, sorted_avail_apts)
        sel_airports = st.multiselect(
            t("flt_airports"),
            sorted_avail_apts,
            key=apt_key,
        )

    with r2_c2:
        owd_key = f"{key_prefix}_flt_owd_{data_sig}"
        _sanitize_multiselect_state(owd_key, WEEKDAYS_PL)
        flt_owd = st.multiselect(
            t("dep_weekdays"),
            options=WEEKDAYS_PL,
            default=WEEKDAYS_PL,
            format_func=lambda wd: WEEKDAY_PL_TO_EN.get(wd, wd) if st.session_state.get("lang", "EN") == "EN" else wd,
            key=owd_key,
        )

    with r2_c3:
        rwd_key = f"{key_prefix}_flt_rwd_{data_sig}"
        _sanitize_multiselect_state(rwd_key, WEEKDAYS_PL)
        flt_rwd = st.multiselect(
            t("ret_weekdays"),
            options=WEEKDAYS_PL,
            default=WEEKDAYS_PL,
            format_func=lambda wd: WEEKDAY_PL_TO_EN.get(wd, wd) if st.session_state.get("lang", "EN") == "EN" else wd,
            key=rwd_key,
        )

    with r2_c4:
        al_key = f"{key_prefix}_flt_al_{data_sig}"
        _sanitize_multiselect_state(al_key, sorted_all_airlines)
        selected_airlines = st.multiselect(
            t("flt_airlines"),
            sorted_all_airlines,
            key=al_key,
        )

    with r2_c5:
        st.write("")
        direct_only = st.checkbox(
            t("flt_direct"),
            key=f"{key_prefix}_flt_dir_{data_sig}",
        )

    # --- APPLY FILTERS IN MEMORY ---
    if out_date_col and flt_out_range and isinstance(flt_out_range, (list, tuple)) and len(flt_out_range) == 2:
        d_start, d_end = flt_out_range[0].strftime("%Y-%m-%d"), flt_out_range[1].strftime("%Y-%m-%d")
        filtered = filtered[filtered[out_date_col].astype(str).str[:10].between(d_start, d_end)]

    if ret_date_col and flt_ret_range and isinstance(flt_ret_range, (list, tuple)) and len(flt_ret_range) == 2:
        rd_start, rd_end = flt_ret_range[0].strftime("%Y-%m-%d"), flt_ret_range[1].strftime("%Y-%m-%d")
        filtered = filtered[filtered[ret_date_col].astype(str).str[:10].between(rd_start, rd_end)]

    if nights_col and flt_nights:
        num_nights = pd.to_numeric(filtered[nights_col], errors="coerce")
        keep_na_nights = (flt_nights == (min_n_val, max_n_val)) & num_nights.isna()
        filtered = filtered[((num_nights >= flt_nights[0]) & (num_nights <= flt_nights[1])) | keep_na_nights]

    if price_col:
        num_price = pd.to_numeric(filtered[price_col], errors="coerce").fillna(float("inf"))
        filtered = filtered[num_price <= flt_max_price]

    if stops_col:
        eff_max_stops: int | None = 0 if direct_only else (int(flt_max_stops_sel) if flt_max_stops_sel != "any" else None)
        if eff_max_stops is not None:
            filtered = filtered[
                filtered[stops_col].apply(
                    lambda v: (_extract_max_leg_stops(v) is not None and _extract_max_leg_stops(v) <= eff_max_stops)
                )
            ]

    if dur_col and flt_max_dur is not None and max_dur_bound is not None and flt_max_dur < max_dur_bound:
        filtered = filtered[
            filtered[dur_col].apply(
                lambda v: (_extract_max_leg_duration_min(v) is not None and _extract_max_leg_duration_min(v) <= flt_max_dur)
            )
        ]

    if sel_reg_metro:
        allowed_reg_iata = _extract_dest_airports_from_regions_and_metros(sel_reg_metro)
        filtered = _filter_df_by_dest_iata(filtered, allowed_reg_iata)

    if sel_airports:
        def _matches_airport(row):
            if "Outbound" in row:
                parts = str(row["Outbound"]).replace("→", "->").split("->")
                if len(parts) == 2 and parts[1].strip() in sel_airports:
                    return True
            if "dest_airport" in row and str(row["dest_airport"]).strip() in sel_airports:
                return True
            if "IATA" in row and str(row["IATA"]).strip() in sel_airports:
                return True
            if "destination_airport" in row and str(row["destination_airport"]).strip() in sel_airports:
                return True
            if "Return" in row:
                parts = str(row["Return"]).replace("→", "->").split("->")
                if len(parts) == 2 and parts[0].strip() in sel_airports:
                    return True
            return False
        filtered = filtered[filtered.apply(_matches_airport, axis=1)]

    if out_date_col and flt_owd is not None and len(flt_owd) < 7:
        allowed_owd_indices = {WEEKDAY_INDEX_MAP[w] for w in flt_owd if w in WEEKDAY_INDEX_MAP}
        def _match_out_wd(val):
            try:
                dt = datetime.strptime(str(val)[:10], "%Y-%m-%d")
                return dt.weekday() in allowed_owd_indices
            except Exception:
                return bool(allowed_owd_indices)
        filtered = filtered[filtered[out_date_col].apply(_match_out_wd)]

    if ret_date_col and flt_rwd is not None and len(flt_rwd) < 7:
        allowed_rwd_indices = {WEEKDAY_INDEX_MAP[w] for w in flt_rwd if w in WEEKDAY_INDEX_MAP}
        def _match_ret_wd(val):
            try:
                dt = datetime.strptime(str(val)[:10], "%Y-%m-%d")
                return dt.weekday() in allowed_rwd_indices
            except Exception:
                return bool(allowed_rwd_indices)
        filtered = filtered[filtered[ret_date_col].apply(_match_ret_wd)]

    if selected_airlines and airline_cols:
        selected_lower = {al.lower() for al in selected_airlines}
        mask = pd.Series(False, index=filtered.index)
        for col_name in airline_cols:
            if col_name in filtered.columns:
                mask |= filtered[col_name].apply(
                    lambda cell: (
                        _extract_clean_carrier_name(cell).lower() in selected_lower
                        or any(al in str(cell).lower() for al in selected_lower)
                    )
                )
        filtered = filtered[mask]

    filtered = _apply_column_value_extractor(filtered, key_prefix)
    return filtered


def _filter_rows_by_unified_schedule(
    rows: list[dict],
    out_date_from: str | None = None,
    out_date_to: str | None = None,
    ret_date_from: str | None = None,
    ret_date_to: str | None = None,
    min_nights: int | None = None,
    max_nights: int | None = None,
    out_weekdays: list[str] | None = None,
    ret_weekdays: list[str] | None = None,
    direct_only: bool = False,
    max_price_eur: float | None = None,
) -> list[dict]:
    """Filter flight dicts across all tabs by unified schedule parameters."""
    if not rows:
        return []

    allowed_out_indices: set[int] | None = None
    if out_weekdays is not None:
        allowed_out_indices = {WEEKDAY_INDEX_MAP[w] for w in out_weekdays if w in WEEKDAY_INDEX_MAP}
        if not allowed_out_indices:
            return []

    allowed_ret_indices: set[int] | None = None
    if ret_weekdays is not None:
        allowed_ret_indices = {WEEKDAY_INDEX_MAP[w] for w in ret_weekdays if w in WEEKDAY_INDEX_MAP}
        if not allowed_ret_indices:
            return []

    filtered = []
    for r in rows:
        if direct_only:
            stops = r.get("stops", 0)
            ret_stops = r.get("return_stops", 0)
            try:
                if int(stops or 0) > 0 or int(ret_stops or 0) > 0:
                    continue
            except (ValueError, TypeError):
                pass

        if max_price_eur is not None and max_price_eur > 0:
            try:
                price = float(r.get("price_eur") if r.get("price_eur") is not None else r.get("total_eur", 0))
                if price > max_price_eur:
                    continue
            except (ValueError, TypeError):
                pass

        out_d_str = str(r.get("outbound_date") or r.get("out_date") or r.get("flight_date") or "").strip()
        ret_d_str = str(r.get("return_date") or r.get("ret_date") or "").strip()

        if not out_d_str and (out_date_from or out_date_to):
            continue
        if out_d_str:
            clean_out = out_d_str[:10]
            if out_date_from and clean_out < out_date_from:
                continue
            if out_date_to and clean_out > out_date_to:
                continue
            if allowed_out_indices is not None:
                try:
                    dt_out = datetime.strptime(clean_out, "%Y-%m-%d")
                    if dt_out.weekday() not in allowed_out_indices:
                        continue
                except (ValueError, TypeError):
                    pass

        if not ret_d_str and (ret_date_from or ret_date_to or min_nights is not None or max_nights is not None):
            if r.get("direction") == "roundtrip":
                continue
        if ret_d_str:
            clean_ret = ret_d_str[:10]
            if ret_date_from and clean_ret < ret_date_from:
                continue
            if ret_date_to and clean_ret > ret_date_to:
                continue
            if allowed_ret_indices is not None:
                try:
                    dt_ret = datetime.strptime(clean_ret, "%Y-%m-%d")
                    if dt_ret.weekday() not in allowed_ret_indices:
                        continue
                except (ValueError, TypeError):
                    pass

        raw_nights = r.get("nights")
        nights_val: int | None = None
        if raw_nights not in (None, "?", ""):
            try:
                nights_val = int(float(raw_nights))
            except (ValueError, TypeError):
                nights_val = None
        if nights_val is None and out_d_str and ret_d_str:
            try:
                d1 = datetime.strptime(out_d_str[:10], "%Y-%m-%d")
                d2 = datetime.strptime(ret_d_str[:10], "%Y-%m-%d")
                nights_val = (d2 - d1).days
            except (ValueError, TypeError):
                nights_val = None

        if nights_val is not None:
            if min_nights is not None and nights_val < min_nights:
                continue
            if max_nights is not None and nights_val > max_nights:
                continue

        if nights_val is not None and r.get("nights") != nights_val:
            r = {**r, "nights": nights_val}

        filtered.append(r)

    return filtered


def _generate_dates_in_range(
    date_from: datetime,
    date_to: datetime,
    allowed_weekdays: list[str] | None = None,
) -> list[str]:
    """Generate list of ISO date strings in range, filtered by weekday."""
    dates = []
    current = date_from
    allowed_indices = (
        {WEEKDAY_INDEX_MAP[w] for w in allowed_weekdays if w in WEEKDAY_INDEX_MAP}
        if allowed_weekdays is not None
        else None
    )
    while current <= date_to:
        if allowed_indices is None or current.weekday() in allowed_indices:
            dates.append(current.strftime("%Y-%m-%d"))
        current += timedelta(days=1)
    return dates


def _sync_weekdays_with_date_range(
    d_from,
    d_to,
    wd_state_key: str,
    prev_range_key: str,
) -> None:
    """Auto-update weekday multiselect when date range changes."""
    if not d_from or not d_to:
        return
    if wd_state_key not in st.session_state:
        st.session_state[wd_state_key] = list(WEEKDAYS_PL)

    cur_range = (str(d_from), str(d_to))
    if st.session_state.get(prev_range_key) != cur_range:
        st.session_state[prev_range_key] = cur_range
        span_days = (d_to - d_from).days
        if 0 <= span_days < 6:  # 1 to 6 days inclusive
            present_wds = set()
            curr = d_from
            while curr <= d_to:
                present_wds.add(WEEKDAY_MAP[curr.weekday()])
                curr += timedelta(days=1)
            st.session_state[wd_state_key] = [w for w in WEEKDAYS_PL if w in present_wds]
        elif span_days >= 6:
            st.session_state[wd_state_key] = list(WEEKDAYS_PL)


def _validate_schedule_inputs(
    dep_from,
    dep_to,
    ret_from,
    ret_to,
    nmin: int,
    nmax: int,
) -> str | None:
    """Validate schedule input logic. Returns error message or None."""
    is_pl = st.session_state.get("lang", "EN") == "PL"
    if dep_to < dep_from:
        return (
            "Data 'Wylot DO' nie może być wcześniejsza niż 'Wylot OD'."
            if is_pl
            else "Departure 'TO' date cannot be earlier than 'FROM' date."
        )
    if ret_to < ret_from:
        return (
            "Data 'Powrót DO' nie może być wcześniejsza niż 'Powrót OD'."
            if is_pl
            else "Return 'TO' date cannot be earlier than 'FROM' date."
        )
    if ret_to < dep_from:
        return (
            "Data 'Powrót DO' nie może być wcześniejsza niż 'Wylot OD'."
            if is_pl
            else "Return 'TO' date cannot be earlier than Departure 'FROM' date."
        )
    if nmin > nmax:
        return (
            "Minimalna liczba nocy nie może być większa niż maksymalna."
            if is_pl
            else "Minimum nights cannot be greater than maximum nights."
        )
    return None


def _compute_return_dates(
    out_dates: list[str],
    nmin: int,
    nmax: int,
    ret_wd: list[str],
    ret_from_limit: str | None = None,
    ret_to_limit: str | None = None,
) -> list[str]:
    """Generate sorted return dates from outbound dates + stay bounds + allowed return weekdays."""
    ret_set: set[str] = set()
    ret_indices = {WEEKDAY_INDEX_MAP[w] for w in ret_wd if w in WEEKDAY_INDEX_MAP}
    for od in out_dates:
        d = datetime.strptime(od, "%Y-%m-%d")
        for n in range(nmin, nmax + 1):
            rd = d + timedelta(days=n)
            rd_str = rd.strftime("%Y-%m-%d")
            if ret_from_limit and rd_str < ret_from_limit:
                continue
            if ret_to_limit and rd_str > ret_to_limit:
                continue
            if rd.weekday() in ret_indices:
                ret_set.add(rd_str)
    return sorted(ret_set)


def _build_serpapi_chunk_pairs(origins: list[str], dests: list[str]) -> list[tuple[list[str], list[str]]]:
    """Build (origin_chunk, dest_chunk) pairs of <=6 IATA codes with overlapping codes stripped."""
    o_chunks = serpapi_client.chunk_airports(origins, 6)
    d_chunks = serpapi_client.chunk_airports(dests, 6)
    pairs: list[tuple[list[str], list[str]]] = []
    for oc in o_chunks:
        oc_set = set(oc)
        for dc in d_chunks:
            dc_clean = [c for c in dc if c not in oc_set]
            if dc_clean:
                pairs.append((oc, dc_clean))
    return pairs


def _filter_rt_return_origin(rows: list[dict], origins: list[str], allow_diff_return: bool) -> list[dict]:
    """Enforce return landing airport alignment (same airport vs any selected origin airport)."""
    origins_set = set(normalize_iata_list(origins))
    out: list[dict] = []
    for r in rows:
        orig_apt = str(r.get("orig_airport") or "").strip().upper()
        ret_dest = str(
            r.get("return_dest_airport") or r.get("return_dest") or orig_apt
        ).strip().upper()
        if allow_diff_return:
            if ret_dest and origins_set and ret_dest not in origins_set:
                continue
        else:
            if ret_dest and orig_apt and ret_dest != orig_apt:
                continue
        out.append(r)
    return out


_COMBINED_COLS = [
    "Total EUR", "Out EUR", "Ret EUR",
    "Outbound", "Out Date", "Out Airline",
    "Return", "Ret Date", "Ret Airline",
    "Nights", "Stops", "Duration", "Source", "Age",
]


def _build_combined_results_df(
    conn,
    origins: list[str],
    dests: list[str],
    dep_from: str,
    dep_to: str,
    ret_from: str,
    ret_to: str,
    nmin: int,
    nmax: int,
    out_weekdays: list[str],
    ret_weekdays: list[str],
    allow_diff_return: bool = False,
    direct_only: bool = False,
    max_price_eur: float | None = None,
    is_mock: bool = False,
    expand_metro: bool = True,
    excluded_dest_airports: list[str] | None = None,
    ttl_hours: float | None = None,
) -> pd.DataFrame:
    """Merge Kiwi MCP, SerpApi One-Way SQL Matcher, and SerpApi Round-Trip results from SQLite."""
    clean_origins = normalize_iata_list(origins)
    excl_set = set(normalize_iata_list(excluded_dest_airports)) if excluded_dest_airports else set()
    clean_dests = [d for d in normalize_iata_list(dests) if d not in excl_set]
    if not clean_origins or not clean_dests:
        return pd.DataFrame(columns=_COMBINED_COLS)

    def _hm_c(val) -> str:
        if val is None or val == "":
            return ""
        try:
            mi = int(round(float(val)))
        except (TypeError, ValueError):
            return ""
        if mi <= 0:
            return ""
        h, m = divmod(mi, 60)
        return f"{h}h {m:02d}m" if h > 0 else f"{m}m"

    def _fmt_dur_c(o_m, r_m=None, tot_m=None) -> str:
        o_s, r_s, t_s = _hm_c(o_m), _hm_c(r_m), _hm_c(tot_m)
        if o_s and r_s:
            s_tot = _hm_c(int(round(float(o_m))) + int(round(float(r_m))))
            return f"{o_s} + {r_s} ({s_tot})"
        return t_s or o_s or r_s

    def _fmt_dt_c(d_s: str, dep_s: str, arr_s: str) -> str:
        dep_c = (dep_s or "").strip()
        arr_c = (arr_s or "").strip()
        if d_s and dep_c and arr_c:
            return f"{d_s} {dep_c}-{arr_c}"
        return f"{d_s} {dep_c}".strip()

    mock_suffix = " [MOCK]" if is_mock else ""
    max_p = float(max_price_eur) if (max_price_eur is not None and max_price_eur > 0) else None
    combined_records: list[dict] = []

    # 1. Kiwi MCP (roundtrip offers)
    kiwi_raw = db.query_flights_by_criteria(
        conn,
        origins=clean_origins,
        dests=clean_dests,
        direction="roundtrip",
        provider="mock" if is_mock else "kiwi_mcp",
        date_from=dep_from,
        date_to=dep_to,
        is_mock=is_mock,
        ttl_hours=ttl_hours,
    )
    kiwi_raw = _filter_rt_return_origin(kiwi_raw, clean_origins, allow_diff_return)
    kiwi_filtered = _filter_rows_by_unified_schedule(
        kiwi_raw,
        out_date_from=dep_from,
        out_date_to=dep_to,
        ret_date_from=ret_from,
        ret_date_to=ret_to,
        min_nights=nmin,
        max_nights=nmax,
        out_weekdays=out_weekdays,
        ret_weekdays=ret_weekdays,
        direct_only=direct_only,
        max_price_eur=max_p,
    )
    for r in kiwi_filtered:
        ret_orig = str(r.get("return_orig_airport") or r.get("return_orig") or r.get("dest_airport") or "").strip().upper()
        if excl_set and ret_orig in excl_set:
            continue
        ret_dest = r.get("return_dest_airport") or r.get("return_dest") or r.get("orig_airport") or ""
        out_d = r.get("outbound_date") or r.get("flight_date") or ""
        out_dep = r.get("outbound_dep_time") or r.get("departure_time") or ""
        out_arr = r.get("outbound_arr_time") or r.get("arrival_time") or ""
        out_al = r.get("outbound_airline") or r.get("airline") or ""
        out_fno = r.get("outbound_flight_no") or r.get("flight_no") or ""
        ret_d = r.get("return_date") or ""
        ret_dep = r.get("return_dep_time") or ""
        ret_arr = r.get("return_arr_time") or ""
        ret_al = r.get("return_airline") or ""
        ret_fno = r.get("return_flight_no") or ""
        out_s = int(r.get("stops", 0)) if isinstance(r.get("stops"), (int, float)) else 0
        ret_s = int(r.get("return_stops", 0)) if isinstance(r.get("return_stops"), (int, float)) else 0
        combined_records.append({
            "Total EUR": round(float(r.get("price_eur", 0)), 2),
            "Out EUR": round(float(r["price_outbound_eur"]), 2) if r.get("price_outbound_eur") is not None else None,
            "Ret EUR": round(float(r["price_return_eur"]), 2) if r.get("price_return_eur") is not None else None,
            "Outbound": f"{r.get('orig_airport', '')}->{r.get('dest_airport', '')}",
            "Out Date": _fmt_dt_c(out_d, out_dep, out_arr),
            "Out Airline": _format_carrier(out_al, out_fno),
            "Return": f"{ret_orig}->{ret_dest}",
            "Ret Date": _fmt_dt_c(ret_d, ret_dep, ret_arr),
            "Ret Airline": _format_carrier(ret_al, ret_fno),
            "Nights": int(r["nights"]) if r.get("nights") not in (None, "?") else None,
            "Stops": f"{out_s}+{ret_s}",
            "Duration": _fmt_dur_c(r.get("outbound_duration_min"), r.get("return_duration_min"), r.get("duration_min")),
            "Source": f"Kiwi{mock_suffix}",
            "Age": _format_age(r.get("fetched_at")),
            "_engine": "kiwi",
        })

    # 2. SerpApi One-Way SQL Matcher combos
    matched_rows = match_roundtrips(
        conn,
        origin_airports=clean_origins,
        dest_airports=clean_dests,
        min_nights=nmin,
        max_nights=nmax,
        allow_different_return_airport=allow_diff_return,
        max_price_eur=max_p,
        direct_only=direct_only,
        query_hashes_outbound=None,
        query_hashes_inbound=None,
        out_date_from=dep_from,
        out_date_to=dep_to,
        ret_date_from=ret_from,
        ret_date_to=ret_to,
        out_weekdays=out_weekdays,
        ret_weekdays=ret_weekdays,
        is_mock=is_mock,
        expand_metro=expand_metro,
        excluded_dest_airports=list(excl_set) if excl_set else None,
        ttl_hours=ttl_hours,
    )
    for r in matched_rows:
        fetched_candidates = [r[k] for k in ("out_fetched_at", "ret_fetched_at") if r.get(k)]
        oldest_fetched = min(fetched_candidates) if fetched_candidates else None
        combined_records.append({
            "Total EUR": round(float(r["total_eur"]), 2),
            "Out EUR": round(float(r["price_out_eur"]), 2),
            "Ret EUR": round(float(r["price_ret_eur"]), 2),
            "Outbound": f"{r['out_orig']}->{r['out_dest']}",
            "Out Date": _fmt_dt_c(r["out_date"], r.get("out_dep_time", ""), r.get("out_arr_time", "")),
            "Out Airline": _format_carrier(r.get("out_airline", ""), r.get("out_flight_no", "")),
            "Return": f"{r['ret_orig']}->{r['ret_dest']}",
            "Ret Date": _fmt_dt_c(r["ret_date"], r.get("ret_dep_time", ""), r.get("ret_arr_time", "")),
            "Ret Airline": _format_carrier(r.get("ret_airline", ""), r.get("ret_flight_no", "")),
            "Nights": int(r["nights"]) if r.get("nights") is not None else None,
            "Stops": f"{r.get('out_stops', 0)}+{r.get('ret_stops', 0)}",
            "Duration": _fmt_dur_c(r.get("out_duration_min"), r.get("ret_duration_min"), r.get("total_duration_min")),
            "Source": f"SerpApi [Matcher]{mock_suffix}",
            "Age": _format_age(oldest_fetched),
            "_engine": "serpapi",
        })

    # 3. SerpApi Round-Trip cached offers (LIVE)
    if not is_mock:
        serp_rt_raw = db.query_flights_by_criteria(
            conn,
            origins=clean_origins,
            dests=clean_dests,
            direction="roundtrip",
            provider="serpapi_gf",
            date_from=dep_from,
            date_to=dep_to,
            is_mock=False,
            ttl_hours=ttl_hours,
        )
        serp_rt_raw = _filter_rt_return_origin(serp_rt_raw, clean_origins, allow_diff_return)
        serp_rt_filtered = _filter_rows_by_unified_schedule(
            serp_rt_raw,
            out_date_from=dep_from,
            out_date_to=dep_to,
            ret_date_from=ret_from,
            ret_date_to=ret_to,
            min_nights=nmin,
            max_nights=nmax,
            out_weekdays=out_weekdays,
            ret_weekdays=ret_weekdays,
            direct_only=direct_only,
            max_price_eur=max_p,
        )
        for f in serp_rt_filtered:
            ret_orig_s = str(f.get("return_orig") or f.get("dest_airport", "")).strip().upper()
            if excl_set and ret_orig_s in excl_set:
                continue
            out_s = int(f.get("stops", 0)) if isinstance(f.get("stops"), (int, float)) else 0
            ret_s = int(f.get("return_stops", 0)) if isinstance(f.get("return_stops"), (int, float)) else 0
            combined_records.append({
                "Total EUR": round(float(f.get("price_eur", 0)), 2),
                "Out EUR": None,
                "Ret EUR": None,
                "Outbound": f"{f.get('orig_airport', '')}->{f.get('dest_airport', '')}",
                "Out Date": _fmt_dt_c(f.get("flight_date", ""), f.get("departure_time", ""), f.get("arrival_time", "")),
                "Out Airline": _format_carrier(f.get("airline", ""), f.get("flight_no", "")),
                "Return": f"{ret_orig_s}->{f.get('return_dest') or f.get('orig_airport', '')}",
                "Ret Date": _fmt_dt_c(f.get("return_date", ""), f.get("return_dep_time", ""), f.get("return_arr_time", "")),
                "Ret Airline": _format_carrier(f.get("return_airline", ""), f.get("return_flight_no", "")),
                "Nights": int(f["nights"]) if f.get("nights") not in (None, "?") else None,
                "Stops": f"{out_s}+{ret_s}",
                "Duration": _fmt_dur_c(f.get("outbound_duration_min"), f.get("return_duration_min"), f.get("duration_min")),
                "Source": "SerpApi [RT]",
                "Age": _format_age(f.get("fetched_at")),
                "_engine": "serpapi",
            })

    if not combined_records:
        return pd.DataFrame(columns=_COMBINED_COLS)

    # Order-independent two-pass deduplication by (Outbound, Out Date[:16], Return, Ret Date[:16]):
    sched_buckets: dict[tuple, list[dict]] = {}
    for rec in combined_records:
        sched_key = (
            rec["Outbound"],
            str(rec["Out Date"])[:16],
            rec["Return"],
            str(rec["Ret Date"])[:16],
        )
        sched_buckets.setdefault(sched_key, []).append(rec)

    deduped_list: list[dict] = []
    for _sched_key, bucket in sched_buckets.items():
        engines = {r["_engine"] for r in bucket}
        if len(engines) > 1:
            best = min(
                bucket,
                key=lambda r: (r["Total EUR"], 0 if r.get("Out EUR") is not None else 1),
            )
            merged = dict(best)
            merged["Source"] = f"Kiwi + SerpApi (best){mock_suffix}"
            deduped_list.append(merged)
        else:
            per_carrier: dict[tuple, dict] = {}
            for r in bucket:
                ck = (r["Out Airline"].replace(" ", "").lower(), r["Ret Airline"].replace(" ", "").lower())
                if ck not in per_carrier or (
                    r["Total EUR"], 0 if r.get("Out EUR") is not None else 1
                ) < (
                    per_carrier[ck]["Total EUR"], 0 if per_carrier[ck].get("Out EUR") is not None else 1
                ):
                    per_carrier[ck] = dict(r)
            deduped_list.extend(per_carrier.values())

    final_rows = sorted(deduped_list, key=lambda x: x["Total EUR"])
    for r in final_rows:
        r.pop("_engine", None)

    df_comb = pd.DataFrame(final_rows)
    for col in _COMBINED_COLS:
        if col not in df_comb.columns:
            df_comb[col] = None
    df_comb = df_comb[_COMBINED_COLS]
    for num_col in ("Total EUR", "Out EUR", "Ret EUR"):
        if num_col in df_comb.columns:
            df_comb[num_col] = pd.to_numeric(df_comb[num_col], errors="coerce")
    if "Nights" in df_comb.columns:
        df_comb["Nights"] = pd.to_numeric(df_comb["Nights"], errors="coerce")
    if "Stops" in df_comb.columns:
        df_comb["Stops"] = df_comb["Stops"].astype(str)
    return df_comb


def _filter_rt_rows_by_active_airports(
    rows: list[dict],
    origins: list[str],
    active_dests: list[str],
    ret_allowed_dests: list[str] | None = None,
    allow_diff_return: bool = True,
) -> list[dict]:
    """Ensure cached round-trip rows strictly match currently selected origins & destinations."""
    orig_set = set(normalize_iata_list(origins))
    dest_set = set(normalize_iata_list(active_dests))
    ret_orig_set = set(normalize_iata_list(ret_allowed_dests)) if ret_allowed_dests is not None else dest_set
    if not orig_set or not dest_set:
        return []
    out: list[dict] = []
    for r in rows:
        o_apt = str(r.get("orig_airport") or "").strip().upper()
        d_apt = str(r.get("dest_airport") or "").strip().upper()
        if o_apt not in orig_set or d_apt not in dest_set:
            continue
        r_orig = str(r.get("return_orig_airport") or r.get("return_orig") or d_apt).strip().upper()
        r_dest = str(r.get("return_dest_airport") or r.get("return_dest") or o_apt).strip().upper()
        if r_orig and r_orig not in ret_orig_set:
            continue
        if allow_diff_return:
            if r_dest and r_dest not in orig_set:
                continue
        else:
            if r_dest and r_dest != o_apt:
                continue
        out.append(r)
    return out


def _filter_matched_rows_by_active_criteria(
    rows: list[dict],
    origins: list[str],
    active_dests: list[str],
    ret_allowed_dests: list[str],
    allow_diff_return: bool,
    out_date_from: str,
    out_date_to: str,
    ret_date_from: str,
    ret_date_to: str,
    min_nights: int,
    max_nights: int,
    out_weekdays: list[str],
    ret_weekdays: list[str],
    direct_only: bool,
) -> list[dict]:
    """Ensure cached matcher combos strictly respect current multiselects and schedule inputs."""
    orig_set = set(normalize_iata_list(origins))
    dest_set = set(normalize_iata_list(active_dests))
    ret_orig_set = set(normalize_iata_list(ret_allowed_dests))
    if not orig_set or not dest_set or not ret_orig_set:
        return []
    out_wd_idx = {WEEKDAY_INDEX_MAP[w] for w in out_weekdays if w in WEEKDAY_INDEX_MAP}
    ret_wd_idx = {WEEKDAY_INDEX_MAP[w] for w in ret_weekdays if w in WEEKDAY_INDEX_MAP}
    if not out_wd_idx or not ret_wd_idx:
        return []
    kept: list[dict] = []
    for r in rows:
        oo = str(r.get("out_orig") or "").strip().upper()
        od = str(r.get("out_dest") or "").strip().upper()
        ro = str(r.get("ret_orig") or "").strip().upper()
        rd = str(r.get("ret_dest") or "").strip().upper()
        if oo not in orig_set or od not in dest_set or ro not in ret_orig_set:
            continue
        if allow_diff_return:
            if rd not in orig_set:
                continue
        else:
            if rd != oo:
                continue
        if direct_only and (int(r.get("out_stops", 0) or 0) > 0 or int(r.get("ret_stops", 0) or 0) > 0):
            continue
        out_dt_s = str(r.get("out_date") or "")[:10]
        ret_dt_s = str(r.get("ret_date") or "")[:10]
        if out_date_from and out_dt_s < out_date_from:
            continue
        if out_date_to and out_dt_s > out_date_to:
            continue
        if ret_date_from and ret_dt_s < ret_date_from:
            continue
        if ret_date_to and ret_dt_s > ret_date_to:
            continue
        nights_v = r.get("nights")
        if nights_v is not None and (int(nights_v) < min_nights or int(nights_v) > max_nights):
            continue
        try:
            if datetime.strptime(out_dt_s, "%Y-%m-%d").weekday() not in out_wd_idx:
                continue
            if datetime.strptime(ret_dt_s, "%Y-%m-%d").weekday() not in ret_wd_idx:
                continue
        except ValueError:
            pass
        kept.append(r)
    return kept


def _filter_combined_df_by_active_criteria(
    df: pd.DataFrame,
    origins: list[str],
    active_dests: list[str],
    ret_allowed_dests: list[str],
    allow_diff_return: bool,
    out_date_from: str,
    out_date_to: str,
    ret_date_from: str,
    ret_date_to: str,
    min_nights: int,
    max_nights: int,
    out_weekdays: list[str],
    ret_weekdays: list[str],
    direct_only: bool,
    max_price: float | None,
) -> pd.DataFrame:
    """Ensure displayed Combined dataframe strictly matches active origins/dests & schedule."""
    if df is None or df.empty:
        return pd.DataFrame(columns=_COMBINED_COLS)
    orig_set = set(normalize_iata_list(origins))
    dest_set = set(normalize_iata_list(active_dests))
    ret_orig_set = set(normalize_iata_list(ret_allowed_dests))
    if not orig_set or not dest_set or not ret_orig_set:
        return pd.DataFrame(columns=df.columns)
    out_wd_idx = {WEEKDAY_INDEX_MAP[w] for w in out_weekdays if w in WEEKDAY_INDEX_MAP}
    ret_wd_idx = {WEEKDAY_INDEX_MAP[w] for w in ret_weekdays if w in WEEKDAY_INDEX_MAP}
    if not out_wd_idx or not ret_wd_idx:
        return pd.DataFrame(columns=df.columns)

    def _keep_row(row) -> bool:
        ob_parts = str(row.get("Outbound") or "").replace("→", "->").split("->")
        rt_parts = str(row.get("Return") or "").replace("→", "->").split("->")
        if len(ob_parts) != 2 or len(rt_parts) != 2:
            return False
        oo, od = ob_parts[0].strip().upper(), ob_parts[1].strip().upper()
        ro, rd = rt_parts[0].strip().upper(), rt_parts[1].strip().upper()
        if oo not in orig_set or od not in dest_set or ro not in ret_orig_set:
            return False
        if allow_diff_return:
            if rd not in orig_set:
                return False
        else:
            if rd != oo:
                return False
        if direct_only:
            ms = _extract_max_leg_stops(row.get("Stops"))
            if ms is not None and ms > 0:
                return False
        if max_price is not None and max_price > 0:
            try:
                if float(row.get("Total EUR", 0)) > max_price:
                    return False
            except (TypeError, ValueError):
                pass
        out_dt_s = str(row.get("Out Date") or "")[:10]
        ret_dt_s = str(row.get("Ret Date") or "")[:10]
        if out_date_from and out_dt_s < out_date_from:
            return False
        if out_date_to and out_dt_s > out_date_to:
            return False
        if ret_date_from and ret_dt_s < ret_date_from:
            return False
        if ret_date_to and ret_dt_s > ret_date_to:
            return False
        try:
            nv = row.get("Nights")
            if nv is not None and nv == nv:
                if int(nv) < min_nights or int(nv) > max_nights:
                    return False
        except (TypeError, ValueError):
            pass
        try:
            if datetime.strptime(out_dt_s, "%Y-%m-%d").weekday() not in out_wd_idx:
                return False
            if datetime.strptime(ret_dt_s, "%Y-%m-%d").weekday() not in ret_wd_idx:
                return False
        except ValueError:
            pass
        return True

    return df[df.apply(_keep_row, axis=1)]


def _render_snapshot_toolbar(
    df: pd.DataFrame,
    tab_source: str,
    key_prefix: str,
    origins: list[str],
    dests: list[str],
    dep_from: str,
    dep_to: str,
    ret_from: str,
    ret_to: str,
) -> pd.DataFrame:
    """Render compact Price Watch toolbar above results: Save Snapshot + Compare against baseline."""
    if df.empty:
        return df

    is_en = st.session_state.get("lang", "EN") == "EN"
    snap_flash = st.session_state.pop(f"{key_prefix}_snap_flash", None)
    if snap_flash:
        st.success(snap_flash)

    conn_s = db.get_connection()
    try:
        snapshots = db.list_result_snapshots(conn_s)
    finally:
        conn_s.close()

    sc1, sc2, sc3 = st.columns([2.5, 1.8, 3.2])
    with sc1:
        snap_name = st.text_input(
            t("snap_name_placeholder"),
            placeholder=t("snap_name_placeholder"),
            key=f"{key_prefix}_snap_name_in",
            label_visibility="collapsed",
        )
    with sc2:
        save_snap_clicked = st.button(
            t("snap_save_btn"),
            key=f"{key_prefix}_snap_save_btn",
            width="stretch",
        )
    with sc3:
        snap_map = {s["id"]: s for s in snapshots}
        snap_opts = [0] + [s["id"] for s in snapshots]
        cmp_key = f"{key_prefix}_snap_cmp_sel"
        if cmp_key in st.session_state and st.session_state[cmp_key] not in snap_opts:
            st.session_state[cmp_key] = 0

        def _fmt_snap_opt(sid: int) -> str:
            if sid == 0:
                return t("snap_none_opt")
            s = snap_map[sid]
            ts_short = str(s.get("created_at") or "")[:16].replace("T", " ")
            min_p = f", min {s['min_price']:.0f}€" if s.get("min_price") is not None else ""
            return f"#{sid} {s['name']} [{s['row_count']} offers{min_p} | {ts_short}]"

        selected_baseline_id = st.selectbox(
            t("snap_compare_label"),
            options=snap_opts,
            format_func=_fmt_snap_opt,
            key=cmp_key,
            label_visibility="collapsed",
        )

    if save_snap_clicked:
        conn_w = db.get_connection()
        try:
            new_sid = db.save_result_snapshot(
                conn_w,
                name=snap_name,
                tab_source=tab_source,
                rows=df.to_dict("records"),
                origins=origins,
                dests=dests,
                dep_from=dep_from,
                dep_to=dep_to,
                ret_from=ret_from,
                ret_to=ret_to,
            )
        finally:
            conn_w.close()
        st.session_state[f"{key_prefix}_snap_flash"] = (
            f"Saved Price Watch snapshot #{new_sid} ({len(df)} offers)."
            if is_en
            else f"Zapisano snapshot Price Watch #{new_sid} ({len(df)} ofert)."
        )
        st.rerun()

    if selected_baseline_id and selected_baseline_id in snap_map:
        conn_c = db.get_connection()
        try:
            base_items = db.get_snapshot_items(conn_c, selected_baseline_id)
        finally:
            conn_c.close()
        compared_records = db.compare_with_snapshot(
            df.to_dict("records"),
            base_items,
            lang=st.session_state.get("lang", "EN"),
        )
        df_cmp = pd.DataFrame(compared_records)
        for ncol in ("Total EUR", "Prev EUR", "Delta EUR", "Out EUR", "Ret EUR"):
            if ncol in df_cmp.columns:
                df_cmp[ncol] = pd.to_numeric(df_cmp[ncol], errors="coerce")
        base_meta = snap_map[selected_baseline_id]
        st.caption(
            f"Comparing against snapshot **#{selected_baseline_id}: {base_meta['name']}** ({str(base_meta['created_at'])[:16].replace('T', ' ')} UTC)"
            if is_en
            else f"Porównanie względem snapshotu **#{selected_baseline_id}: {base_meta['name']}** ({str(base_meta['created_at'])[:16].replace('T', ' ')} UTC)"
        )
        return df_cmp

    return df


def _group_results_df(
    df: pd.DataFrame,
    group_mode: str,
    lang: str = "EN",
) -> pd.DataFrame:
    """Aggregate multi-destination results to the single cheapest offer per group, sorted by Total EUR ascending.

    Supported group_mode values:
      - 'all':        No grouping (returns df unchanged)
      - 'dest_iata':  Cheapest offer per destination airport IATA (GROUP BY outbound destination IATA)
      - 'dest_metro': Cheapest offer per destination City / Metro Area (GROUP BY METRO_GROUPS or standalone IATA)
      - 'dest_date':  Cheapest offer per Destination Airport + Outbound Date (YYYY-MM-DD)
    """
    if df is None or df.empty or not group_mode or group_mode == "all":
        return df

    price_col = (
        "Total EUR" if "Total EUR" in df.columns
        else ("Price EUR" if "Price EUR" in df.columns else None)
    )
    if price_col is None:
        return df

    def _dest_iata_from_row(rec: dict) -> str:
        ob = str(rec.get("Outbound") or "").replace("→", "->").strip()
        if "->" in ob:
            rhs = ob.split("->", 1)[1].strip().upper()
            if rhs:
                return rhs
        for col_k in ("dest_airport", "destination_airport", "IATA"):
            val = str(rec.get(col_k) or "").strip().upper()
            if val:
                return val
        return "?"

    def _stops_sum(rec: dict) -> int:
        nums = [int(x) for x in re.findall(r"\d+", str(rec.get("Stops") or ""))]
        return sum(nums) if nums else 99

    def _city_for(code: str) -> str:
        raw_c = get_city_name(code)
        return CITY_PL_TO_EN.get(raw_c, raw_c) if lang == "EN" else raw_c

    buckets: dict[str, list[tuple[float, int, str, int, dict, str]]] = {}
    records = df.to_dict("records")
    for idx, rec in enumerate(records):
        try:
            p_val = float(rec.get(price_col))
            if p_val != p_val:  # NaN guard
                continue
        except (TypeError, ValueError):
            continue

        dest_code = _dest_iata_from_row(rec)
        out_d10 = str(rec.get("Out Date") or rec.get("out_date") or rec.get("flight_date") or "")[:10]

        if group_mode == "dest_iata":
            g_key = dest_code
        elif group_mode == "dest_metro":
            g_key = get_metro_group(dest_code)
        elif group_mode == "dest_date":
            g_key = f"{dest_code}|{out_d10}"
        else:
            return df

        buckets.setdefault(g_key, []).append((p_val, _stops_sum(rec), out_d10, idx, rec, dest_code))

    if not buckets:
        return df

    avg_word = "avg" if lang == "EN" else "śr."
    grouped_rows: list[tuple[float, str, dict]] = []

    for g_key, items in buckets.items():
        # Pick single cheapest offer; break ties by fewest total stops, earliest date, original order
        best_price, _best_stops, best_d10, _best_idx, best_rec, best_dest = min(
            items, key=lambda t_it: (t_it[0], t_it[1], t_it[2], t_it[3])
        )
        all_prices = [t_it[0] for t_it in items]
        cnt = len(all_prices)
        min_p = min(all_prices)
        max_p = max(all_prices)
        avg_p = sum(all_prices) / cnt

        if cnt == 1 or abs(max_p - min_p) < 0.005:
            range_str = f"{min_p:.2f} €"
        else:
            range_str = f"{min_p:.0f}–{max_p:.0f} € ({avg_word} {avg_p:.0f} €)"

        city_lbl = _city_for(best_dest)
        if group_mode == "dest_iata":
            dest_label = f"{best_dest} — {city_lbl}" if (city_lbl and city_lbl != best_dest) else best_dest
        elif group_mode == "dest_metro":
            if g_key != best_dest:
                dest_label = f"{g_key} ({best_dest} — {city_lbl})" if (city_lbl and city_lbl != best_dest) else f"{g_key} ({best_dest})"
            else:
                dest_label = f"{best_dest} — {city_lbl}" if (city_lbl and city_lbl != best_dest) else best_dest
        else:  # dest_date
            base_lbl = f"{best_dest} — {city_lbl}" if (city_lbl and city_lbl != best_dest) else best_dest
            dest_label = f"{base_lbl} [{best_d10}]" if best_d10 else base_lbl

        out_row: dict = {"Destination": dest_label, price_col: round(best_price, 2)}
        for pw_col in ("Prev EUR", "Delta EUR", "Price Watch"):
            if pw_col in best_rec:
                out_row[pw_col] = best_rec[pw_col]
        out_row["Offers"] = cnt
        out_row["Price Range"] = range_str

        for k, v in best_rec.items():
            if k not in out_row:
                out_row[k] = v

        grouped_rows.append((best_price, dest_label, out_row))

    grouped_rows.sort(key=lambda x: (x[0], x[1]))
    df_out = pd.DataFrame([x[2] for x in grouped_rows])
    for ncol in (price_col, "Prev EUR", "Delta EUR", "Out EUR", "Ret EUR"):
        if ncol in df_out.columns:
            df_out[ncol] = pd.to_numeric(df_out[ncol], errors="coerce")
    if "Offers" in df_out.columns:
        df_out["Offers"] = pd.to_numeric(df_out["Offers"], errors="coerce").fillna(0).astype(int)
    if "Nights" in df_out.columns:
        df_out["Nights"] = pd.to_numeric(df_out["Nights"], errors="coerce")
    return df_out


def _render_grouping_view_bar(df: pd.DataFrame, key_prefix: str) -> pd.DataFrame:
    """Render bilingual Grouping / View Mode selector and return aggregated or full DataFrame."""
    if df is None or df.empty:
        return df

    lang = st.session_state.get("lang", "EN")
    is_en = lang == "EN"
    mode_opts = ["all", "dest_iata", "dest_metro", "dest_date"]
    mode_key = f"{key_prefix}_group_mode"
    if st.session_state.get(mode_key) not in mode_opts:
        st.session_state[mode_key] = "all"

    mode_labels = {
        "all": t("grp_opt_all"),
        "dest_iata": t("grp_opt_dest_iata"),
        "dest_metro": t("grp_opt_dest_metro"),
        "dest_date": t("grp_opt_dest_date"),
    }

    selected_mode = st.radio(
        t("grp_mode_label"),
        options=mode_opts,
        format_func=lambda m: mode_labels.get(m, m),
        horizontal=True,
        key=mode_key,
    )

    if selected_mode == "all":
        return df

    total_before = len(df)
    grouped_df = _group_results_df(df, selected_mode, lang=lang)
    st.caption(
        f"GROUP BY active: showing **{len(grouped_df)} cheapest row(s)** collapsed from **{total_before} matching offers** (sorted by Total EUR)."
        if is_en
        else f"Aktywne GRUPOWANIE: wyświetlono **{len(grouped_df)} najtańszych pozycji** zagregowanych z **{total_before} pasujących ofert** (wg Total EUR)."
    )
    return grouped_df


# =========================================================================
# TABS
# =========================================================================
tab_kiwi, tab_exact, tab_combined = st.tabs([
    t("tab_b"),
    t("tab_c"),
    t("tab_d"),
])


# =========================================================================
# TAB B: Kiwi MCP Flexible
# =========================================================================
with tab_kiwi:
    st.caption(t("tab_b_sub"))
    kb_flash = st.session_state.pop("kb_fav_flash", None)
    if kb_flash:
        st.success(kb_flash)

    kb1, kb2, kb3, kb4 = st.columns([2, 2, 2.5, 1.5])

    with kb1:
        st.markdown(f"**{t('from')}**")
        kiwi_origins = _compact_airport_selector(
            t("origin_group"), ORIGIN_GROUPS, "kb_orig", peer_prefixes=("ec_orig", "cb_orig"),
        )

    with kb2:
        st.markdown(f"**{t('to')}**")
        kb_dsrc_opts = [t("region"), t("metro")]
        if st.session_state.get("kb_dsrc") not in kb_dsrc_opts:
            st.session_state["kb_dsrc"] = kb_dsrc_opts[0]
        kiwi_dest_source = st.radio(
            t("source"), kb_dsrc_opts, key="kb_dsrc", horizontal=True,
            on_change=_sync_shared_field, args=("kb", "dsrc"),
        )
        if kiwi_dest_source in (t("region"), "Region"):
            kiwi_dests = _compact_airport_selector(
                t("target_region"), DESTINATION_REGIONS, "kb_dreg", peer_prefixes=("ec_dreg", "cb_dreg"),
            )
        else:
            kiwi_dests = _compact_airport_selector(
                t("metro_group"), METRO_GROUPS, "kb_dmet", peer_prefixes=("ec_dmet", "cb_dmet"),
            )

        if kiwi_dests:
            st.caption(f"{len(kiwi_dests)} airports: {', '.join(kiwi_dests[:10])}{'…' if len(kiwi_dests) > 10 else ''}")

    with kb3:
        st.markdown(f"**{t('when_stay')}**")
        kbd1, kbd2 = st.columns(2)
        with kbd1:
            kiwi_date_from = st.date_input(
                t("dep_from"), format="YYYY-MM-DD", key="kb_df",
                on_change=_sync_shared_field, args=("kb", "df"),
            )
        with kbd2:
            kiwi_date_to = st.date_input(
                t("dep_to"), format="YYYY-MM-DD", key="kb_dt",
                on_change=_sync_shared_field, args=("kb", "dt"),
            )

        kbr1, kbr2 = st.columns(2)
        with kbr1:
            kiwi_ret_from = st.date_input(
                t("ret_from"), format="YYYY-MM-DD", key="kb_rf",
                on_change=_sync_shared_field, args=("kb", "rf"),
            )
        with kbr2:
            kiwi_ret_to = st.date_input(
                t("ret_to"), format="YYYY-MM-DD", key="kb_rt",
                on_change=_sync_shared_field, args=("kb", "rt"),
            )

        kc1, kc2 = st.columns(2)
        with kc1:
            kiwi_nmin = st.number_input(
                t("min_nights"), min_value=1, key="kb_nmin",
                on_change=_sync_shared_field, args=("kb", "nmin"),
            )
        with kc2:
            kiwi_nmax = st.number_input(
                t("max_nights"), min_value=1, key="kb_nmax",
                on_change=_sync_shared_field, args=("kb", "nmax"),
            )

        _sync_weekdays_with_date_range(kiwi_date_from, kiwi_date_to, "kb_owd", "kb_prev_out_range")
        _sync_weekdays_with_date_range(kiwi_ret_from, kiwi_ret_to, "kb_rwd", "kb_prev_ret_range")

        st.markdown(f"**{t('dep_weekdays')}:**")
        kiwi_out_weekdays = st.multiselect(
            t("dep_weekdays"),
            options=WEEKDAYS_PL,
            format_func=lambda wd: WEEKDAY_PL_TO_EN.get(wd, wd) if st.session_state.get("lang", "EN") == "EN" else wd,
            key="kb_owd",
            label_visibility="collapsed",
            on_change=_sync_shared_weekdays,
            args=("kb", "owd", "df", "dt", "prev_out_range"),
        )
        st.markdown(f"**{t('ret_weekdays')}:**")
        kiwi_ret_weekdays = st.multiselect(
            t("ret_weekdays"),
            options=WEEKDAYS_PL,
            format_func=lambda wd: WEEKDAY_PL_TO_EN.get(wd, wd) if st.session_state.get("lang", "EN") == "EN" else wd,
            key="kb_rwd",
            label_visibility="collapsed",
            on_change=_sync_shared_weekdays,
            args=("kb", "rwd", "rf", "rt", "prev_ret_range"),
        )

    with kb4:
        st.markdown(f"**{t('options_start')}**")
        kiwi_max_price = st.number_input(
            t("max_price"), min_value=0, step=10, key="kb_maxp",
            on_change=_sync_widget_value, args=("kb_maxp", "cb_maxp"),
        )
        kiwi_direct = st.checkbox(
            t("direct_only"), key="kb_dir",
            on_change=_sync_shared_field, args=("kb", "dir"),
        )

        if user_max_calls >= 15 and not st.session_state.mock_mode:
            st.warning(
                f"**VERY RISKY ({user_max_calls} HTTP):** High IP rate-limit / ban risk on Kiwi MCP! Recommended <= 12."
                if st.session_state.get("lang", "EN") == "EN"
                else f"**BARDZO RYZYKOWNE ({user_max_calls} HTTP):** Wysokie ryzyko bana / blokady IP w Kiwi MCP! Zalecane <= 12."
            )

        kiwi_dryrun = st.button(t("btn_dryrun"), key="kb_dr", width="stretch")
        kiwi_exec = st.button(
            t("btn_search"), key="kb_ex", width="stretch",
            disabled=st.session_state.search_running, type="primary",
        )
        kiwi_load_sql = st.button(t("btn_load_sql"), key="kb_load_sql", width="stretch")

        kb_fav_name_form = st.text_input(
            t("fav_name_label"),
            placeholder=t("fav_name_label"),
            key="kb_form_fav_name",
            label_visibility="collapsed",
        )
        kiwi_add_fav = st.button(t("btn_add_favorite"), key="kb_form_fav_btn", width="stretch")
        st.button(
            t("btn_reset_query"),
            key="kb_reset_btn",
            width="stretch",
            on_click=_reset_query_forms,
        )

    if kiwi_dryrun or kiwi_exec or kiwi_load_sql or kiwi_add_fav:
        st.session_state["last_active_engine_tab"] = "kiwi"

    kiwi_dest_src_norm = "region" if kiwi_dest_source in (t("region"), "Region") else "metro"
    kiwi_dest_groups_sel = list(
        st.session_state.get("kb_dreg_groups" if kiwi_dest_src_norm == "region" else "kb_dmet_groups", [])
    )
    kiwi_current_profile = {
        "origin_groups": list(st.session_state.get("kb_orig_groups", [])),
        "origins": list(kiwi_origins),
        "dest_source": kiwi_dest_src_norm,
        "dest_groups": kiwi_dest_groups_sel,
        "dests": list(kiwi_dests),
        "dep_from": str(kiwi_date_from),
        "dep_to": str(kiwi_date_to),
        "ret_from": str(kiwi_ret_from),
        "ret_to": str(kiwi_ret_to),
        "nmin": int(kiwi_nmin),
        "nmax": int(kiwi_nmax),
        "out_weekdays": list(kiwi_out_weekdays),
        "ret_weekdays": list(kiwi_ret_weekdays),
        "max_price": int(kiwi_max_price),
        "direct_only": bool(kiwi_direct),
    }

    if kiwi_add_fav:
        if not kiwi_origins or not kiwi_dests:
            st.error(t("select_airports_err"))
        else:
            conn_fav = db.get_connection()
            try:
                db.save_search_profile(
                    conn_fav, tab_target="kiwi", params=kiwi_current_profile,
                    name=kb_fav_name_form, is_favorite=True,
                )
            finally:
                conn_fav.close()
            st.session_state["kb_fav_flash"] = (
                "★ Added current Kiwi query to Favorites."
                if st.session_state.get("lang", "EN") == "EN"
                else "★ Dodano bieżące zapytanie Kiwi do Ulubionych."
            )
            st.rerun()

    if kiwi_dryrun:
        val_err = _validate_schedule_inputs(
            kiwi_date_from, kiwi_date_to, kiwi_ret_from, kiwi_ret_to, int(kiwi_nmin), int(kiwi_nmax)
        )
        if val_err:
            st.error(val_err)
        elif not kiwi_origins or not kiwi_dests:
            st.error(t("select_airports_err"))
        else:
            total_q = kiwi_mcp.count_kiwi_queries(kiwi_origins, kiwi_dests)
            conn = db.get_connection()
            cached_count = 0
            missing_pairs = []
            try:
                for orig in kiwi_origins:
                    for dest in kiwi_dests:
                        if orig == dest:
                            continue
                        uncovered = db.compute_uncovered_kiwi_range(
                            conn, orig, dest, str(kiwi_date_from), str(kiwi_date_to),
                            int(kiwi_nmin), int(kiwi_nmax), cache_ttl,
                            is_mock=st.session_state.mock_mode,
                            req_ret_from=str(kiwi_ret_from),
                            req_ret_to=str(kiwi_ret_to),
                            direct_only=bool(kiwi_direct),
                        )
                        if uncovered is None:
                            cached_count += 1
                        else:
                            missing_pairs.append((orig, dest, uncovered))
            finally:
                conn.close()
            report = safety.calculate_search_cost(
                total_queries=total_q, cached_queries=cached_count,
                provider="kiwi_mcp", user_max_calls=user_max_calls,
            )
            st.info(f"Par: {total_q} | Pokryte w cache: {cached_count} | Do pobrania (HTTP): {report.http_queries_needed}" if st.session_state.lang == "PL" else f"Pairs: {total_q} | Covered in cache: {cached_count} | To fetch (HTTP): {report.http_queries_needed}")
            if missing_pairs and report.http_queries_needed > 0:
                st.caption("Brakujące podprzedziały dat:" if st.session_state.lang == "PL" else "Missing date subranges:")
                for o, d, (mf, mt) in missing_pairs[:5]:
                    st.caption(f"- {o}->{d}: {mf} do {mt}")
            if report.blocked:
                st.error(f"Zablokowano: {report.block_reason}" if st.session_state.lang == "PL" else f"Blocked: {report.block_reason}")

    if kiwi_load_sql or st.session_state.pop("kb_trigger_sql_load", False):
        val_err = _validate_schedule_inputs(
            kiwi_date_from, kiwi_date_to, kiwi_ret_from, kiwi_ret_to, int(kiwi_nmin), int(kiwi_nmax)
        )
        if val_err:
            st.error(val_err)
        elif not kiwi_origins or not kiwi_dests:
            st.error(t("select_airports_err"))
        else:
            conn = db.get_connection()
            try:
                loaded = db.query_flights_by_criteria(
                    conn,
                    origins=kiwi_origins,
                    dests=kiwi_dests,
                    direction="roundtrip",
                    provider="mock" if st.session_state.mock_mode else "kiwi_mcp",
                    date_from=str(kiwi_date_from),
                    date_to=str(kiwi_date_to),
                    is_mock=st.session_state.mock_mode,
                    ttl_hours=cache_ttl,
                )
            finally:
                conn.close()
            loaded = _filter_rt_rows_by_active_airports(
                loaded,
                origins=kiwi_origins,
                active_dests=kiwi_dests,
                ret_allowed_dests=kiwi_dests,
                allow_diff_return=True,
            )
            loaded.sort(key=lambda x: x.get("price_eur", 9999))
            st.session_state.kiwi_results = loaded
            st.success(
                f"Loaded {len(loaded)} fresh offers from local SQLite (0 API calls, TTL <= {cache_ttl}h)."
                if st.session_state.get("lang", "EN") == "EN"
                else f"Wczytano {len(loaded)} aktualnych ofert z lokalnej bazy SQLite (0 API, TTL <= {cache_ttl}h)."
            )

    if kiwi_exec:
        val_err = _validate_schedule_inputs(
            kiwi_date_from, kiwi_date_to, kiwi_ret_from, kiwi_ret_to, int(kiwi_nmin), int(kiwi_nmax)
        )
        if val_err:
            st.error(val_err)
        elif st.session_state.search_running:
            st.error(t("search_in_progress"))
        elif not kiwi_origins or not kiwi_dests:
            st.error(t("select_airports_err"))
        else:
            conn = None
            try:
                st.session_state.search_running = True
                conn = db.get_connection()
                db.save_search_profile(conn, "kiwi", kiwi_current_profile, is_favorite=False)
                search_id = str(uuid.uuid4())[:8]
                safety.reset_call_counter(search_id)
                total_pairs = kiwi_mcp.count_kiwi_queries(kiwi_origins, kiwi_dests)
                progress = st.progress(0)
                done = 0
                http_sent = 0
                effective_max = min(user_max_calls, safety.HARD_MAX_CALLS_PER_SEARCH)

                if st.session_state.mock_mode:
                    for orig in kiwi_origins:
                        for dest in kiwi_dests:
                            if orig == dest:
                                continue

                            uncovered = db.compute_uncovered_kiwi_range(
                                conn, orig, dest, str(kiwi_date_from), str(kiwi_date_to),
                                int(kiwi_nmin), int(kiwi_nmax), cache_ttl,
                                is_mock=True,
                                req_ret_from=str(kiwi_ret_from),
                                req_ret_to=str(kiwi_ret_to),
                                direct_only=bool(kiwi_direct),
                            )
                            if uncovered is None:
                                done += 1
                                progress.progress(min(done / max(total_pairs, 1), 1.0))
                                continue

                            miss_from, miss_to = uncovered
                            params = {
                                "flyFrom": orig, "flyTo": dest,
                                "date_from": miss_from,
                                "date_to": miss_to,
                                "return_from": str(kiwi_ret_from),
                                "return_to": str(kiwi_ret_to),
                                "nmin": int(kiwi_nmin), "nmax": int(kiwi_nmax),
                                "direct_only": bool(kiwi_direct),
                            }
                            results = generate_mock_kiwi_flights(
                                origin_airport=orig,
                                dest_airport=dest,
                                date_from=miss_from,
                                date_to=miss_to,
                                return_from=str(kiwi_ret_from),
                                return_to=str(kiwi_ret_to),
                                nights_in_dst_from=int(kiwi_nmin),
                                nights_in_dst_to=int(kiwi_nmax),
                            )
                            db.store_flights(conn, "mock", params, results, is_mock=True)
                            done += 1
                            progress.progress(min(done / max(total_pairs, 1), 1.0))
                else:
                    # LIVE Kiwi MCP — jitter sleep ONLY between requests, never after the last call
                    client = kiwi_mcp.KiwiMCPClient()
                    consecutive_errors = 0
                    skipped_count = 0
                    for orig in kiwi_origins:
                        for dest in kiwi_dests:
                            if orig == dest:
                                continue

                            uncovered = db.compute_uncovered_kiwi_range(
                                conn, orig, dest, str(kiwi_date_from), str(kiwi_date_to),
                                int(kiwi_nmin), int(kiwi_nmax), cache_ttl,
                                is_mock=False,
                                req_ret_from=str(kiwi_ret_from),
                                req_ret_to=str(kiwi_ret_to),
                                direct_only=bool(kiwi_direct),
                            )
                            if uncovered is None:
                                done += 1
                                progress.progress(min(done / max(total_pairs, 1), 1.0))
                                continue

                            if http_sent >= effective_max:
                                skipped_count += 1
                                done += 1
                                progress.progress(min(done / max(total_pairs, 1), 1.0))
                                continue

                            miss_from, miss_to = uncovered
                            params = {
                                "flyFrom": orig, "flyTo": dest,
                                "date_from": miss_from,
                                "date_to": miss_to,
                                "return_from": str(kiwi_ret_from),
                                "return_to": str(kiwi_ret_to),
                                "nmin": int(kiwi_nmin), "nmax": int(kiwi_nmax),
                                "direct_only": bool(kiwi_direct),
                            }

                            try:
                                if http_sent > 0:
                                    jitter_delay = random.uniform(2.0, 3.5) if http_sent >= 5 else random.uniform(1.2, 2.6)
                                    time.sleep(jitter_delay)
                                http_sent += 1
                                raw = client.search_flight(
                                    fly_from=orig,
                                    fly_to=dest,
                                    departure_date=miss_from,
                                    departure_date_to=miss_to,
                                    return_date=str(kiwi_ret_from),
                                    return_date_to=str(kiwi_ret_to),
                                    nights_in_dst_from=int(kiwi_nmin),
                                    nights_in_dst_to=int(kiwi_nmax),
                                    currency="EUR",
                                    max_sector_stopovers=0 if kiwi_direct else None,
                                )
                                parsed = kiwi_mcp.parse_kiwi_response(raw, orig, dest)
                                consecutive_errors = 0
                                flight_dicts = []
                                for p in parsed:
                                    if not p.get("outbound_date") or not p.get("return_date"):
                                        continue
                                    flight_dicts.append({
                                        "provider": "kiwi_mcp",
                                        "direction": "roundtrip",
                                        "orig_airport": p["orig_airport"],
                                        "dest_airport": p["dest_airport"],
                                        "orig_metro_group": p["orig_metro_group"],
                                        "dest_metro_group": p["dest_metro_group"],
                                        "flight_date": p.get("outbound_date", ""),
                                        "departure_time": p.get("outbound_dep_time"),
                                        "arrival_time": p.get("outbound_arr_time"),
                                        "airline": p.get("outbound_airline", ""),
                                        "flight_no": p.get("outbound_flight_no", ""),
                                        "price_eur": p["price_eur"],
                                        "currency": "EUR",
                                        "stops": p.get("stops", 0),
                                        "duration_min": p.get("duration_min"),
                                        "is_mock": False,
                                        "raw_json": json.dumps(p),
                                    })
                                db.store_flights(conn, "kiwi_mcp", params, flight_dicts, is_mock=False)
                            except Exception as e:
                                consecutive_errors += 1
                                safe_err = safety._redact_api_key(str(e))
                                st.warning(f"Błąd {orig}->{dest}: {safe_err}" if st.session_state.get("lang", "EN") == "PL" else f"Error {orig}->{dest}: {safe_err}")
                                if consecutive_errors >= 2:
                                    st.error(
                                        "Przerwano: 2 błędy z rzędu w Kiwi MCP (możliwy rate-limit lub problem z siecią)."
                                        if st.session_state.get("lang", "EN") == "PL"
                                        else "Aborted: 2 consecutive errors from Kiwi MCP (possible rate-limit or network issue)."
                                    )
                                    break

                            done += 1
                            progress.progress(min(done / max(total_pairs, 1), 1.0))
                        else:
                            continue
                        break

                    if skipped_count > 0:
                        st.warning(
                            f"Osiągnięto limit {effective_max} zapytań HTTP. Pominięto {skipped_count} zapytań."
                            if st.session_state.get("lang", "EN") == "PL"
                            else f"Reached limit of {effective_max} HTTP requests. Skipped {skipped_count} queries."
                        )

                progress.empty()

                loaded = db.query_flights_by_criteria(
                    conn,
                    origins=kiwi_origins,
                    dests=kiwi_dests,
                    direction="roundtrip",
                    provider="mock" if st.session_state.mock_mode else "kiwi_mcp",
                    date_from=str(kiwi_date_from),
                    date_to=str(kiwi_date_to),
                    is_mock=st.session_state.mock_mode,
                    ttl_hours=cache_ttl,
                )
                loaded.sort(key=lambda x: x.get("price_eur", 9999))
                st.session_state.kiwi_results = loaded
                st.success(
                    f"Search complete ({http_sent} HTTP requests). Loaded {len(loaded)} offers from SQLite."
                    if st.session_state.get("lang", "EN") == "EN"
                    else f"Pobieranie zakończone ({http_sent} zapytań HTTP). Wczytano {len(loaded)} ofert z bazy SQLite."
                )
            finally:
                if conn is not None:
                    conn.close()
                st.session_state.search_running = False

    # Display Kiwi results (strictly filtered by active origin & destination multiselects)
    if st.session_state.kiwi_results:
        active_kiwi_rows = _filter_rt_rows_by_active_airports(
            st.session_state.kiwi_results,
            origins=kiwi_origins,
            active_dests=kiwi_dests,
            ret_allowed_dests=kiwi_dests,
            allow_diff_return=True,
        )
        filtered_results = _filter_rows_by_unified_schedule(
            active_kiwi_rows,
            out_date_from=str(kiwi_date_from),
            out_date_to=str(kiwi_date_to),
            ret_date_from=str(kiwi_ret_from),
            ret_date_to=str(kiwi_ret_to),
            min_nights=int(kiwi_nmin),
            max_nights=int(kiwi_nmax),
            out_weekdays=kiwi_out_weekdays,
            ret_weekdays=kiwi_ret_weekdays,
            direct_only=bool(kiwi_direct),
            max_price_eur=float(kiwi_max_price) if kiwi_max_price > 0 else None,
        )
        df = _format_kiwi_results(filtered_results)
        if not df.empty:
            st.markdown(f"**{len(df)} {t('offers')}**")
            df = _apply_local_filters(df, "kb")
            df = _render_snapshot_toolbar(
                df, "kiwi", "kb",
                origins=kiwi_origins, dests=kiwi_dests,
                dep_from=str(kiwi_date_from), dep_to=str(kiwi_date_to),
                ret_from=str(kiwi_ret_from), ret_to=str(kiwi_ret_to),
            )
            df = _render_grouping_view_bar(df, "kb")
            st.dataframe(df, column_config=get_column_config(), width="stretch", hide_index=True)
        else:
            st.info(t("no_results"))


# =========================================================================
# TAB C: Exact + SQL Matcher
# =========================================================================
with tab_exact:
    st.caption(t("tab_c_sub"))
    ec_flash = st.session_state.pop("ec_fav_flash", None)
    if ec_flash:
        st.success(ec_flash)

    ec1, ec2, ec3, ec4 = st.columns([2, 2, 2.5, 1.5])

    with ec1:
        st.markdown(f"**{t('from')}**")
        exact_origins = _compact_airport_selector(
            t("origin_group"), ORIGIN_GROUPS, "ec_orig", peer_prefixes=("kb_orig", "cb_orig"),
        )
        if exact_origins:
            st.caption(_format_chunk_caption(exact_origins))
        allow_diff_return = st.checkbox(
            t("allow_diff_return"),
            key="ec_flex",
            on_change=_sync_widget_value, args=("ec_flex", "cb_flex"),
        )

    with ec2:
        st.markdown(f"**{t('to')}**")
        ec_dsrc_opts = [t("region"), t("metro")]
        if st.session_state.get("ec_dsrc") not in ec_dsrc_opts:
            st.session_state["ec_dsrc"] = ec_dsrc_opts[0]
        exact_dest_source = st.radio(
            t("source"), ec_dsrc_opts, key="ec_dsrc", horizontal=True,
            on_change=_sync_shared_field, args=("ec", "dsrc"),
        )
        if exact_dest_source in (t("region"), "Region"):
            ec_dest_prefix = "ec_dreg"
            ec_dest_groups_dict = DESTINATION_REGIONS
            exact_dests = _compact_airport_selector(
                t("target_region"), DESTINATION_REGIONS, "ec_dreg", peer_prefixes=("kb_dreg", "cb_dreg"),
            )
        else:
            ec_dest_prefix = "ec_dmet"
            ec_dest_groups_dict = METRO_GROUPS
            exact_dests = _compact_airport_selector(
                t("metro_group"), METRO_GROUPS, "ec_dmet", peer_prefixes=("kb_dmet", "cb_dmet"),
            )

        ec_metro_expand = st.checkbox(
            "Dołącz siostrzane lotniska Metro (np. FCO -> +CIA)" if st.session_state.get("lang", "EN") == "PL" else "Auto-include Metro sibling airports (e.g. FCO -> +CIA)",
            key="ec_metro_expand",
            on_change=_sync_widget_value, args=("ec_metro_expand", "cb_metro_expand"),
        )

        active_dests, ec_excluded_dests = _resolve_active_dests(
            exact_dests, bool(ec_metro_expand), ec_dest_prefix, ec_dest_groups_dict,
        )

        if active_dests:
            st.caption(_format_chunk_caption(active_dests, raw_selected_count=len(exact_dests)))

    with ec3:
        st.markdown(f"**{t('when_stay')}**")
        ecd1, ecd2 = st.columns(2)
        with ecd1:
            exact_date_from = st.date_input(
                t("dep_from"), format="YYYY-MM-DD", key="ec_df",
                on_change=_sync_shared_field, args=("ec", "df"),
            )
        with ecd2:
            exact_date_to = st.date_input(
                t("dep_to"), format="YYYY-MM-DD", key="ec_dt",
                on_change=_sync_shared_field, args=("ec", "dt"),
            )

        ecr1, ecr2 = st.columns(2)
        with ecr1:
            exact_ret_from = st.date_input(
                t("ret_from"), format="YYYY-MM-DD", key="ec_rf",
                on_change=_sync_shared_field, args=("ec", "rf"),
            )
        with ecr2:
            exact_ret_to = st.date_input(
                t("ret_to"), format="YYYY-MM-DD", key="ec_rt",
                on_change=_sync_shared_field, args=("ec", "rt"),
            )

        ecn1, ecn2 = st.columns(2)
        with ecn1:
            exact_nmin = st.number_input(
                t("min_nights"), min_value=1, key="ec_nmin",
                on_change=_sync_shared_field, args=("ec", "nmin"),
            )
        with ecn2:
            exact_nmax = st.number_input(
                t("max_nights"), min_value=1, key="ec_nmax",
                on_change=_sync_shared_field, args=("ec", "nmax"),
            )

        _sync_weekdays_with_date_range(exact_date_from, exact_date_to, "ec_owd", "ec_prev_out_range")
        _sync_weekdays_with_date_range(exact_ret_from, exact_ret_to, "ec_rwd", "ec_prev_ret_range")

        st.markdown(f"**{t('dep_weekdays')}:**")
        out_weekdays = st.multiselect(
            t("dep_weekdays"),
            options=WEEKDAYS_PL,
            format_func=lambda wd: WEEKDAY_PL_TO_EN.get(wd, wd) if st.session_state.get("lang", "EN") == "EN" else wd,
            key="ec_owd",
            label_visibility="collapsed",
            on_change=_sync_shared_weekdays,
            args=("ec", "owd", "df", "dt", "prev_out_range"),
        )
        st.markdown(f"**{t('ret_weekdays')}:**")
        ret_weekdays = st.multiselect(
            t("ret_weekdays"),
            options=WEEKDAYS_PL,
            format_func=lambda wd: WEEKDAY_PL_TO_EN.get(wd, wd) if st.session_state.get("lang", "EN") == "EN" else wd,
            key="ec_rwd",
            label_visibility="collapsed",
            on_change=_sync_shared_weekdays,
            args=("ec", "rwd", "rf", "rt", "prev_ret_range"),
        )

    with ec4:
        st.markdown(f"**{t('mode_cost')}**")
        ec_mode_options = [t("mode_oneway"), t("mode_rt")]
        if "ec_mode" in st.session_state and st.session_state["ec_mode"] not in ec_mode_options:
            st.session_state["ec_mode"] = ec_mode_options[0]
        search_mode = st.radio(
            t("mode"), ec_mode_options, key="ec_mode",
            on_change=_on_ec_mode_change,
        )
        exact_direct = st.checkbox(
            t("direct_only"), key="ec_dir",
            on_change=_sync_shared_field, args=("ec", "dir"),
        )

        exact_dryrun = st.button(t("btn_dryrun"), key="ec_dr", width="stretch")
        exact_exec = st.button(t("btn_search"), key="ec_ex", width="stretch",
                                disabled=st.session_state.search_running, type="primary")
        exact_load_sql = st.button(t("btn_load_sql"), key="ec_load_sql", width="stretch")

        ec_fav_name_form = st.text_input(
            t("fav_name_label"),
            placeholder=t("fav_name_label"),
            key="ec_form_fav_name",
            label_visibility="collapsed",
        )
        exact_add_fav = st.button(t("btn_add_favorite"), key="ec_form_fav_btn", width="stretch")
        st.button(
            t("btn_reset_query"),
            key="ec_reset_btn",
            width="stretch",
            on_click=_reset_query_forms,
        )

    if exact_dryrun or exact_exec or exact_load_sql or exact_add_fav:
        st.session_state["last_active_engine_tab"] = "exact"

    exact_dest_src_norm = "region" if exact_dest_source in (t("region"), "Region") else "metro"
    exact_dest_groups_sel = list(
        st.session_state.get("ec_dreg_groups" if exact_dest_src_norm == "region" else "ec_dmet_groups", [])
    )
    exact_current_profile = {
        "origin_groups": list(st.session_state.get("ec_orig_groups", [])),
        "origins": list(exact_origins),
        "allow_diff_return": bool(allow_diff_return),
        "dest_source": exact_dest_src_norm,
        "dest_groups": exact_dest_groups_sel,
        "dests": list(exact_dests),
        "excluded_dests": list(ec_excluded_dests),
        "metro_expand": bool(ec_metro_expand),
        "metro_expand_explicit": bool(ec_metro_expand),
        "dep_from": str(exact_date_from),
        "dep_to": str(exact_date_to),
        "ret_from": str(exact_ret_from),
        "ret_to": str(exact_ret_to),
        "nmin": int(exact_nmin),
        "nmax": int(exact_nmax),
        "out_weekdays": list(out_weekdays),
        "ret_weekdays": list(ret_weekdays),
        "search_mode": "oneway" if ("One-Way" in search_mode or search_mode == t("mode_oneway")) else "rt",
        "direct_only": bool(exact_direct),
    }

    if exact_add_fav:
        if not exact_origins or not active_dests:
            st.error(t("select_airports_err"))
        else:
            conn_fav = db.get_connection()
            try:
                db.save_search_profile(
                    conn_fav, tab_target="exact", params=exact_current_profile,
                    name=ec_fav_name_form, is_favorite=True,
                )
            finally:
                conn_fav.close()
            st.session_state["ec_fav_flash"] = (
                "★ Added current Exact + Matcher query to Favorites."
                if st.session_state.get("lang", "EN") == "EN"
                else "★ Dodano bieżące zapytanie Exact + Matcher do Ulubionych."
            )
            st.rerun()

    if exact_origins and active_dests:
        out_dates = _generate_dates_in_range(
            datetime.combine(exact_date_from, datetime.min.time()),
            datetime.combine(exact_date_to, datetime.min.time()),
            out_weekdays,
        )
    else:
        out_dates = []

    ret_dates = _compute_return_dates(
        out_dates,
        int(exact_nmin),
        int(exact_nmax),
        ret_weekdays,
        ret_from_limit=str(exact_ret_from),
        ret_to_limit=str(exact_ret_to),
    ) if out_dates else []

    is_oneway = "One-Way" in search_mode or search_mode == t("mode_oneway")

    # Dry-run calculation
    if exact_dryrun:
        val_err = _validate_schedule_inputs(
            exact_date_from, exact_date_to, exact_ret_from, exact_ret_to, int(exact_nmin), int(exact_nmax)
        )
        if val_err:
            st.error(val_err)
        elif not exact_origins or not active_dests:
            st.error(t("select_airports_err"))
        elif not out_dates:
            st.error(t("no_out_dates"))
        else:
            origin_chunks = serpapi_client.chunk_airports(exact_origins, 6)
            dest_chunks = serpapi_client.chunk_airports(active_dests, 6)
            out_chunk_pairs = _build_serpapi_chunk_pairs(exact_origins, active_dests)
            in_chunk_pairs = _build_serpapi_chunk_pairs(active_dests, exact_origins)
            ret_indices = {WEEKDAY_INDEX_MAP[w] for w in ret_weekdays if w in WEEKDAY_INDEX_MAP}
            ret_from_s = str(exact_ret_from)
            ret_to_s = str(exact_ret_to)

            rt_date_pairs: list[tuple[str, str]] = []
            if not is_oneway:
                for od in out_dates:
                    d = datetime.strptime(od, "%Y-%m-%d")
                    for n in range(int(exact_nmin), int(exact_nmax) + 1):
                        rd_dt = d + timedelta(days=n)
                        rd_s = rd_dt.strftime("%Y-%m-%d")
                        if rd_s < ret_from_s or rd_s > ret_to_s:
                            continue
                        if rd_dt.weekday() in ret_indices:
                            rt_date_pairs.append((od, rd_s))

            if is_oneway:
                total_q = len(out_chunk_pairs) * len(out_dates) + len(in_chunk_pairs) * len(ret_dates)
            else:
                total_q = len(out_chunk_pairs) * len(rt_date_pairs)

            cache_prov = "mock" if st.session_state.mock_mode else "serpapi_gf"
            conn = db.get_connection()
            cached_count = 0
            try:
                if is_oneway:
                    for o_chunk, d_chunk in out_chunk_pairs:
                        for od in out_dates:
                            if db.is_serpapi_query_covered(
                                conn, o_chunk, d_chunk, od,
                                trip_type=2, ttl_hours=cache_ttl,
                                is_mock=st.session_state.mock_mode, provider=cache_prov,
                            ):
                                cached_count += 1
                    for d_chunk, o_chunk in in_chunk_pairs:
                        for rd in ret_dates:
                            if db.is_serpapi_query_covered(
                                conn, d_chunk, o_chunk, rd,
                                trip_type=2, ttl_hours=cache_ttl,
                                is_mock=st.session_state.mock_mode, provider=cache_prov,
                            ):
                                cached_count += 1
                else:
                    for o_chunk, d_chunk in out_chunk_pairs:
                        for od, rd in rt_date_pairs:
                            if db.is_serpapi_query_covered(
                                conn, o_chunk, d_chunk, od,
                                trip_type=1, return_date=rd, ttl_hours=cache_ttl,
                                is_mock=st.session_state.mock_mode, provider=cache_prov,
                            ):
                                cached_count += 1
            finally:
                conn.close()

            http_needed = max(0, total_q - cached_count)

            if st.session_state.lang == "EN":
                st.info(
                    f"Airport chunks: {len(origin_chunks)}×{len(dest_chunks)} | "
                    f"Outbound dates: {len(out_dates)} | "
                    f"{'Return dates: ' + str(len(ret_dates)) if is_oneway else 'Date pairs: ' + str(len(rt_date_pairs))}\n\n"
                    f"**Total: {total_q} queries | Cache: {cached_count} | "
                    f"HTTP: {http_needed}**"
                )
            else:
                st.info(
                    f"Paczki lotnisk: {len(origin_chunks)}×{len(dest_chunks)} | "
                    f"Daty wylotu: {len(out_dates)} | "
                    f"{'Daty powrotu: ' + str(len(ret_dates)) if is_oneway else 'Par dat: ' + str(len(rt_date_pairs))}\n\n"
                    f"**Łącznie: {total_q} zapytań | Cache: {cached_count} | "
                    f"HTTP: {http_needed}**"
                )

            effective_max = min(user_max_calls, safety.HARD_MAX_CALLS_PER_SEARCH)
            if http_needed > effective_max:
                if st.session_state.lang == "EN":
                    st.error(
                        f"Selected range requires **{http_needed}** new HTTP requests "
                        f"(current limit: {effective_max}). "
                        f"You can raise the **'Max HTTP requests / search'** slider in the left **Settings** panel "
                        f"(up to {safety.HARD_MAX_CALLS_PER_SEARCH}), narrow dates FROM–TO / weekdays (e.g. Fri/Sun only), "
                        f"or fetch in batches — cached queries cost 0 API calls next time!"
                    )
                else:
                    st.error(
                        f"Wybrany zakres wymaga **{http_needed}** nowych zapytań HTTP "
                        f"(bieżący limit: {effective_max}). "
                        f"Możesz zwiększyć suwak **'Maks. zapytań HTTP / wyszukiwanie'** w lewym panelu **Ustawienia** "
                        f"(do {safety.HARD_MAX_CALLS_PER_SEARCH}), zawęzić daty OD–DO / dni tygodnia (np. tylko Pt/Nd) "
                        f"lub pobierać dane w partiach — pobrane dni zapiszą się w cache SQLite "
                        f"i w kolejnym kroku będą kosztować 0 zapytań!"
                    )
            else:
                cost_rep = safety.calculate_search_cost(
                    total_q, cached_count, cache_prov,
                    effective_api_key, user_max_calls,
                )
                if cost_rep.blocked:
                    st.error(cost_rep.block_reason)
                for d in cost_rep.details:
                    st.caption(d)

    # Load from SQLite (0 API)
    if exact_load_sql or st.session_state.pop("ec_trigger_sql_load", False):
        val_err = _validate_schedule_inputs(
            exact_date_from, exact_date_to, exact_ret_from, exact_ret_to, int(exact_nmin), int(exact_nmax)
        )
        if val_err:
            st.error(val_err)
        elif not exact_origins or not active_dests:
            st.error(t("select_airports_err"))
        else:
            conn = db.get_connection()
            try:
                if is_oneway:
                    matched = match_roundtrips(
                        conn,
                        origin_airports=exact_origins,
                        dest_airports=active_dests,
                        min_nights=int(exact_nmin),
                        max_nights=int(exact_nmax),
                        allow_different_return_airport=allow_diff_return,
                        direct_only=exact_direct,
                        query_hashes_outbound=None,
                        query_hashes_inbound=None,
                        out_date_from=str(exact_date_from),
                        out_date_to=str(exact_date_to),
                        ret_date_from=str(exact_ret_from),
                        ret_date_to=str(exact_ret_to),
                        out_weekdays=out_weekdays,
                        ret_weekdays=ret_weekdays,
                        is_mock=st.session_state.mock_mode,
                        expand_metro=bool(ec_metro_expand),
                        excluded_dest_airports=ec_excluded_dests,
                        ttl_hours=cache_ttl,
                    )
                    st.session_state.exact_results = ("matched", matched)
                    st.success(
                        f"Loaded from SQLite (0 API) - Matcher: {len(matched)} {t('combos')}"
                        if st.session_state.lang == "EN"
                        else f"Wczytano z bazy SQLite (0 API) - Matcher: {len(matched)} {t('combos')}"
                    )
                else:
                    loaded = db.query_flights_by_criteria(
                        conn,
                        origins=exact_origins,
                        dests=active_dests,
                        direction="roundtrip",
                        provider="mock" if st.session_state.mock_mode else "serpapi_gf",
                        date_from=str(exact_date_from),
                        date_to=str(exact_date_to),
                        is_mock=st.session_state.mock_mode,
                        ttl_hours=cache_ttl,
                    )
                    ec_ret_allowed_load = (
                        expand_with_metro_siblings(active_dests, excluded_airports=ec_excluded_dests)
                        if ec_metro_expand
                        else list(active_dests)
                    )
                    loaded = _filter_rt_rows_by_active_airports(
                        loaded,
                        origins=exact_origins,
                        active_dests=active_dests,
                        ret_allowed_dests=ec_ret_allowed_load,
                        allow_diff_return=bool(allow_diff_return),
                    )
                    loaded = _filter_rows_by_unified_schedule(
                        loaded,
                        out_date_from=str(exact_date_from),
                        out_date_to=str(exact_date_to),
                        ret_date_from=str(exact_ret_from),
                        ret_date_to=str(exact_ret_to),
                        min_nights=int(exact_nmin),
                        max_nights=int(exact_nmax),
                        out_weekdays=out_weekdays,
                        ret_weekdays=ret_weekdays,
                        direct_only=bool(exact_direct),
                    )
                    loaded.sort(key=lambda x: x.get("price_eur", 9999))
                    st.session_state.exact_results = ("rt_live" if not st.session_state.mock_mode else "kiwi", loaded)
                    st.success(
                        f"Loaded {len(loaded)} {t('offers')} from SQLite (0 API)."
                        if st.session_state.lang == "EN"
                        else f"Wczytano {len(loaded)} {t('offers')} z bazy SQLite (0 API)."
                    )
            finally:
                conn.close()

    # Execute
    if exact_exec:
        val_err = _validate_schedule_inputs(
            exact_date_from, exact_date_to, exact_ret_from, exact_ret_to, int(exact_nmin), int(exact_nmax)
        )
        if val_err:
            st.error(val_err)
        elif st.session_state.search_running:
            st.error(t("search_in_progress"))
        elif not exact_origins or not active_dests:
            st.error(t("select_airports_err"))
        elif not out_dates:
            st.error(t("no_out_dates"))
        else:
            conn = None
            progress = None
            try:
                st.session_state.search_running = True
                conn = db.get_connection()
                db.save_search_profile(conn, "exact", exact_current_profile, is_favorite=False)
                search_id = str(uuid.uuid4())[:8]
                safety.reset_call_counter(search_id)
                progress = st.progress(0)

                out_chunk_pairs = _build_serpapi_chunk_pairs(exact_origins, active_dests)
                in_chunk_pairs = _build_serpapi_chunk_pairs(active_dests, exact_origins)
                ret_indices = {WEEKDAY_INDEX_MAP[w] for w in ret_weekdays if w in WEEKDAY_INDEX_MAP}
                ret_from_s = str(exact_ret_from)
                ret_to_s = str(exact_ret_to)

                if st.session_state.mock_mode:
                    if is_oneway:
                        total_mock_steps = max(
                            len(out_chunk_pairs) * len(out_dates) + len(in_chunk_pairs) * len(ret_dates),
                            1,
                        )
                        done_steps = 0
                        for dep_c, arr_c in out_chunk_pairs:
                            dep_id = ",".join(dep_c)
                            arr_id = ",".join(arr_c)
                            for od in out_dates:
                                p_out = {"departure_id": dep_id, "arrival_id": arr_id, "outbound_date": od, "type": 2}
                                if not db.is_serpapi_query_covered(
                                    conn, dep_c, arr_c, od, trip_type=2, ttl_hours=cache_ttl, is_mock=True, provider="mock"
                                ):
                                    out_flights = generate_mock_flights(dep_c, arr_c, od, direction="outbound")
                                    db.store_flights(conn, "mock", p_out, out_flights, is_mock=True)
                                done_steps += 1
                                progress.progress(min(done_steps / total_mock_steps, 1.0))

                        for dep_c, arr_c in in_chunk_pairs:
                            dep_id = ",".join(dep_c)
                            arr_id = ",".join(arr_c)
                            for rd in ret_dates:
                                p_in = {"departure_id": dep_id, "arrival_id": arr_id, "outbound_date": rd, "type": 2}
                                if not db.is_serpapi_query_covered(
                                    conn, dep_c, arr_c, rd, trip_type=2, ttl_hours=cache_ttl, is_mock=True, provider="mock"
                                ):
                                    in_flights = generate_mock_flights(dep_c, arr_c, rd, direction="inbound")
                                    db.store_flights(conn, "mock", p_in, in_flights, is_mock=True)
                                done_steps += 1
                                progress.progress(min(done_steps / total_mock_steps, 1.0))

                        matched = match_roundtrips(
                            conn,
                            origin_airports=exact_origins,
                            dest_airports=active_dests,
                            min_nights=int(exact_nmin),
                            max_nights=int(exact_nmax),
                            allow_different_return_airport=allow_diff_return,
                            direct_only=exact_direct,
                            query_hashes_outbound=None,
                            query_hashes_inbound=None,
                            out_date_from=str(exact_date_from),
                            out_date_to=str(exact_date_to),
                            ret_date_from=str(exact_ret_from),
                            ret_date_to=str(exact_ret_to),
                            out_weekdays=out_weekdays,
                            ret_weekdays=ret_weekdays,
                            is_mock=True,
                            expand_metro=bool(ec_metro_expand),
                            excluded_dest_airports=ec_excluded_dests,
                            ttl_hours=cache_ttl,
                        )
                        st.session_state.exact_results = ("matched", matched)
                        st.success(f"Matcher: {len(matched)} {t('combos')}")
                    else:
                        mock_rt_tasks: list[tuple[list[str], list[str], str, str, int]] = []
                        for dep_c, arr_c in out_chunk_pairs:
                            for od in out_dates:
                                d = datetime.strptime(od, "%Y-%m-%d")
                                for n in range(int(exact_nmin), int(exact_nmax) + 1):
                                    rd_dt = d + timedelta(days=n)
                                    rd_s = rd_dt.strftime("%Y-%m-%d")
                                    if rd_s < ret_from_s or rd_s > ret_to_s:
                                        continue
                                    if rd_dt.weekday() not in ret_indices:
                                        continue
                                    mock_rt_tasks.append((dep_c, arr_c, od, rd_s, n))

                        total_rt_steps = max(len(mock_rt_tasks), 1)
                        done_rt = 0
                        for dep_c, arr_c, od, rd_s, n in mock_rt_tasks:
                            dep_id = ",".join(dep_c)
                            arr_id = ",".join(arr_c)
                            p_rt = {
                                "departure_id": dep_id, "arrival_id": arr_id,
                                "outbound_date": od, "return_date": rd_s, "type": 1,
                            }
                            if not db.is_serpapi_query_covered(
                                conn, dep_c, arr_c, od,
                                trip_type=1, return_date=rd_s, ttl_hours=cache_ttl, is_mock=True, provider="mock",
                            ):
                                chunk_rt: list[dict] = []
                                for orig in dep_c:
                                    for dest in arr_c:
                                        if orig == dest:
                                            continue
                                        res = generate_mock_kiwi_flights(
                                            origin_airport=orig,
                                            dest_airport=dest,
                                            date_from=od,
                                            date_to=od,
                                            return_from=rd_s,
                                            return_to=rd_s,
                                            nights_in_dst_from=n,
                                            nights_in_dst_to=n,
                                        )
                                        chunk_rt.extend(res)
                                db.store_flights(conn, "mock", p_rt, chunk_rt, is_mock=True)
                            done_rt += 1
                            progress.progress(min(done_rt / total_rt_steps, 1.0))

                        all_rt = db.query_flights_by_criteria(
                            conn,
                            origins=exact_origins,
                            dests=active_dests,
                            direction="roundtrip",
                            provider="mock",
                            date_from=str(exact_date_from),
                            date_to=str(exact_date_to),
                            is_mock=True,
                            ttl_hours=cache_ttl,
                        )
                        all_rt = _filter_rt_return_origin(all_rt, exact_origins, allow_diff_return)
                        all_rt = _filter_rows_by_unified_schedule(
                            all_rt,
                            out_date_from=str(exact_date_from),
                            out_date_to=str(exact_date_to),
                            ret_date_from=str(exact_ret_from),
                            ret_date_to=str(exact_ret_to),
                            min_nights=int(exact_nmin),
                            max_nights=int(exact_nmax),
                            out_weekdays=out_weekdays,
                            ret_weekdays=ret_weekdays,
                            direct_only=bool(exact_direct),
                        )
                        all_rt.sort(key=lambda x: x.get("price_eur", 9999))
                        st.session_state.exact_results = ("kiwi", all_rt)
                        st.success(f"{len(all_rt)} {t('offers')} RT")
                else:
                    # LIVE SerpApi — jitter sleep ONLY between requests, never after the last call
                    http_sent = 0
                    skipped_count = 0
                    effective_max = min(user_max_calls, safety.HARD_MAX_CALLS_PER_SEARCH)

                    if is_oneway:
                        outbound_tasks: list[tuple[str, str, str, str]] = []
                        for dep_c, arr_c in out_chunk_pairs:
                            dep_id = ",".join(dep_c)
                            arr_id = ",".join(arr_c)
                            for od in out_dates:
                                outbound_tasks.append((dep_id, arr_id, od, "outbound"))

                        inbound_tasks: list[tuple[str, str, str, str]] = []
                        for dep_c, arr_c in in_chunk_pairs:
                            dep_id = ",".join(dep_c)
                            arr_id = ",".join(arr_c)
                            for rd in ret_dates:
                                inbound_tasks.append((dep_id, arr_id, rd, "inbound"))

                        interleaved_tasks: list[tuple[str, str, str, str]] = []
                        for idx in range(max(len(outbound_tasks), len(inbound_tasks))):
                            if idx < len(outbound_tasks):
                                interleaved_tasks.append(outbound_tasks[idx])
                            if idx < len(inbound_tasks):
                                interleaved_tasks.append(inbound_tasks[idx])

                        missing_live_ow = [
                            t_it for t_it in interleaved_tasks
                            if not db.is_serpapi_query_covered(
                                conn, t_it[0], t_it[1], t_it[2],
                                trip_type=2, ttl_hours=cache_ttl, is_mock=False, provider="serpapi_gf",
                            )
                        ]

                        if missing_live_ow and not effective_api_key:
                            st.error(t("set_api_key"))
                        else:
                            total_live_steps = max(min(len(missing_live_ow), effective_max), 1)
                            done_live = 0
                            for dep_id, arr_id, d_str, direction_label in missing_live_ow:
                                if http_sent >= effective_max:
                                    skipped_count += 1
                                    continue

                                p = {
                                    "departure_id": dep_id,
                                    "arrival_id": arr_id,
                                    "outbound_date": d_str,
                                    "type": 2,
                                }
                                try:
                                    if http_sent > 0:
                                        time.sleep(random.uniform(0.35, 0.9))
                                    api_params = serpapi_client.build_google_flights_params(
                                        departure_id=dep_id,
                                        arrival_id=arr_id,
                                        outbound_date=d_str,
                                        trip_type=2,
                                        api_key=effective_api_key,
                                        stops=None,
                                    )
                                    resp_data = safety.safe_http_get(
                                        serpapi_client.SERPAPI_BASE_URL,
                                        api_params,
                                        search_id,
                                        user_max_calls=user_max_calls,
                                        timeout=20,
                                    )
                                    flights = serpapi_client.parse_google_flights_response(
                                        resp_data, direction=direction_label, query_date=d_str
                                    )
                                    db.store_flights(conn, "serpapi_gf", p, flights, is_mock=False)
                                    http_sent += 1
                                    done_live += 1
                                    progress.progress(min(done_live / total_live_steps, 1.0))
                                except safety.APIError as e:
                                    st.warning(f"{direction_label.capitalize()} {dep_id}->{arr_id} {d_str}: {e}")
                                    break

                        if skipped_count > 0:
                            st.warning(
                                f"Osiągnięto limit {effective_max} zapytań HTTP. Pominięto {skipped_count} zapytań."
                                if st.session_state.get("lang", "EN") == "PL"
                                else f"Reached limit of {effective_max} HTTP requests. Skipped {skipped_count} queries."
                            )

                        matched = match_roundtrips(
                            conn,
                            origin_airports=exact_origins,
                            dest_airports=active_dests,
                            min_nights=int(exact_nmin),
                            max_nights=int(exact_nmax),
                            allow_different_return_airport=allow_diff_return,
                            direct_only=exact_direct,
                            query_hashes_outbound=None,
                            query_hashes_inbound=None,
                            out_date_from=str(exact_date_from),
                            out_date_to=str(exact_date_to),
                            ret_date_from=str(exact_ret_from),
                            ret_date_to=str(exact_ret_to),
                            out_weekdays=out_weekdays,
                            ret_weekdays=ret_weekdays,
                            is_mock=False,
                            expand_metro=bool(ec_metro_expand),
                            excluded_dest_airports=ec_excluded_dests,
                            ttl_hours=cache_ttl,
                        )
                        st.session_state.exact_results = ("matched", matched)
                        st.success(f"{http_sent} HTTP | Matcher: {len(matched)} {t('combos')}")

                    else:
                        live_rt_tasks: list[tuple[str, str, str, str]] = []
                        for o_chunk, d_chunk in out_chunk_pairs:
                            dep_id = ",".join(o_chunk)
                            arr_id = ",".join(d_chunk)
                            for od in out_dates:
                                d = datetime.strptime(od, "%Y-%m-%d")
                                for n in range(int(exact_nmin), int(exact_nmax) + 1):
                                    rd_dt = d + timedelta(days=n)
                                    rd = rd_dt.strftime("%Y-%m-%d")
                                    if rd < ret_from_s or rd > ret_to_s:
                                        continue
                                    if rd_dt.weekday() not in ret_indices:
                                        continue
                                    live_rt_tasks.append((dep_id, arr_id, od, rd))

                        missing_live_rt = [
                            rt_it for rt_it in live_rt_tasks
                            if not db.is_serpapi_query_covered(
                                conn, rt_it[0], rt_it[1], rt_it[2],
                                trip_type=1, return_date=rt_it[3], ttl_hours=cache_ttl,
                                is_mock=False, provider="serpapi_gf",
                            )
                        ]

                        if missing_live_rt and not effective_api_key:
                            st.error(t("set_api_key"))
                        else:
                            total_rt_live = max(min(len(missing_live_rt), effective_max), 1)
                            done_rt_live = 0
                            for dep_id, arr_id, od, rd in missing_live_rt:
                                if http_sent >= effective_max:
                                    skipped_count += 1
                                    continue

                                p = {"departure_id": dep_id, "arrival_id": arr_id,
                                     "outbound_date": od, "return_date": rd, "type": 1}
                                try:
                                    if http_sent > 0:
                                        time.sleep(random.uniform(0.35, 0.9))
                                    api_params = serpapi_client.build_google_flights_params(
                                        departure_id=dep_id, arrival_id=arr_id,
                                        outbound_date=od, return_date=rd, trip_type=1,
                                        api_key=effective_api_key,
                                        stops=None,
                                    )
                                    resp_data = safety.safe_http_get(
                                        serpapi_client.SERPAPI_BASE_URL,
                                        api_params, search_id,
                                        user_max_calls=user_max_calls, timeout=20,
                                    )
                                    flights = serpapi_client.parse_google_flights_response(
                                        resp_data, direction="roundtrip", query_date=od, return_date=rd,
                                    )
                                    db.store_flights(conn, "serpapi_gf", p, flights, is_mock=False)
                                    http_sent += 1
                                    done_rt_live += 1
                                    progress.progress(min(done_rt_live / total_rt_live, 1.0))
                                except safety.APIError as e:
                                    st.warning(f"RT {dep_id}->{arr_id} {od}/{rd}: {e}")
                                    break

                        if skipped_count > 0:
                            st.warning(
                                f"Osiągnięto limit {effective_max} zapytań HTTP. Pominięto {skipped_count} zapytań."
                                if st.session_state.get("lang", "EN") == "PL"
                                else f"Reached limit of {effective_max} HTTP requests. Skipped {skipped_count} queries."
                            )

                        all_rt_results = db.query_flights_by_criteria(
                            conn,
                            origins=exact_origins,
                            dests=active_dests,
                            direction="roundtrip",
                            provider="serpapi_gf",
                            date_from=str(exact_date_from),
                            date_to=str(exact_date_to),
                            is_mock=False,
                            ttl_hours=cache_ttl,
                        )
                        all_rt_results = _filter_rt_return_origin(all_rt_results, exact_origins, allow_diff_return)
                        all_rt_results = _filter_rows_by_unified_schedule(
                            all_rt_results,
                            out_date_from=str(exact_date_from),
                            out_date_to=str(exact_date_to),
                            ret_date_from=str(exact_ret_from),
                            ret_date_to=str(exact_ret_to),
                            min_nights=int(exact_nmin),
                            max_nights=int(exact_nmax),
                            out_weekdays=out_weekdays,
                            ret_weekdays=ret_weekdays,
                            direct_only=bool(exact_direct),
                        )
                        all_rt_results.sort(key=lambda x: x.get("price_eur", 9999))
                        st.session_state.exact_results = ("rt_live", all_rt_results)
                        st.success(f"{http_sent} HTTP | {len(all_rt_results)} {t('results')}")

                    if http_sent > 0:
                        _get_cached_serpapi_account.clear()

            finally:
                if progress is not None:
                    progress.empty()
                if conn is not None:
                    conn.close()
                st.session_state.search_running = False

    # Display Exact results (strictly filtered by active origin & destination multiselects)
    if st.session_state.exact_results:
        rtype, rdata = st.session_state.exact_results
        ec_ret_allowed = (
            expand_with_metro_siblings(active_dests, excluded_airports=ec_excluded_dests)
            if ec_metro_expand
            else list(active_dests)
        )
        if rtype == "matched":
            active_matched = _filter_matched_rows_by_active_criteria(
                rdata,
                origins=exact_origins,
                active_dests=active_dests,
                ret_allowed_dests=ec_ret_allowed,
                allow_diff_return=bool(allow_diff_return),
                out_date_from=str(exact_date_from),
                out_date_to=str(exact_date_to),
                ret_date_from=str(exact_ret_from),
                ret_date_to=str(exact_ret_to),
                min_nights=int(exact_nmin),
                max_nights=int(exact_nmax),
                out_weekdays=out_weekdays,
                ret_weekdays=ret_weekdays,
                direct_only=bool(exact_direct),
            )
            df = _format_matched_results(active_matched)
            if not df.empty:
                st.markdown(f"**{len(df)} {t('combos')}**")
                df = _apply_local_filters(df, "ec")
                df = _render_snapshot_toolbar(
                    df, "exact", "ec",
                    origins=exact_origins, dests=active_dests,
                    dep_from=str(exact_date_from), dep_to=str(exact_date_to),
                    ret_from=str(exact_ret_from), ret_to=str(exact_ret_to),
                )
                df = _render_grouping_view_bar(df, "ec")
                st.dataframe(df, column_config=get_column_config(), width="stretch", hide_index=True)
            else:
                st.info(t("no_results"))
        elif rtype in ("kiwi", "rt_live"):
            filtered_rt = _filter_rt_rows_by_active_airports(
                rdata,
                origins=exact_origins,
                active_dests=active_dests,
                ret_allowed_dests=ec_ret_allowed,
                allow_diff_return=bool(allow_diff_return),
            )
            filtered_rt = _filter_rows_by_unified_schedule(
                filtered_rt,
                out_date_from=str(exact_date_from),
                out_date_to=str(exact_date_to),
                ret_date_from=str(exact_ret_from),
                ret_date_to=str(exact_ret_to),
                min_nights=int(exact_nmin),
                max_nights=int(exact_nmax),
                out_weekdays=out_weekdays,
                ret_weekdays=ret_weekdays,
                direct_only=bool(exact_direct),
            )
            df = _format_kiwi_results(filtered_rt)
            if not df.empty:
                lbl_unit = t("offers") if rtype == "kiwi" else t("results")
                st.markdown(f"**{len(df)} {lbl_unit} RT**")
                rt_pfx = "ec_rt" if rtype == "kiwi" else "ec_rtl"
                df = _apply_local_filters(df, rt_pfx)
                df = _render_snapshot_toolbar(
                    df, "exact", rt_pfx,
                    origins=exact_origins, dests=active_dests,
                    dep_from=str(exact_date_from), dep_to=str(exact_date_to),
                    ret_from=str(exact_ret_from), ret_to=str(exact_ret_to),
                )
                df = _render_grouping_view_bar(df, rt_pfx)
                st.dataframe(df, column_config=get_column_config(), width="stretch", hide_index=True)
            else:
                st.info(t("no_results"))


# =========================================================================
# TAB D: Combined (Kiwi + SerpApi)
# =========================================================================
with tab_combined:
    st.caption(t("tab_d_sub"))
    cb_flash = st.session_state.pop("cb_fav_flash", None)
    if cb_flash:
        st.success(cb_flash)

    cb1, cb2, cb3, cb4 = st.columns([2, 2, 2.5, 1.5])

    with cb1:
        st.markdown(f"**{t('from')}**")
        comb_origins = _compact_airport_selector(
            t("origin_group"), ORIGIN_GROUPS, "cb_orig", peer_prefixes=("kb_orig", "ec_orig"),
        )
        if comb_origins:
            st.caption(_format_combined_airport_caption(comb_origins))
        comb_allow_diff_return = st.checkbox(
            t("allow_diff_return"),
            key="cb_flex",
            on_change=_sync_widget_value, args=("cb_flex", "ec_flex"),
        )

    with cb2:
        st.markdown(f"**{t('to')}**")
        cb_dsrc_opts = [t("region"), t("metro")]
        if st.session_state.get("cb_dsrc") not in cb_dsrc_opts:
            st.session_state["cb_dsrc"] = cb_dsrc_opts[0]
        comb_dest_source = st.radio(
            t("source"), cb_dsrc_opts, key="cb_dsrc", horizontal=True,
            on_change=_sync_shared_field, args=("cb", "dsrc"),
        )
        if comb_dest_source in (t("region"), "Region"):
            cb_dest_prefix = "cb_dreg"
            cb_dest_groups_dict = DESTINATION_REGIONS
            comb_dests = _compact_airport_selector(
                t("target_region"), DESTINATION_REGIONS, "cb_dreg", peer_prefixes=("kb_dreg", "ec_dreg"),
            )
        else:
            cb_dest_prefix = "cb_dmet"
            cb_dest_groups_dict = METRO_GROUPS
            comb_dests = _compact_airport_selector(
                t("metro_group"), METRO_GROUPS, "cb_dmet", peer_prefixes=("kb_dmet", "ec_dmet"),
            )

        comb_metro_expand = st.checkbox(
            "Dołącz siostrzane lotniska Metro (np. FCO -> +CIA)" if st.session_state.get("lang", "EN") == "PL" else "Auto-include Metro sibling airports (e.g. FCO -> +CIA)",
            key="cb_metro_expand",
            on_change=_sync_widget_value, args=("cb_metro_expand", "ec_metro_expand"),
        )
        comb_active_dests, cb_excluded_dests = _resolve_active_dests(
            comb_dests, bool(comb_metro_expand), cb_dest_prefix, cb_dest_groups_dict,
        )
        if comb_active_dests:
            st.caption(_format_combined_airport_caption(comb_active_dests, peer_airports=comb_origins, raw_selected_count=len(comb_dests)))

    with cb3:
        st.markdown(f"**{t('when_stay')}**")
        cbd1, cbd2 = st.columns(2)
        with cbd1:
            comb_date_from = st.date_input(
                t("dep_from"), format="YYYY-MM-DD", key="cb_df",
                on_change=_sync_shared_field, args=("cb", "df"),
            )
        with cbd2:
            comb_date_to = st.date_input(
                t("dep_to"), format="YYYY-MM-DD", key="cb_dt",
                on_change=_sync_shared_field, args=("cb", "dt"),
            )

        cbr1, cbr2 = st.columns(2)
        with cbr1:
            comb_ret_from = st.date_input(
                t("ret_from"), format="YYYY-MM-DD", key="cb_rf",
                on_change=_sync_shared_field, args=("cb", "rf"),
            )
        with cbr2:
            comb_ret_to = st.date_input(
                t("ret_to"), format="YYYY-MM-DD", key="cb_rt",
                on_change=_sync_shared_field, args=("cb", "rt"),
            )

        cbn1, cbn2 = st.columns(2)
        with cbn1:
            comb_nmin = st.number_input(
                t("min_nights"), min_value=1, key="cb_nmin",
                on_change=_sync_shared_field, args=("cb", "nmin"),
            )
        with cbn2:
            comb_nmax = st.number_input(
                t("max_nights"), min_value=1, key="cb_nmax",
                on_change=_sync_shared_field, args=("cb", "nmax"),
            )

        _sync_weekdays_with_date_range(comb_date_from, comb_date_to, "cb_owd", "cb_prev_out_range")
        _sync_weekdays_with_date_range(comb_ret_from, comb_ret_to, "cb_rwd", "cb_prev_ret_range")

        st.markdown(f"**{t('dep_weekdays')}:**")
        comb_out_weekdays = st.multiselect(
            t("dep_weekdays"),
            options=WEEKDAYS_PL,
            format_func=lambda wd: WEEKDAY_PL_TO_EN.get(wd, wd) if st.session_state.get("lang", "EN") == "EN" else wd,
            key="cb_owd",
            label_visibility="collapsed",
            on_change=_sync_shared_weekdays,
            args=("cb", "owd", "df", "dt", "prev_out_range"),
        )
        st.markdown(f"**{t('ret_weekdays')}:**")
        comb_ret_weekdays = st.multiselect(
            t("ret_weekdays"),
            options=WEEKDAYS_PL,
            format_func=lambda wd: WEEKDAY_PL_TO_EN.get(wd, wd) if st.session_state.get("lang", "EN") == "EN" else wd,
            key="cb_rwd",
            label_visibility="collapsed",
            on_change=_sync_shared_weekdays,
            args=("cb", "rwd", "rf", "rt", "prev_ret_range"),
        )

    with cb4:
        st.markdown(f"**{t('options_start')}**")
        comb_max_price = st.number_input(
            t("max_price"), min_value=0, step=10, key="cb_maxp",
            on_change=_sync_widget_value, args=("cb_maxp", "kb_maxp"),
        )
        comb_direct = st.checkbox(
            t("direct_only"), key="cb_dir",
            on_change=_sync_shared_field, args=("cb", "dir"),
        )

        if user_max_calls >= 15 and not st.session_state.mock_mode:
            st.warning(
                f"**VERY RISKY ({user_max_calls} HTTP):** High Kiwi MCP rate-limit / IP ban risk at large batch sizes!"
                if st.session_state.get("lang", "EN") == "EN"
                else f"**BARDZO RYZYKOWNE ({user_max_calls} HTTP):** Wysokie ryzyko bana / blokady IP w Kiwi MCP przy dużych seriach!"
            )

        comb_dryrun = st.button(t("btn_dryrun"), key="cb_dr", width="stretch")
        comb_exec = st.button(
            t("btn_search_both"), key="cb_ex", width="stretch",
            disabled=st.session_state.search_running, type="primary",
        )
        comb_load_sql = st.button(t("btn_load_sql"), key="cb_load_sql", width="stretch")

        cb_fav_name_form = st.text_input(
            t("fav_name_label"),
            placeholder=t("fav_name_label"),
            key="cb_form_fav_name",
            label_visibility="collapsed",
        )
        comb_add_fav = st.button(t("btn_add_favorite"), key="cb_form_fav_btn", width="stretch")
        st.button(
            t("btn_reset_query"),
            key="cb_reset_btn",
            width="stretch",
            on_click=_reset_query_forms,
        )

    if comb_dryrun or comb_exec or comb_load_sql or comb_add_fav:
        st.session_state["last_active_engine_tab"] = "combined"

    comb_dest_src_norm = "region" if comb_dest_source in (t("region"), "Region") else "metro"
    comb_dest_groups_sel = list(
        st.session_state.get("cb_dreg_groups" if comb_dest_src_norm == "region" else "cb_dmet_groups", [])
    )
    comb_current_profile = {
        "origin_groups": list(st.session_state.get("cb_orig_groups", [])),
        "origins": list(comb_origins),
        "allow_diff_return": bool(comb_allow_diff_return),
        "dest_source": comb_dest_src_norm,
        "dest_groups": comb_dest_groups_sel,
        "dests": list(comb_dests),
        "excluded_dests": list(cb_excluded_dests),
        "metro_expand": bool(comb_metro_expand),
        "metro_expand_explicit": bool(comb_metro_expand),
        "dep_from": str(comb_date_from),
        "dep_to": str(comb_date_to),
        "ret_from": str(comb_ret_from),
        "ret_to": str(comb_ret_to),
        "nmin": int(comb_nmin),
        "nmax": int(comb_nmax),
        "out_weekdays": list(comb_out_weekdays),
        "ret_weekdays": list(comb_ret_weekdays),
        "max_price": int(comb_max_price),
        "direct_only": bool(comb_direct),
    }

    if comb_add_fav:
        if not comb_origins or not comb_active_dests:
            st.error(t("select_airports_err"))
        else:
            conn_fav = db.get_connection()
            try:
                db.save_search_profile(
                    conn_fav, tab_target="combined", params=comb_current_profile,
                    name=cb_fav_name_form, is_favorite=True,
                )
            finally:
                conn_fav.close()
            st.session_state["cb_fav_flash"] = (
                "★ Added current Combined query to Favorites."
                if st.session_state.get("lang", "EN") == "EN"
                else "★ Dodano bieżące zapytanie Połączone do Ulubionych."
            )
            st.rerun()

    comb_out_dates = (
        _generate_dates_in_range(
            datetime.combine(comb_date_from, datetime.min.time()),
            datetime.combine(comb_date_to, datetime.min.time()),
            comb_out_weekdays,
        )
        if (comb_origins and comb_active_dests)
        else []
    )
    comb_ret_dates = (
        _compute_return_dates(
            comb_out_dates,
            int(comb_nmin),
            int(comb_nmax),
            comb_ret_weekdays,
            ret_from_limit=str(comb_ret_from),
            ret_to_limit=str(comb_ret_to),
        )
        if comb_out_dates
        else []
    )

    # Combined Dry-Run (both engines)
    if comb_dryrun:
        val_err = _validate_schedule_inputs(
            comb_date_from, comb_date_to, comb_ret_from, comb_ret_to, int(comb_nmin), int(comb_nmax)
        )
        if val_err:
            st.error(val_err)
        elif not comb_origins or not comb_active_dests:
            st.error(t("select_airports_err"))
        elif not comb_out_dates:
            st.error(t("no_out_dates"))
        else:
            conn = db.get_connection()
            try:
                kiwi_total_q = kiwi_mcp.count_kiwi_queries(comb_origins, comb_active_dests)
                kiwi_cached = 0
                for orig in comb_origins:
                    for dest in comb_active_dests:
                        if orig == dest:
                            continue
                        uncov = db.compute_uncovered_kiwi_range(
                            conn, orig, dest, str(comb_date_from), str(comb_date_to),
                            int(comb_nmin), int(comb_nmax), cache_ttl,
                            is_mock=st.session_state.mock_mode,
                            req_ret_from=str(comb_ret_from),
                            req_ret_to=str(comb_ret_to),
                            direct_only=bool(comb_direct),
                        )
                        if uncov is None:
                            kiwi_cached += 1
                kiwi_http_needed = max(0, kiwi_total_q - kiwi_cached)

                c_orig_chunks = serpapi_client.chunk_airports(comb_origins, 6)
                c_dest_chunks = serpapi_client.chunk_airports(comb_active_dests, 6)
                c_out_pairs = _build_serpapi_chunk_pairs(comb_origins, comb_active_dests)
                c_in_pairs = _build_serpapi_chunk_pairs(comb_active_dests, comb_origins)
                serp_total_q = len(c_out_pairs) * len(comb_out_dates) + len(c_in_pairs) * len(comb_ret_dates)
                serp_cache_prov = "mock" if st.session_state.mock_mode else "serpapi_gf"
                serp_cached = 0
                for oc, dc in c_out_pairs:
                    for od in comb_out_dates:
                        if db.is_serpapi_query_covered(
                            conn, oc, dc, od, trip_type=2, ttl_hours=cache_ttl,
                            is_mock=st.session_state.mock_mode, provider=serp_cache_prov,
                        ):
                            serp_cached += 1
                for dc, oc in c_in_pairs:
                    for rd in comb_ret_dates:
                        if db.is_serpapi_query_covered(
                            conn, dc, oc, rd, trip_type=2, ttl_hours=cache_ttl,
                            is_mock=st.session_state.mock_mode, provider=serp_cache_prov,
                        ):
                            serp_cached += 1
                serp_http_needed = max(0, serp_total_q - serp_cached)
            finally:
                conn.close()

            total_http_needed = kiwi_http_needed + serp_http_needed
            effective_max = min(user_max_calls, safety.HARD_MAX_CALLS_PER_SEARCH)
            if st.session_state.lang == "EN":
                st.info(
                    f"**Kiwi MCP:** {kiwi_total_q} pairs | Cache: {kiwi_cached} | HTTP needed: **{kiwi_http_needed}**\n\n"
                    f"**SerpApi One-Way:** {serp_total_q} queries ({len(c_orig_chunks)}×{len(c_dest_chunks)} chunks) | Cache: {serp_cached} | HTTP needed: **{serp_http_needed}**\n\n"
                    f"**Combined HTTP needed: {total_http_needed}** (current budget cap: {effective_max})"
                )
            else:
                st.info(
                    f"**Kiwi MCP:** {kiwi_total_q} par | Cache: {kiwi_cached} | Do pobrania (HTTP): **{kiwi_http_needed}**\n\n"
                    f"**SerpApi One-Way:** {serp_total_q} zapytań ({len(c_orig_chunks)}×{len(c_dest_chunks)} paczek) | Cache: {serp_cached} | Do pobrania (HTTP): **{serp_http_needed}**\n\n"
                    f"**Łącznie HTTP do pobrania: {total_http_needed}** (bieżący limit: {effective_max})"
                )

            if total_http_needed > effective_max:
                if st.session_state.lang == "EN":
                    st.error(
                        f"Combined search requires **{total_http_needed}** new HTTP requests (current limit: {effective_max}). "
                        f"You can raise the **'Max HTTP requests / search'** slider in the left **Settings** panel "
                        f"(up to {safety.HARD_MAX_CALLS_PER_SEARCH}), narrow dates/weekdays, or fetch in batches!"
                    )
                else:
                    st.error(
                        f"Połączone wyszukiwanie wymaga **{total_http_needed}** nowych zapytań HTTP (bieżący limit: {effective_max}). "
                        f"Możesz zwiększyć suwak **'Maks. zapytań HTTP / wyszukiwanie'** w lewym panelu **Ustawienia** "
                        f"(do {safety.HARD_MAX_CALLS_PER_SEARCH}), zawęzić daty/dni tygodnia lub pobierać dane w partiach!"
                    )
            elif serp_http_needed > 0:
                cost_rep = safety.calculate_search_cost(
                    serp_total_q, serp_cached, serp_cache_prov, effective_api_key, user_max_calls
                )
                if cost_rep.blocked:
                    st.warning(cost_rep.block_reason)
                for d in cost_rep.details:
                    st.caption(d)

    # Combined Load from SQLite (0 API)
    if comb_load_sql or st.session_state.pop("cb_trigger_sql_load", False):
        val_err = _validate_schedule_inputs(
            comb_date_from, comb_date_to, comb_ret_from, comb_ret_to, int(comb_nmin), int(comb_nmax)
        )
        if val_err:
            st.error(val_err)
        elif not comb_origins or not comb_active_dests:
            st.error(t("select_airports_err"))
        else:
            conn = db.get_connection()
            try:
                df_comb = _build_combined_results_df(
                    conn,
                    origins=comb_origins,
                    dests=comb_active_dests,
                    dep_from=str(comb_date_from),
                    dep_to=str(comb_date_to),
                    ret_from=str(comb_ret_from),
                    ret_to=str(comb_ret_to),
                    nmin=int(comb_nmin),
                    nmax=int(comb_nmax),
                    out_weekdays=comb_out_weekdays,
                    ret_weekdays=comb_ret_weekdays,
                    allow_diff_return=comb_allow_diff_return,
                    direct_only=bool(comb_direct),
                    max_price_eur=float(comb_max_price) if comb_max_price > 0 else None,
                    is_mock=st.session_state.mock_mode,
                    expand_metro=bool(comb_metro_expand),
                    excluded_dest_airports=cb_excluded_dests,
                    ttl_hours=cache_ttl,
                )
            finally:
                conn.close()
            st.session_state.combined_results = df_comb
            st.success(
                f"Loaded {len(df_comb)} combined deals (Kiwi + SerpApi) from local SQLite (0 API, TTL <= {cache_ttl}h)."
                if st.session_state.lang == "EN"
                else f"Wczytano {len(df_comb)} połączonych okazji (Kiwi + SerpApi) z lokalnej bazy SQLite (0 API, TTL <= {cache_ttl}h)."
            )

    # Combined Search Both (Kiwi MCP + SerpApi One-Way within user_max_calls)
    if comb_exec:
        val_err = _validate_schedule_inputs(
            comb_date_from, comb_date_to, comb_ret_from, comb_ret_to, int(comb_nmin), int(comb_nmax)
        )
        if val_err:
            st.error(val_err)
        elif st.session_state.search_running:
            st.error(t("search_in_progress"))
        elif not comb_origins or not comb_active_dests:
            st.error(t("select_airports_err"))
        elif not comb_out_dates:
            st.error(t("no_out_dates"))
        else:
            conn = None
            progress = None
            try:
                st.session_state.search_running = True
                conn = db.get_connection()
                db.save_search_profile(conn, "combined", comb_current_profile, is_favorite=False)
                search_id = str(uuid.uuid4())[:8]
                safety.reset_call_counter(search_id)
                progress = st.progress(0)
                effective_max = min(user_max_calls, safety.HARD_MAX_CALLS_PER_SEARCH)
                http_sent_kiwi = 0
                http_sent_serp = 0
                skipped_comb = 0
                c_out_pairs = _build_serpapi_chunk_pairs(comb_origins, comb_active_dests)
                c_in_pairs = _build_serpapi_chunk_pairs(comb_active_dests, comb_origins)

                if st.session_state.mock_mode:
                    total_mock_comb = max(
                        kiwi_mcp.count_kiwi_queries(comb_origins, comb_active_dests)
                        + len(c_out_pairs) * len(comb_out_dates)
                        + len(c_in_pairs) * len(comb_ret_dates),
                        1,
                    )
                    done_mock_comb = 0
                    for orig in comb_origins:
                        for dest in comb_active_dests:
                            if orig == dest:
                                continue
                            uncov = db.compute_uncovered_kiwi_range(
                                conn, orig, dest, str(comb_date_from), str(comb_date_to),
                                int(comb_nmin), int(comb_nmax), cache_ttl,
                                is_mock=True,
                                req_ret_from=str(comb_ret_from),
                                req_ret_to=str(comb_ret_to),
                                direct_only=bool(comb_direct),
                            )
                            if uncov is not None:
                                mf, mt = uncov
                                p_k = {
                                    "flyFrom": orig, "flyTo": dest, "date_from": mf, "date_to": mt,
                                    "return_from": str(comb_ret_from), "return_to": str(comb_ret_to),
                                    "nmin": int(comb_nmin), "nmax": int(comb_nmax),
                                    "direct_only": bool(comb_direct),
                                }
                                res_k = generate_mock_kiwi_flights(
                                    origin_airport=orig, dest_airport=dest, date_from=mf, date_to=mt,
                                    return_from=str(comb_ret_from), return_to=str(comb_ret_to),
                                    nights_in_dst_from=int(comb_nmin), nights_in_dst_to=int(comb_nmax),
                                )
                                db.store_flights(conn, "mock", p_k, res_k, is_mock=True)
                            done_mock_comb += 1
                            progress.progress(min(done_mock_comb / total_mock_comb, 1.0))
                    for oc, dc in c_out_pairs:
                        dep_id = ",".join(oc)
                        arr_id = ",".join(dc)
                        for od in comb_out_dates:
                            p_out = {"departure_id": dep_id, "arrival_id": arr_id, "outbound_date": od, "type": 2}
                            if not db.is_serpapi_query_covered(
                                conn, oc, dc, od, trip_type=2, ttl_hours=cache_ttl, is_mock=True, provider="mock"
                            ):
                                out_fl = generate_mock_flights(oc, dc, od, direction="outbound")
                                db.store_flights(conn, "mock", p_out, out_fl, is_mock=True)
                            done_mock_comb += 1
                            progress.progress(min(done_mock_comb / total_mock_comb, 1.0))
                    for dc, oc in c_in_pairs:
                        dep_id = ",".join(dc)
                        arr_id = ",".join(oc)
                        for rd in comb_ret_dates:
                            p_in = {"departure_id": dep_id, "arrival_id": arr_id, "outbound_date": rd, "type": 2}
                            if not db.is_serpapi_query_covered(
                                conn, dc, oc, rd, trip_type=2, ttl_hours=cache_ttl, is_mock=True, provider="mock"
                            ):
                                in_fl = generate_mock_flights(dc, oc, rd, direction="inbound")
                                db.store_flights(conn, "mock", p_in, in_fl, is_mock=True)
                            done_mock_comb += 1
                            progress.progress(min(done_mock_comb / total_mock_comb, 1.0))
                else:
                    # LIVE: jitter sleep ONLY between same-provider requests, never after final request
                    missing_kiwi_tasks: list[tuple[str, str, str, str]] = []
                    for orig in comb_origins:
                        for dest in comb_active_dests:
                            if orig == dest:
                                continue
                            uncov = db.compute_uncovered_kiwi_range(
                                conn, orig, dest, str(comb_date_from), str(comb_date_to),
                                int(comb_nmin), int(comb_nmax), cache_ttl,
                                is_mock=False,
                                req_ret_from=str(comb_ret_from),
                                req_ret_to=str(comb_ret_to),
                                direct_only=bool(comb_direct),
                            )
                            if uncov is not None:
                                missing_kiwi_tasks.append((orig, dest, uncov[0], uncov[1]))

                    c_out_tasks = [
                        (",".join(oc), ",".join(dc), od, "outbound")
                        for oc, dc in c_out_pairs for od in comb_out_dates
                    ]
                    c_in_tasks = [
                        (",".join(dc), ",".join(oc), rd, "inbound")
                        for dc, oc in c_in_pairs for rd in comb_ret_dates
                    ]
                    c_interleaved: list[tuple[str, str, str, str]] = []
                    for idx in range(max(len(c_out_tasks), len(c_in_tasks))):
                        if idx < len(c_out_tasks):
                            c_interleaved.append(c_out_tasks[idx])
                        if idx < len(c_in_tasks):
                            c_interleaved.append(c_in_tasks[idx])

                    missing_serp_tasks = [
                        t_item for t_item in c_interleaved
                        if not db.is_serpapi_query_covered(
                            conn, t_item[0], t_item[1], t_item[2],
                            trip_type=2, ttl_hours=cache_ttl, is_mock=False, provider="serpapi_gf",
                        )
                    ]

                    has_serp_work = bool(effective_api_key and missing_serp_tasks)
                    kiwi_cap = (
                        min(len(missing_kiwi_tasks), max(1, effective_max // 2))
                        if has_serp_work
                        else min(len(missing_kiwi_tasks), effective_max)
                    )
                    est_serp_runs = (
                        min(len(missing_serp_tasks), max(0, effective_max - kiwi_cap))
                        if effective_api_key
                        else 0
                    )
                    total_live_comb = max(kiwi_cap + est_serp_runs, 1)
                    done_live_comb = 0

                    # Phase 1: Kiwi MCP
                    if missing_kiwi_tasks and kiwi_cap > 0:
                        k_client = kiwi_mcp.KiwiMCPClient()
                        k_consec_err = 0
                        for orig, dest, mf, mt in missing_kiwi_tasks:
                            if http_sent_kiwi >= kiwi_cap:
                                skipped_comb += 1
                                continue
                            p_k = {
                                "flyFrom": orig, "flyTo": dest, "date_from": mf, "date_to": mt,
                                "return_from": str(comb_ret_from), "return_to": str(comb_ret_to),
                                "nmin": int(comb_nmin), "nmax": int(comb_nmax),
                                "direct_only": bool(comb_direct),
                            }
                            try:
                                if http_sent_kiwi > 0:
                                    time.sleep(random.uniform(1.2, 2.4))
                                http_sent_kiwi += 1
                                raw_k = k_client.search_flight(
                                    fly_from=orig, fly_to=dest,
                                    departure_date=mf, departure_date_to=mt,
                                    return_date=str(comb_ret_from), return_date_to=str(comb_ret_to),
                                    nights_in_dst_from=int(comb_nmin), nights_in_dst_to=int(comb_nmax),
                                    currency="EUR",
                                    max_sector_stopovers=0 if comb_direct else None,
                                )
                                parsed_k = kiwi_mcp.parse_kiwi_response(raw_k, orig, dest)
                                k_consec_err = 0
                                k_dicts = [
                                    {
                                        "provider": "kiwi_mcp", "direction": "roundtrip",
                                        "orig_airport": pk["orig_airport"], "dest_airport": pk["dest_airport"],
                                        "orig_metro_group": pk["orig_metro_group"], "dest_metro_group": pk["dest_metro_group"],
                                        "flight_date": pk.get("outbound_date", ""),
                                        "departure_time": pk.get("outbound_dep_time"),
                                        "arrival_time": pk.get("outbound_arr_time"),
                                        "airline": pk.get("outbound_airline", ""),
                                        "flight_no": pk.get("outbound_flight_no", ""),
                                        "price_eur": pk["price_eur"], "currency": "EUR",
                                        "stops": pk.get("stops", 0), "duration_min": pk.get("duration_min"),
                                        "is_mock": False, "raw_json": json.dumps(pk),
                                    }
                                    for pk in parsed_k
                                    if pk.get("outbound_date") and pk.get("return_date")
                                ]
                                db.store_flights(conn, "kiwi_mcp", p_k, k_dicts, is_mock=False)
                                done_live_comb += 1
                                progress.progress(min(done_live_comb / total_live_comb, 1.0))
                            except Exception as exc:
                                k_consec_err += 1
                                done_live_comb += 1
                                progress.progress(min(done_live_comb / total_live_comb, 1.0))
                                st.warning(f"Kiwi {orig}->{dest}: {safety._redact_api_key(str(exc))}")
                                if k_consec_err >= 2:
                                    break

                    # Phase 2: SerpApi One-Way (using remaining shared HTTP budget)
                    serp_budget = max(0, effective_max - http_sent_kiwi)
                    if missing_serp_tasks and not effective_api_key:
                        st.info(t("set_api_key"))
                    elif missing_serp_tasks and serp_budget > 0:
                        for dep_id, arr_id, d_str, dir_lbl in missing_serp_tasks:
                            if http_sent_serp >= serp_budget:
                                skipped_comb += 1
                                continue
                            p_s = {"departure_id": dep_id, "arrival_id": arr_id, "outbound_date": d_str, "type": 2}
                            try:
                                if http_sent_serp > 0:
                                    time.sleep(random.uniform(0.35, 0.9))
                                api_p = serpapi_client.build_google_flights_params(
                                    departure_id=dep_id, arrival_id=arr_id, outbound_date=d_str,
                                    trip_type=2, api_key=effective_api_key, stops=None,
                                )
                                resp_s = safety.safe_http_get(
                                    serpapi_client.SERPAPI_BASE_URL, api_p, search_id,
                                    user_max_calls=serp_budget, timeout=20,
                                )
                                fl_s = serpapi_client.parse_google_flights_response(
                                    resp_s, direction=dir_lbl, query_date=d_str
                                )
                                db.store_flights(conn, "serpapi_gf", p_s, fl_s, is_mock=False)
                                http_sent_serp += 1
                                done_live_comb += 1
                                progress.progress(min(done_live_comb / total_live_comb, 1.0))
                            except safety.APIError as exc:
                                st.warning(f"SerpApi {dir_lbl} {dep_id}->{arr_id} {d_str}: {exc}")
                                break

                    if http_sent_serp > 0:
                        _get_cached_serpapi_account.clear()

                    if skipped_comb > 0:
                        st.warning(
                            f"Osiągnięto limit {effective_max} zapytań HTTP. Pominięto {skipped_comb} zapytań (pobierz kolejną partię lub zwiększ suwak w Ustawieniach)."
                            if st.session_state.get("lang", "EN") == "PL"
                            else f"Reached limit of {effective_max} HTTP requests. Skipped {skipped_comb} queries (run next batch or raise slider in Settings)."
                        )

                df_comb = _build_combined_results_df(
                    conn,
                    origins=comb_origins,
                    dests=comb_active_dests,
                    dep_from=str(comb_date_from),
                    dep_to=str(comb_date_to),
                    ret_from=str(comb_ret_from),
                    ret_to=str(comb_ret_to),
                    nmin=int(comb_nmin),
                    nmax=int(comb_nmax),
                    out_weekdays=comb_out_weekdays,
                    ret_weekdays=comb_ret_weekdays,
                    allow_diff_return=comb_allow_diff_return,
                    direct_only=bool(comb_direct),
                    max_price_eur=float(comb_max_price) if comb_max_price > 0 else None,
                    is_mock=st.session_state.mock_mode,
                    expand_metro=bool(comb_metro_expand),
                    excluded_dest_airports=cb_excluded_dests,
                    ttl_hours=cache_ttl,
                )
                st.session_state.combined_results = df_comb
                st.success(
                    f"Combined search done (Kiwi: {http_sent_kiwi} HTTP, SerpApi: {http_sent_serp} HTTP) | {len(df_comb)} deduplicated deals."
                    if st.session_state.lang == "EN"
                    else f"Zakończono (Kiwi: {http_sent_kiwi} HTTP, SerpApi: {http_sent_serp} HTTP) | {len(df_comb)} połączonych okazji."
                )
            finally:
                if progress is not None:
                    progress.empty()
                if conn is not None:
                    conn.close()
                st.session_state.search_running = False

    # Display Combined results (strictly filtered by active origin & destination multiselects)
    if st.session_state.combined_results is not None:
        cb_ret_allowed = (
            expand_with_metro_siblings(comb_active_dests, excluded_airports=cb_excluded_dests)
            if comb_metro_expand
            else list(comb_active_dests)
        )
        df_c = _filter_combined_df_by_active_criteria(
            st.session_state.combined_results,
            origins=comb_origins,
            active_dests=comb_active_dests,
            ret_allowed_dests=cb_ret_allowed,
            allow_diff_return=bool(comb_allow_diff_return),
            out_date_from=str(comb_date_from),
            out_date_to=str(comb_date_to),
            ret_date_from=str(comb_ret_from),
            ret_date_to=str(comb_ret_to),
            min_nights=int(comb_nmin),
            max_nights=int(comb_nmax),
            out_weekdays=comb_out_weekdays,
            ret_weekdays=comb_ret_weekdays,
            direct_only=bool(comb_direct),
            max_price=float(comb_max_price) if comb_max_price > 0 else None,
        )
        if isinstance(df_c, pd.DataFrame) and not df_c.empty:
            st.markdown(f"**{len(df_c)} {t('offers')} (Kiwi + SerpApi)**")
            df_c = _apply_local_filters(df_c, "cb")
            df_c = _render_snapshot_toolbar(
                df_c, "combined", "cb",
                origins=comb_origins, dests=comb_active_dests,
                dep_from=str(comb_date_from), dep_to=str(comb_date_to),
                ret_from=str(comb_ret_from), ret_to=str(comb_ret_to),
            )
            df_c = _render_grouping_view_bar(df_c, "cb")
            st.dataframe(df_c, column_config=get_column_config(), width="stretch", hide_index=True)
        else:
            st.info(t("no_results"))


# ---------------------------------------------------------------------------
# Footer
# ---------------------------------------------------------------------------
st.divider()
st.caption(
    f"{t('footer_info')} | {CURRENCY} | "
    f"Mock: {'YES' if (st.session_state.lang == 'EN' and st.session_state.mock_mode) else ('TAK' if st.session_state.mock_mode else 'NO' if st.session_state.lang == 'EN' else 'NIE')} | "
    f"Cache: {cache_ttl}h | Limit: {safety.HARD_MAX_CALLS_PER_SEARCH}"
)

# ---------------------------------------------------------------------------
# Dedicated Price Watch — Saved Result Snapshots & Historical Delta Comparison
# ---------------------------------------------------------------------------
with st.expander(t("snap_expander_title"), expanded=False):
    is_en_pw = st.session_state.get("lang", "EN") == "EN"
    pw_flash = st.session_state.pop("pw_panel_flash", None)
    if pw_flash:
        st.success(pw_flash)

    conn_pw = db.get_connection()
    try:
        all_snaps = db.list_result_snapshots(conn_pw)
    finally:
        conn_pw.close()

    if not all_snaps:
        st.caption(
            "No saved snapshots yet. Run any search and click 'Save Snapshot (Price Watch)' above the results table to record a clean baseline decoupled from the working cache."
            if is_en_pw
            else "Brak zapisanych snapshotów. Wykonaj wyszukiwanie i kliknij 'Zapisz Snapshot (Price Watch)' nad tabelą wyników, aby zapisać bazę cenową niezależną od roboczego cache'u."
        )
    else:
        snap_summary = [
            {
                "ID": s["id"],
                "Name": s["name"],
                "Tab": s["tab_source"],
                "From": s["origins"],
                "To": s["dests"],
                "Dep": f"{s['dep_from']}..{s['dep_to']}" if s.get("dep_from") else "",
                "Offers": s["row_count"],
                "Min EUR": round(float(s["min_price"]), 2) if s.get("min_price") is not None else None,
                "Saved (UTC)": str(s.get("created_at") or "")[:19].replace("T", " "),
            }
            for s in all_snaps
        ]
        st.dataframe(
            pd.DataFrame(snap_summary),
            width="stretch",
            hide_index=True,
            column_config={"Min EUR": st.column_config.NumberColumn("Min EUR", format="%.2f €")},
        )

        snap_by_id = {s["id"]: s for s in all_snaps}
        snap_ids = [s["id"] for s in all_snaps]
        if st.session_state.get("pw_view_snap_id") not in snap_ids:
            st.session_state["pw_view_snap_id"] = snap_ids[0]
        base_opts = [0] + snap_ids
        if st.session_state.get("pw_base_snap_id") not in base_opts:
            st.session_state["pw_base_snap_id"] = snap_ids[1] if len(snap_ids) > 1 else 0

        pw_c1, pw_c2, pw_c3 = st.columns([3, 3, 1.5])
        with pw_c1:
            view_sid = st.selectbox(
                "Snapshot to inspect (newer)" if is_en_pw else "Snapshot do podglądu (nowszy)",
                options=snap_ids,
                format_func=lambda sid: f"#{sid} {snap_by_id[sid]['name']} ({snap_by_id[sid]['row_count']} offers)",
                key="pw_view_snap_id",
            )
        with pw_c2:
            base_sid = st.selectbox(
                "Compare against baseline (older)" if is_en_pw else "Porównaj względem bazy (starszy)",
                options=base_opts,
                format_func=lambda sid: (
                    t("snap_none_opt")
                    if sid == 0
                    else f"#{sid} {snap_by_id[sid]['name']} ({str(snap_by_id[sid]['created_at'])[:16].replace('T', ' ')})"
                ),
                key="pw_base_snap_id",
            )
        with pw_c3:
            st.write("")
            if st.button(
                "Delete Snapshot" if is_en_pw else "Usuń Snapshot",
                key="pw_del_snap_btn",
                width="stretch",
            ):
                conn_del_pw = db.get_connection()
                try:
                    db.delete_result_snapshot(conn_del_pw, view_sid)
                finally:
                    conn_del_pw.close()
                st.session_state["pw_panel_flash"] = (
                    f"Deleted snapshot #{view_sid}."
                    if is_en_pw
                    else f"Usunięto snapshot #{view_sid}."
                )
                st.rerun()

        conn_items = db.get_connection()
        try:
            cur_items = db.get_snapshot_items(conn_items, view_sid)
            base_items_pw = db.get_snapshot_items(conn_items, base_sid) if (base_sid and base_sid != view_sid) else []
        finally:
            conn_items.close()

        if base_items_pw:
            cmp_rows = db.compare_with_snapshot(
                cur_items, base_items_pw, lang=st.session_state.get("lang", "EN")
            )
            n_cheaper = sum(1 for r in cmp_rows if isinstance(r.get("Delta EUR"), (int, float)) and r["Delta EUR"] < -0.005)
            n_higher = sum(1 for r in cmp_rows if isinstance(r.get("Delta EUR"), (int, float)) and r["Delta EUR"] > 0.005)
            n_same = sum(1 for r in cmp_rows if isinstance(r.get("Delta EUR"), (int, float)) and abs(r["Delta EUR"]) <= 0.005)
            n_new = sum(1 for r in cmp_rows if r.get("Delta EUR") is None)
            st.caption(
                f"Delta summary (#{view_sid} vs #{base_sid}): **{n_cheaper} cheaper** | **{n_higher} more expensive** | **{n_same} unchanged** | **{n_new} NEW**"
                if is_en_pw
                else f"Podsumowanie zmian (#{view_sid} vs #{base_sid}): **{n_cheaper} taniej** | **{n_higher} drożej** | **{n_same} bez zmian** | **{n_new} NOWYCH**"
            )
            df_pw = pd.DataFrame(cmp_rows)
        else:
            clean_cur = [{k: v for k, v in r.items() if not str(k).startswith("_")} for r in cur_items]
            df_pw = pd.DataFrame(clean_cur)

        if not df_pw.empty:
            for ncol in ("Total EUR", "Prev EUR", "Delta EUR", "Out EUR", "Ret EUR"):
                if ncol in df_pw.columns:
                    df_pw[ncol] = pd.to_numeric(df_pw[ncol], errors="coerce")
            st.dataframe(df_pw, column_config=get_column_config(), width="stretch", hide_index=True)


# ---------------------------------------------------------------------------
# Full SQLite Cache Viewer + Interactive SQL Console
# ---------------------------------------------------------------------------
with st.expander(t("sql_expander_title"), expanded=False):
    st.caption(t("sql_caption"))

    preset_queries = {
        t("preset_all_live"): (
            "SELECT id, provider, direction, orig_airport, dest_airport, flight_date, "
            "departure_time, arrival_time, airline, flight_no, price_eur, stops, duration_min, raw_json "
            "FROM flights WHERE is_mock = 0 ORDER BY price_eur ASC LIMIT 500"
        ),
        t("preset_direct_100"): (
            "SELECT provider, direction, orig_airport, dest_airport, flight_date, "
            "departure_time, arrival_time, airline, flight_no, price_eur, stops, duration_min, raw_json "
            "FROM flights WHERE is_mock = 0 AND stops = 0 AND price_eur <= 100 "
            "ORDER BY price_eur ASC LIMIT 500"
        ),
        t("preset_oneway_matcher"): (
            "SELECT ROUND(o.price_eur + r.price_eur, 0) AS total_eur, "
            "o.orig_airport || '→' || o.dest_airport AS outbound, "
            "o.flight_date AS out_date, o.departure_time AS out_time, o.airline AS out_airline, "
            "r.orig_airport || '→' || r.dest_airport AS inbound, "
            "r.flight_date AS ret_date, r.departure_time AS ret_time, r.airline AS ret_airline, "
            "CAST(julianday(r.flight_date) - julianday(o.flight_date) AS INTEGER) AS nights, "
            "o.price_eur AS out_eur, r.price_eur AS ret_eur "
            "FROM flights o JOIN flights r ON o.dest_metro_group = r.orig_metro_group "
            "AND o.orig_metro_group = r.dest_metro_group "
            "WHERE o.direction = 'outbound' AND r.direction = 'inbound' "
            "AND o.is_mock = r.is_mock "
            "AND julianday(r.flight_date) - julianday(o.flight_date) BETWEEN 2 AND 14 "
            "ORDER BY total_eur ASC LIMIT 300"
        ),
        t("preset_combined_union"): (
            "SELECT ROUND(price_eur, 2) AS total_eur, "
            "orig_airport || '->' || dest_airport AS outbound, "
            "flight_date AS out_date, departure_time AS out_time, airline AS out_airline, "
            "CASE WHEN json_valid(raw_json) THEN COALESCE(json_extract(raw_json, '$.return_orig_airport'), json_extract(raw_json, '$.return_orig'), dest_airport) ELSE dest_airport END || '->' || "
            "CASE WHEN json_valid(raw_json) THEN COALESCE(json_extract(raw_json, '$.return_dest_airport'), json_extract(raw_json, '$.return_dest'), orig_airport) ELSE orig_airport END AS inbound, "
            "CASE WHEN json_valid(raw_json) THEN COALESCE(json_extract(raw_json, '$.return_date'), '') ELSE '' END AS ret_date, "
            "CASE WHEN json_valid(raw_json) THEN COALESCE(json_extract(raw_json, '$.return_dep_time'), '') ELSE '' END AS ret_time, "
            "CASE WHEN json_valid(raw_json) THEN COALESCE(json_extract(raw_json, '$.return_airline'), '') ELSE '' END AS ret_airline, "
            "CASE WHEN json_valid(raw_json) THEN CAST(json_extract(raw_json, '$.nights') AS INTEGER) ELSE NULL END AS nights, "
            "provider || ' [RT]' AS source "
            "FROM flights WHERE is_mock = 0 AND direction = 'roundtrip' "
            "UNION ALL "
            "SELECT ROUND(o.price_eur + r.price_eur, 2) AS total_eur, "
            "o.orig_airport || '->' || o.dest_airport AS outbound, "
            "o.flight_date AS out_date, o.departure_time AS out_time, o.airline AS out_airline, "
            "r.orig_airport || '->' || r.dest_airport AS inbound, "
            "r.flight_date AS ret_date, r.departure_time AS ret_time, r.airline AS ret_airline, "
            "CAST(ROUND(julianday(r.flight_date) - julianday(o.flight_date)) AS INTEGER) AS nights, "
            "o.provider || ' [Matcher]' AS source "
            "FROM flights o JOIN flights r ON o.dest_metro_group = r.orig_metro_group "
            "AND o.orig_metro_group = r.dest_metro_group "
            "WHERE o.direction = 'outbound' AND r.direction = 'inbound' "
            "AND o.is_mock = 0 AND r.is_mock = 0 "
            "AND julianday(r.flight_date) - julianday(o.flight_date) BETWEEN 2 AND 14 "
            "ORDER BY total_eur ASC LIMIT 400"
        ),
        t("preset_price_stats"): (
            "SELECT orig_airport, dest_airport, direction, provider, COUNT(*) AS offers, "
            "ROUND(MIN(price_eur), 0) AS min_eur, ROUND(AVG(price_eur), 0) AS avg_eur, "
            "ROUND(MAX(price_eur), 0) AS max_eur "
            "FROM flights WHERE is_mock = 0 "
            "GROUP BY orig_airport, dest_airport, direction, provider ORDER BY min_eur ASC"
        ),
        t("preset_price_history"): (
            "SELECT orig_airport, dest_airport, direction, flight_date, return_date, "
            "COUNT(*) AS snapshots, "
            "ROUND(MIN(price_eur), 2) AS min_eur, "
            "ROUND(MAX(price_eur), 2) AS max_eur, "
            "ROUND(MAX(price_eur) - MIN(price_eur), 2) AS spread_eur, "
            "MAX(fetched_at) AS last_seen "
            "FROM price_history "
            "GROUP BY orig_airport, dest_airport, direction, flight_date, return_date "
            "ORDER BY spread_eur DESC, last_seen DESC "
            "LIMIT 300"
        ),
        t("preset_query_history"): (
            "SELECT query_hash, provider, result_count, fetched_at, is_mock, params_json "
            "FROM query_cache ORDER BY fetched_at DESC LIMIT 300"
        ),
        t("preset_saved_searches"): (
            "SELECT id, CASE WHEN is_favorite = 1 THEN '★ FAV' ELSE 'HIST' END AS type, "
            "tab_target, name, last_used_at, created_at, params_json "
            "FROM saved_searches ORDER BY is_favorite DESC, last_used_at DESC"
        ),
        t("preset_all_records"): (
            "SELECT id, provider, direction, orig_airport, dest_airport, flight_date, "
            "departure_time, airline, flight_no, price_eur, stops, duration_min, is_mock, raw_json "
            "FROM flights ORDER BY price_eur ASC LIMIT 500"
        ),
        t("preset_snapshots"): (
            "SELECT s.id AS snap_id, s.name AS snapshot_name, s.created_at, "
            "i.total_eur, i.outbound, i.out_date, i.out_airline, "
            "i.return_leg, i.ret_date, i.ret_airline, i.nights, i.stops, i.duration, i.source "
            "FROM snapshot_items i JOIN saved_snapshots s ON s.id = i.snapshot_id "
            "ORDER BY s.created_at DESC, i.total_eur ASC LIMIT 500"
        ),
    }

    default_sql_query = list(preset_queries.values())[0]
    if "custom_sql_query" not in st.session_state:
        st.session_state.custom_sql_query = default_sql_query
    if "sql_editor_area" not in st.session_state:
        st.session_state.sql_editor_area = st.session_state.custom_sql_query

    p_cols = st.columns(3)
    for idx, (label, q_str) in enumerate(preset_queries.items()):
        with p_cols[idx % 3]:
            if st.button(label, key=f"sql_preset_btn_{idx}", width="stretch"):
                st.session_state.custom_sql_query = q_str
                st.session_state.sql_editor_area = q_str

    sql_input = st.text_area(
        t("sql_editor_label"),
        height=110,
        key="sql_editor_area",
    )

    clean_sql = sql_input.strip()
    stripped_comments = re.sub(r"^\s*(?:--[^\n]*\n|/\*[\s\S]*?\*/\s*)+", "", clean_sql).strip()
    first_word = stripped_comments.split()[0].upper() if stripped_comments else ""

    if first_word not in ("SELECT", "WITH", "PRAGMA"):
        st.error(
            "Dozwolone są wyłącznie zapytania odczytujące (SELECT, WITH, PRAGMA)."
            if st.session_state.lang == "PL"
            else "Only read queries (SELECT, WITH, PRAGMA) are allowed."
        )
    else:
        conn_sql = db.get_connection()
        conn_sql.execute("PRAGMA query_only = ON")
        try:
            df_sql = pd.read_sql_query(clean_sql, conn_sql)

            # Fast single-pass raw_json unpacking ONLY when return_date is actually present
            if "raw_json" in df_sql.columns:
                ret_dates_l: list[str] = []
                ret_airlines_l: list[str] = []
                nights_l: list[float | None] = []
                has_any_ret = False
                for raw_val in df_sql["raw_json"]:
                    rd_v, ra_v, n_v = "", "", None
                    if raw_val and isinstance(raw_val, str) and "return_date" in raw_val:
                        try:
                            d_obj = json.loads(raw_val)
                            if isinstance(d_obj, dict):
                                rd_v = str(d_obj.get("return_date") or "").strip()
                                ra_v = str(d_obj.get("return_airline") or "")
                                raw_n = d_obj.get("nights")
                                if raw_n not in (None, "", "?"):
                                    n_v = float(raw_n)
                                if rd_v:
                                    has_any_ret = True
                        except Exception:
                            pass
                    ret_dates_l.append(rd_v)
                    ret_airlines_l.append(ra_v)
                    nights_l.append(n_v)
                if has_any_ret:
                    df_sql["return_date"] = ret_dates_l
                    df_sql["return_airline"] = ret_airlines_l
                    df_sql["nights"] = pd.to_numeric(nights_l, errors="coerce")
                df_sql = df_sql.drop(columns=["raw_json"])
            elif "nights" in df_sql.columns:
                df_sql["nights"] = pd.to_numeric(df_sql["nights"], errors="coerce")

            if "booking_url" in df_sql.columns:
                df_sql = df_sql.drop(columns=["booking_url"])

            df_sql = _apply_column_value_extractor(df_sql, "sql_console")

            st.caption(f"{t('sql_rows_displayed')} **{len(df_sql)}**")
            st.dataframe(
                df_sql,
                width="stretch",
                hide_index=True,
                column_config={
                    "price_eur": st.column_config.NumberColumn("Price EUR", format="%.2f €"),
                    "total_eur": st.column_config.NumberColumn("Total EUR", format="%.2f €"),
                    "out_eur": st.column_config.NumberColumn("Out EUR", format="%.2f €"),
                    "ret_eur": st.column_config.NumberColumn("Ret EUR", format="%.2f €"),
                    "min_eur": st.column_config.NumberColumn("Min EUR", format="%.2f €"),
                    "avg_eur": st.column_config.NumberColumn("Avg EUR", format="%.2f €"),
                    "max_eur": st.column_config.NumberColumn("Max EUR", format="%.2f €"),
                    "spread_eur": st.column_config.NumberColumn("Spread EUR", format="%.2f €"),
                    "snapshots": st.column_config.NumberColumn("Snapshots", format="%d"),
                    "offers": st.column_config.NumberColumn("Offers", format="%d"),
                    "nights": st.column_config.NumberColumn("Nights", format="%d"),
                    "stops": st.column_config.NumberColumn("Stops", format="%d"),
                    "duration_min": st.column_config.NumberColumn("Duration (min)", format="%d"),
                },
            )
        except Exception as e:
            st.error(f"SQL Error: {e}" if st.session_state.lang == "EN" else f"Błąd składni SQL: {e}")
        finally:
            conn_sql.close()
