"""FSDB market prices (FS DataBridge): the per-unit price of each collateral ISIN, for the portal's LAS forms.

A port of LAS's server/integrations/fsdb-rates.mjs (the rates part), without its cache: the portal keeps nothing outside SAP
(AGENTS.md), so every call reads FSDB. Settings are environment variables (backend/.env):
    FSDB_RATES_CODE       the FSDB rates key. Sent only in the request URL, never in an answer or the log. Unset -> 503
    FSDB_RATES_URL        the rates endpoint (default: the one LAS uses)
    FSDB_TIMEOUT_SECONDS  15
    FSDB_LOOKBACK_DAYS    7

Request:  GET <url>?symbol=all&interval=intraday|daily&from=D&to=D&code=<key>   (D an IST day)
Answer:   {"data": [{"symbol", "isin", "name", "exchange", "rates": [{"time" (UTC ISO), "timeIst", "price"}]}]}
          interval=daily: rates [{"date", "close", ...}], the close being that day's price, stamped 15:30 IST.
"""
import math
import os
from datetime import date, datetime, timedelta, timezone

import requests

DEFAULT_URL = "https://portfolio-tracker-ahfkhkhgeff2dbbr.centralindia-01.azurewebsites.net/api/rates"
IST = timezone(timedelta(hours=5, minutes=30))
CLOSE_IST, CLOSE_UTC = "15:30:00", "10:00:00Z"


class FsdbError(Exception):
    def __init__(self, message, status):
        super().__init__(message)
        self.status = status


def _settings():
    code = (os.getenv("FSDB_RATES_CODE") or "").strip()
    if not code:
        raise FsdbError("FSDB_RATES_CODE is empty in backend/.env, so FSDB prices are not set up.", 503)
    url = (os.getenv("FSDB_RATES_URL") or DEFAULT_URL).strip()
    timeout = float(os.getenv("FSDB_TIMEOUT_SECONDS") or 15)
    lookback = min(31, max(0, int(os.getenv("FSDB_LOOKBACK_DAYS") or 7)))
    return url, code, timeout, lookback


def _fetch_day(day, interval, url, code, timeout):
    """One IST day's answer: { ISIN: { symbol, name, ticks: [{price, time, timeIst}] } }. Every failure raises FsdbError."""
    params = {"symbol": "all", "interval": interval, "from": day, "to": day, "code": code}
    try:
        response = requests.get(url, params=params, headers={"Accept": "application/json"}, timeout=timeout)
    except requests.Timeout:
        raise FsdbError(f"FSDB did not answer within {timeout:g} s.", 504)
    except requests.RequestException as err:
        raise FsdbError(f"FSDB could not be reached: {type(err).__name__}.", 502)
    if not 200 <= response.status_code < 300:
        raise FsdbError(f"FSDB refused the request (HTTP {response.status_code}).", 502)
    try:
        body = response.json()
    except ValueError:
        raise FsdbError("FSDB answered with something other than JSON.", 502)
    data = body.get("data") if isinstance(body, dict) else None
    if not isinstance(data, list):
        raise FsdbError("FSDB answered in an unexpected shape (no data list).", 502)

    out = {}
    for entry in data:
        isin = str(entry.get("isin") or "").strip().upper() if isinstance(entry, dict) else ""
        if not isin:
            raise FsdbError("FSDB answered in an unexpected shape (an entry has no ISIN).", 502)
        rates = entry.get("rates") or []
        if not isinstance(rates, list):
            raise FsdbError(f"FSDB answered in an unexpected shape (rates of {isin}).", 502)
        if interval == "daily":
            ticks = []
            for r in rates:
                day_of = str((r or {}).get("date") or "")[:10] if isinstance(r, dict) else ""
                if day_of:
                    ticks.append({"price": r.get("close"), "time": f"{day_of}T{CLOSE_UTC}", "timeIst": f"{day_of} {CLOSE_IST}"})
        else:
            ticks = [t for t in rates if isinstance(t, dict)]
        out[isin] = {"symbol": str(entry.get("symbol") or ""), "name": str(entry.get("name") or ""), "ticks": ticks}
    return out


def _latest(ticks):
    """The latest valid tick (a finite price above zero and a readable time): { price (to the paisa), time, timeIst }, or None."""
    best = None
    for t in ticks:
        try:
            price = float(t.get("price"))
            at = datetime.fromisoformat(str(t.get("time")).replace("Z", "+00:00"))
        except (TypeError, ValueError, AttributeError):
            continue
        if not (math.isfinite(price) and price > 0):
            continue
        if best is None or at >= best[0]:
            best = (at, price, str(t.get("time")), str(t.get("timeIst") or ""))
    if best is None:
        return None
    return {"price": round(best[1], 2), "time": best[2], "timeIst": best[3]}


def fsdb_rates(isins, as_of=""):
    """The FSDB price of each ISIN, in the order asked: { rates: [{isin, symbol, name, price, time, timeIst, valuationDate, source}],
    unavailable: [{isin, error}] }. `as_of` (an IST day, YYYY-MM-DD) is the day priced when it is before today; a later day is today.
    A security with no valid tick today walks back one day at a time (up to the lookback). Raises FsdbError when FSDB cannot be read."""
    url, code, timeout, lookback = _settings()
    real_today = datetime.now(IST).date()
    today = real_today
    try:
        asked_day = date.fromisoformat(str(as_of or ""))
        if asked_day < real_today:
            today = asked_day
    except ValueError:
        pass

    asked = list(dict.fromkeys(i.strip().upper() for i in isins if i and i.strip()))
    found, missing = {}, {}
    still_open = list(asked)
    for back in range(lookback + 1):
        if not still_open:
            break
        day = today - timedelta(days=back)
        interval = "daily" if day < real_today else "intraday"
        data = _fetch_day(day.isoformat(), interval, url, code, timeout)
        next_open = []
        for isin in still_open:
            security = data.get(isin)
            if security is None:
                if back == 0:
                    missing[isin] = f"Valuation unavailable for {isin}: FSDB does not track this ISIN."
                else:
                    next_open.append(isin)
                continue
            tick = _latest(security["ticks"])
            if tick is None:
                next_open.append(isin)
                continue
            found[isin] = {"isin": isin, "symbol": security["symbol"], "name": security["name"], **tick,
                           "valuationDate": day.isoformat(), "source": "FSDB"}
        still_open = next_open

    window_from = (today - timedelta(days=lookback)).strftime("%d-%m-%Y")
    for isin in still_open:
        missing.setdefault(isin, f"Valuation unavailable for {isin}: FSDB has no valid price from {window_from} to {today:%d-%m-%Y}.")
    return {
        "rates": [found[i] for i in asked if i in found],
        "unavailable": [{"isin": i, "error": missing[i]} for i in asked if i in missing],
    }
