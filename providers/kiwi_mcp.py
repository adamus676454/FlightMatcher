"""
providers/kiwi_mcp.py – FlightMatcher Kiwi MCP Streamable HTTP (JSON-RPC 2.0) client.

Protocol: MCP Streamable HTTP over https://mcp.kiwi.com
Tool: search-flight
Dates: dd/mm/yyyy format
Response: SSE (text/event-stream) with JSON-RPC result in data: lines
"""

from __future__ import annotations

import json
import re
from datetime import datetime

import requests as _requests

from config import get_metro_group, normalize_iata_code

KIWI_MCP_URL = "https://mcp.kiwi.com"


def _parse_duration_field(val) -> int | None:
    """Convert numeric seconds/minutes or '2h 15m' strings into positive minutes."""
    if val is None:
        return None
    if isinstance(val, (int, float)):
        if val <= 0:
            return None
        # Kiwi conventions: *Seconds fields or large integers (> 900) are seconds
        if val >= 900:
            return max(1, int(round(val / 60.0)))
        return int(round(val))
    if isinstance(val, str):
        s = val.strip().lower()
        if not s:
            return None
        if s.isdigit():
            num = int(s)
            return max(1, int(round(num / 60.0))) if num >= 900 else (num if num > 0 else None)
        hm = re.search(r"(?:(\d+)\s*h)?\s*(?:(\d+)\s*m)?", s)
        if hm and (hm.group(1) or hm.group(2)):
            mins = int(hm.group(1) or 0) * 60 + int(hm.group(2) or 0)
            return mins if mins > 0 else None
    return None


def _extract_kiwi_leg_duration_min(leg: dict, segs: list[dict]) -> int | None:
    """Extract leg duration in minutes from explicit fields, segment sums, or ISO timestamps."""
    for sec_key in ("durationInSeconds", "durationSeconds", "totalDurationSeconds"):
        raw_s = leg.get(sec_key)
        if isinstance(raw_s, (int, float)) and raw_s > 0:
            return max(1, int(round(raw_s / 60.0)))

    for min_key in ("durationMinutes", "duration_min"):
        raw_m = leg.get(min_key)
        if isinstance(raw_m, (int, float)) and raw_m > 0:
            return int(round(raw_m))

    if "duration" in leg:
        parsed_d = _parse_duration_field(leg.get("duration"))
        if parsed_d:
            return parsed_d

    # Segment-level durations if all segments expose them
    if segs:
        seg_mins = []
        for s in segs:
            sm = None
            for k in ("durationInSeconds", "durationSeconds"):
                if isinstance(s.get(k), (int, float)) and s[k] > 0:
                    sm = max(1, int(round(s[k] / 60.0)))
                    break
            if sm is None and "duration" in s:
                sm = _parse_duration_field(s.get("duration"))
            if sm:
                seg_mins.append(sm)
        if seg_mins and len(seg_mins) == len(segs) == 1:
            return seg_mins[0]

    # Compute from ISO timestamps (departureTimeUTC/arrivalTimeUTC preferred, else local ISO)
    dep_s = str(leg.get("departureTimeUTC") or leg.get("departureTime") or "").strip()
    arr_s = str(leg.get("arrivalTimeUTC") or leg.get("arrivalTime") or "").strip()
    if dep_s and arr_s:
        try:
            dt_dep = datetime.fromisoformat(dep_s.replace("Z", "+00:00"))
            dt_arr = datetime.fromisoformat(arr_s.replace("Z", "+00:00"))
            diff_m = int(round((dt_arr - dt_dep).total_seconds() / 60.0))
            if 15 <= diff_m <= 2880:
                return diff_m
        except ValueError:
            pass

    return None


class KiwiMCPClient:
    """Stateful MCP client that handles initialize + tools/call lifecycle."""

    def __init__(self):
        self._session = _requests.Session()
        self._session.headers.update({
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        })
        self._initialized = False
        self._request_id = 0

    def _next_id(self) -> int:
        self._request_id += 1
        return self._request_id

    def _post(self, payload: dict, timeout: int = 20) -> dict | None:
        """Send a JSON-RPC request. Returns parsed result or None.

        Handles both JSON and SSE responses.
        Raises on HTTP error (no retries).
        """
        resp = self._session.post(KIWI_MCP_URL, json=payload, timeout=timeout)
        resp.raise_for_status()

        sid = resp.headers.get("Mcp-Session-Id") or resp.headers.get("mcp-session-id")
        if sid:
            self._session.headers["Mcp-Session-Id"] = sid

        ct = resp.headers.get("Content-Type", "")

        if "text/event-stream" in ct:
            last_msg = None
            req_id = payload.get("id")
            for line in resp.text.splitlines():
                if line.startswith("data: "):
                    try:
                        msg = json.loads(line[6:])
                        last_msg = msg
                        if req_id is not None and msg.get("id") == req_id:
                            return msg
                    except (json.JSONDecodeError, ValueError):
                        continue
            return last_msg
        else:
            parsed = resp.json()
            return parsed if isinstance(parsed, dict) else {}

    def initialize(self):
        """Perform MCP initialize handshake (idempotent)."""
        if self._initialized:
            return

        self._post({
            "jsonrpc": "2.0",
            "id": self._next_id(),
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "flightmatcher", "version": "1.0.0"},
            },
        })

        try:
            self._session.post(
                KIWI_MCP_URL,
                json={"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
                timeout=10,
            )
        except Exception:
            pass

        self._initialized = True

    def search_flight(
        self,
        fly_from: str,
        fly_to: str,
        departure_date: str,
        departure_date_to: str | None = None,
        return_date: str | None = None,
        return_date_to: str | None = None,
        departure_flex_days: int = 3,
        return_flex_days: int = 3,
        nights_in_dst_from: int | None = None,
        nights_in_dst_to: int | None = None,
        adults: int = 1,
        currency: str = "EUR",
        max_sector_stopovers: int | None = None,
    ) -> dict:
        """Call search-flight tool and return raw parsed result."""
        self.initialize()

        def _to_kiwi_date(iso_date: str) -> str:
            dt = datetime.strptime(iso_date, "%Y-%m-%d")
            return dt.strftime("%d/%m/%Y")

        args: dict = {
            "flyFrom": fly_from,
            "flyTo": fly_to,
            "departureDate": _to_kiwi_date(departure_date),
            "currency": currency,
            "adults": adults,
            "locale": "en",
        }

        if departure_date_to:
            args["departureDateTo"] = _to_kiwi_date(departure_date_to)
            args["departureDateFlexDays"] = 0
        else:
            args["departureDateFlexDays"] = departure_flex_days

        if return_date:
            args["returnDate"] = _to_kiwi_date(return_date)
            if return_date_to:
                args["returnDateTo"] = _to_kiwi_date(return_date_to)
                args["returnDateFlexDays"] = 0
            else:
                args["returnDateFlexDays"] = return_flex_days

        if nights_in_dst_from is not None:
            args["nights_in_dst_from"] = nights_in_dst_from
        if nights_in_dst_to is not None:
            args["nights_in_dst_to"] = nights_in_dst_to
        if max_sector_stopovers is not None:
            args["max_sector_stopovers"] = max_sector_stopovers

        payload = {
            "jsonrpc": "2.0",
            "id": self._next_id(),
            "method": "tools/call",
            "params": {
                "name": "search-flight",
                "arguments": args,
            },
        }

        result = self._post(payload, timeout=30)
        return result or {}


def parse_kiwi_response(raw: dict, fly_from: str, fly_to: str) -> list[dict]:
    """Parse Kiwi MCP JSON-RPC response into normalised flight dicts (including durations)."""
    if not isinstance(raw, dict):
        return []

    if "error" in raw:
        err = raw["error"]
        raise RuntimeError(f"Kiwi MCP JSON-RPC error: {err}")

    result = raw.get("result") or {}
    if not isinstance(result, dict):
        return []
    if result.get("isError") is True:
        err_text = ""
        for c in result.get("content") or []:
            if isinstance(c, dict) and c.get("type") == "text":
                err_text = c.get("text", "")
                break
        raise RuntimeError(f"Kiwi MCP server error: {err_text}")

    content = result.get("content") or []
    if not content:
        return []

    data = None
    for c in content:
        if isinstance(c, dict) and c.get("type") == "text":
            try:
                data = json.loads(c["text"])
            except (json.JSONDecodeError, KeyError, TypeError):
                continue
            break

    if not isinstance(data, dict):
        return []

    itineraries = data.get("itineraries") or []
    flights = []
    fallback_from = normalize_iata_code(fly_from)
    fallback_to = normalize_iata_code(fly_to)

    for it in itineraries:
        if not isinstance(it, dict):
            continue
        raw_price = it.get("price")
        if raw_price is None:
            continue
        try:
            price_val = float(raw_price)
        except (ValueError, TypeError):
            continue
        if price_val <= 0:
            continue

        ob = it.get("outbound")
        if not ob or not isinstance(ob, dict):
            continue
        ib = it.get("inbound") if isinstance(it.get("inbound"), dict) else None

        ob_segs = [s for s in (ob.get("segments") or []) if isinstance(s, dict)]
        ob_from = normalize_iata_code((ob_segs[0].get("from") if ob_segs else None) or fallback_from)
        ob_to = normalize_iata_code((ob_segs[-1].get("to") if ob_segs else None) or fallback_to)
        if not ob_from or not ob_to:
            continue
        ob_carrier = (ob_segs[0].get("carrierName") or "") if ob_segs else ""
        ob_flight_no = (ob_segs[0].get("flightNumber") or "") if ob_segs else ""
        ob_dep = str(ob.get("departureTime") or "")
        ob_arr = str(ob.get("arrivalTime") or "")
        raw_ob_stops = ob.get("stops")
        try:
            ob_stops = int(raw_ob_stops) if raw_ob_stops is not None else max(0, len(ob_segs) - 1)
        except (ValueError, TypeError):
            ob_stops = max(0, len(ob_segs) - 1)

        ob_dur_min = _extract_kiwi_leg_duration_min(ob, ob_segs)
        itin_total_dur: int | None = None
        if isinstance(it.get("totalDurationSeconds"), (int, float)) and it["totalDurationSeconds"] > 0:
            itin_total_dur = max(1, int(round(it["totalDurationSeconds"] / 60.0)))
        elif "duration" in it:
            itin_total_dur = _parse_duration_field(it.get("duration"))

        flight = {
            "provider": "kiwi_mcp",
            "direction": "roundtrip" if ib else "oneway",
            "orig_airport": ob_from,
            "dest_airport": ob_to,
            "orig_metro_group": get_metro_group(ob_from),
            "dest_metro_group": get_metro_group(ob_to),
            "price_eur": price_val,
            "price_formatted": it.get("priceFormatted") or "",
            "currency": data.get("currency") or "EUR",
            "stops": ob_stops,
            "outbound_duration_min": ob_dur_min,
            "booking_url": it.get("bookingUrl") or "",
            "outbound_date": ob_dep[:10] if len(ob_dep) >= 10 else "",
            "outbound_dep_time": ob_dep[11:16] if len(ob_dep) >= 16 else "",
            "outbound_arr_time": ob_arr[11:16] if len(ob_arr) >= 16 else "",
            "outbound_airline": str(ob_carrier).strip(),
            "outbound_flight_no": str(ob_flight_no).strip(),
            "is_mock": False,
        }

        if ib:
            ib_segs = [s for s in (ib.get("segments") or []) if isinstance(s, dict)]
            ib_from = normalize_iata_code((ib_segs[0].get("from") if ib_segs else None) or ob_to)
            ib_to = normalize_iata_code((ib_segs[-1].get("to") if ib_segs else None) or ob_from)
            ib_carrier = (ib_segs[0].get("carrierName") or "") if ib_segs else ""
            ib_flight_no = (ib_segs[0].get("flightNumber") or "") if ib_segs else ""
            ib_dep = str(ib.get("departureTime") or "")
            ib_arr = str(ib.get("arrivalTime") or "")
            raw_ib_stops = ib.get("stops")
            try:
                ib_stops = int(raw_ib_stops) if raw_ib_stops is not None else max(0, len(ib_segs) - 1)
            except (ValueError, TypeError):
                ib_stops = max(0, len(ib_segs) - 1)

            ib_dur_min = _extract_kiwi_leg_duration_min(ib, ib_segs)

            flight["return_orig_airport"] = ib_from
            flight["return_dest_airport"] = ib_to
            flight["return_date"] = ib_dep[:10] if len(ib_dep) >= 10 else ""
            flight["return_dep_time"] = ib_dep[11:16] if len(ib_dep) >= 16 else ""
            flight["return_arr_time"] = ib_arr[11:16] if len(ib_arr) >= 16 else ""
            flight["return_airline"] = str(ib_carrier).strip()
            flight["return_flight_no"] = str(ib_flight_no).strip()
            flight["return_stops"] = ib_stops
            flight["return_duration_min"] = ib_dur_min
            flight["duration_min"] = (
                (ob_dur_min + ib_dur_min)
                if (ob_dur_min is not None and ib_dur_min is not None)
                else (itin_total_dur or ob_dur_min or ib_dur_min)
            )

            if flight["outbound_date"] and flight["return_date"]:
                try:
                    d_out = datetime.strptime(flight["outbound_date"], "%Y-%m-%d")
                    d_ret = datetime.strptime(flight["return_date"], "%Y-%m-%d")
                    flight["nights"] = (d_ret - d_out).days
                except ValueError:
                    flight["nights"] = None
            else:
                flight["nights"] = None
        else:
            flight["nights"] = None
            flight["duration_min"] = ob_dur_min or itin_total_dur

        flights.append(flight)

    return flights


def count_kiwi_queries(
    origin_airports: list[str],
    dest_airports: list[str],
) -> int:
    """Calculate how many Kiwi MCP calls are needed (1 per distinct origin×dest pair)."""
    count = 0
    for o in origin_airports:
        for d in dest_airports:
            if o != d:
                count += 1
    return count
