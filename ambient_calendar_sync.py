#!/usr/bin/env python3
"""
Ambient Weather -> Climate Calendar sync

Pulls your station's 5-minute readings from the Ambient Weather API (or from
CSV files you exported at ambientweather.net), rolls them up into one row per
Hawaii-time day, and writes station_daily.csv. Drop that file onto the
climate calendar dashboard to add it to your long-term record.

Setup (once):
  1. ambientweather.net -> Account -> API Keys: create an API Key and an
     Application Key.
  2. Set them as environment variables (keep them out of the script):
       macOS/Linux:  export AMBIENT_API_KEY=...   export AMBIENT_APP_KEY=...
       Windows:      setx AMBIENT_API_KEY ...     setx AMBIENT_APP_KEY ...

Use:
  python3 ambient_calendar_sync.py                 # catch up since last run (or last 30 days)
  python3 ambient_calendar_sync.py --days 365      # backfill up to a year (slow: ~1 request/sec/day)
  python3 ambient_calendar_sync.py --import-csv export1.csv export2.csv   # older history from exports

Needs Python 3.9+ and nothing else.
"""
import argparse, csv, json, os, sys, time, urllib.parse, urllib.request
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

HST = ZoneInfo("Pacific/Honolulu")
API = "https://api.ambientweather.net/v1/devices"
OUT_COLS = ["date", "rain_in", "temp_hi_f", "temp_lo_f", "temp_avg_f", "dewpoint_avg_f",
            "humidity_avg", "solar_avg_wm2", "solar_peak_wm2", "solar_mj_m2", "uv_max",
            "wind_avg_mph", "gust_max_mph", "readings"]


# ---------- API ----------
def get_json(url, tries=4):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "climate-calendar-sync/1.0"})
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            if e.code == 429 and i < tries - 1:   # rate limited: back off
                time.sleep(2 * (i + 1)); continue
            if e.code in (401, 403):
                sys.exit("Ambient rejected the keys (HTTP %d). Check AMBIENT_API_KEY and AMBIENT_APP_KEY." % e.code)
            raise
    raise RuntimeError("Ambient API kept rate-limiting; try again in a minute.")


def fetch_api(api_key, app_key, start_utc, mac=None):
    keys = {"apiKey": api_key, "applicationKey": app_key}
    if not mac:
        devices = get_json(API + "?" + urllib.parse.urlencode(keys))
        if not devices:
            sys.exit("No stations found on this Ambient account.")
        mac = devices[0]["macAddress"]
        print(f"Station: {devices[0].get('info', {}).get('name', mac)}")
        time.sleep(1.1)
    records, end = [], None
    while True:
        q = dict(keys, limit=288)
        if end is not None:
            q["endDate"] = end
        batch = get_json(f"{API}/{urllib.parse.quote(mac)}?" + urllib.parse.urlencode(q))
        if not batch:
            break
        records.extend(batch)
        oldest = min(r["dateutc"] for r in batch)
        print(f"  ...back to {datetime.fromtimestamp(oldest/1000, HST):%Y-%m-%d %H:%M} HST ({len(records)} readings)")
        if oldest <= start_utc.timestamp() * 1000:
            break
        end = oldest - 1
        time.sleep(1.1)   # Ambient allows 1 request/second per API key
    return [norm_api(r) for r in records if r.get("dateutc")]


def norm_api(r):
    return {
        "t": datetime.fromtimestamp(r["dateutc"] / 1000, timezone.utc),
        "temp": r.get("tempf"), "dew": r.get("dewPoint"), "hum": r.get("humidity"),
        "solar": r.get("solarradiation"), "uv": r.get("uv"),
        "wind": r.get("windspeedmph"), "gust": r.get("windgustmph"),
        "dailyrain": r.get("dailyrainin"),
    }


# ---------- Ambient CSV exports ----------
def num(v):
    try:
        return float(str(v).strip())
    except (TypeError, ValueError):
        return None


def find_col(headers, *needles, avoid=()):
    for h in headers:
        hl = h.lower()
        if all(n in hl for n in needles) and not any(a in hl for a in avoid):
            return h
    return None


def parse_time(s):
    s = (s or "").strip()
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=HST)
    except ValueError:
        pass
    for fmt in ("%Y/%m/%d %H:%M", "%Y/%m/%d %H:%M:%S", "%m/%d/%Y %H:%M", "%m/%d/%Y %I:%M %p", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=HST)
        except ValueError:
            continue
    return None


def read_export(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        return []
    h = list(rows[0].keys())
    c = {
        "time": find_col(h, "date", avoid=("simple",)) or find_col(h, "date") or find_col(h, "time"),
        "temp": find_col(h, "outdoor", "temp") or find_col(h, "temp", avoid=("indoor", "feels", "dew")),
        "dew": find_col(h, "dew"),
        "hum": find_col(h, "humidity", avoid=("indoor",)),
        "solar": find_col(h, "solar"),
        "uv": find_col(h, "uv"),
        "wind": find_col(h, "wind", "speed", avoid=("avg", "max")) or find_col(h, "wind", "speed"),
        "gust": find_col(h, "gust", avoid=("max", "dir")) or find_col(h, "gust"),
        "dailyrain": find_col(h, "daily", "rain"),
    }
    if not c["time"]:
        print(f"  skipped {path}: no date column found"); return []
    out = []
    for r in rows:
        t = parse_time(r.get(c["time"]))
        if not t:
            continue
        out.append({"t": t.astimezone(timezone.utc), **{k: num(r.get(col)) if col else None
                                                         for k, col in c.items() if k != "time"}})
    print(f"  {path}: {len(out)} readings (columns matched: {', '.join(k for k, v in c.items() if v)})")
    return out


# ---------- Daily roll-up (Hawaii time) ----------
def mean(xs):
    xs = [x for x in xs if x is not None]
    return round(sum(xs) / len(xs), 2) if xs else ""


def mx(xs, nd=2):
    xs = [x for x in xs if x is not None]
    return round(max(xs), nd) if xs else ""


def mn(xs):
    xs = [x for x in xs if x is not None]
    return round(min(xs), 2) if xs else ""


def roll_up(readings):
    days = defaultdict(list)
    for r in readings:
        days[r["t"].astimezone(HST).date().isoformat()].append(r)
    out = {}
    for d, rs in days.items():
        rs.sort(key=lambda r: r["t"])
        # Solar energy: integrate W/m^2 over each reading's interval (capped at 15 min for gaps)
        joules = 0.0
        for a, b in zip(rs, rs[1:]):
            if a["solar"] is not None:
                joules += a["solar"] * min((b["t"] - a["t"]).total_seconds(), 900)
        out[d] = {
            "date": d,
            "rain_in": mx([r["dailyrain"] for r in rs]),   # station's daily total resets at local midnight
            "temp_hi_f": mx([r["temp"] for r in rs]), "temp_lo_f": mn([r["temp"] for r in rs]),
            "temp_avg_f": mean([r["temp"] for r in rs]), "dewpoint_avg_f": mean([r["dew"] for r in rs]),
            "humidity_avg": mean([r["hum"] for r in rs]),
            "solar_avg_wm2": mean([r["solar"] for r in rs]), "solar_peak_wm2": mx([r["solar"] for r in rs], 0),
            "solar_mj_m2": round(joules / 1e6, 2) if any(r["solar"] is not None for r in rs) else "",
            "uv_max": mx([r["uv"] for r in rs], 0),
            "wind_avg_mph": mean([r["wind"] for r in rs]), "gust_max_mph": mx([r["gust"] for r in rs]),
            "readings": len(rs),
        }
    return out


def load_existing(path):
    if not os.path.exists(path):
        return {}
    with open(path, newline="") as f:
        return {r["date"]: r for r in csv.DictReader(f)}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--days", type=int, help="how many days back to pull from the API")
    ap.add_argument("--mac", help="station MAC address, if your account has more than one")
    ap.add_argument("--import-csv", nargs="+", metavar="FILE", help="Ambient export CSVs to add (no API call)")
    ap.add_argument("--out", default="station_daily.csv")
    a = ap.parse_args()

    existing = load_existing(a.out)
    if a.import_csv:
        readings = [r for p in a.import_csv for r in read_export(p)]
    else:
        api_key, app_key = os.environ.get("AMBIENT_API_KEY"), os.environ.get("AMBIENT_APP_KEY")
        if not (api_key and app_key):
            sys.exit("Set AMBIENT_API_KEY and AMBIENT_APP_KEY first (see the top of this file).")
        if a.days:
            start = datetime.now(HST) - timedelta(days=a.days)
        elif existing:   # catch up from the last full day already saved
            start = datetime.fromisoformat(max(existing)).replace(tzinfo=HST)
        else:
            start = datetime.now(HST) - timedelta(days=30)
        start = start.replace(hour=0, minute=0, second=0, microsecond=0)
        print(f"Pulling from {start:%Y-%m-%d} HST ...")
        readings = [r for r in fetch_api(api_key, app_key, start, a.mac) if r["t"] >= start]

    new = roll_up(readings)
    existing.update(new)   # newer pulls replace partial days
    with open(a.out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=OUT_COLS, extrasaction="ignore")
        w.writeheader()
        for d in sorted(existing):
            w.writerow(existing[d])
    print(f"Done: {len(new)} days updated, {len(existing)} days in {a.out}. "
          f"Drop it onto the climate calendar to add them.")


if __name__ == "__main__":
    main()
