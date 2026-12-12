#!/usr/bin/env python3
"""
Kindle Paperwhite e-ink dashboard renderer.

Renders an 8-bit grayscale PNG sized exactly to the Paperwhite screen.
Run it on any always-on computer (Raspberry Pi, NAS, laptop) every 15-30 min;
the jailbroken Kindle downloads the PNG and draws it with `eips`.

Weather: Open-Meteo (free, no API key).
Calendar: any iCal/ICS URL (Google Calendar "secret address in iCal format").

Usage:
  pip install pillow requests icalendar recurring-ical-events
  python3 kindle_dash.py --out dash.png               # live data
  python3 kindle_dash.py --out dash.png --demo        # sample data, no network
  python3 kindle_dash.py --model pw2 ...              # older 758x1024 screens
"""
import argparse, datetime as dt, json, os, re

from PIL import Image, ImageDraw, ImageFont

# ---------------- settings you edit ----------------
# Each can also be set as an environment variable (GitHub Actions secrets use these).
LAT = float(os.environ.get("DASH_LAT") or 18.4655)      # San Juan, PR
LON = float(os.environ.get("DASH_LON") or -66.1057)
PLACE = os.environ.get("DASH_PLACE") or "San Juan"
UNITS = os.environ.get("DASH_UNITS") or "fahrenheit"    # or "celsius"
ICS_URLS = os.environ.get("ICS_URLS", "").split()     # space-separated private iCal links
QUOTES_FILE = os.environ.get("DASH_QUOTES") or "quotes.txt"  # optional, one quote per line
LUMA_REGION = os.environ.get("DASH_LUMA_REGION") or "San Juan"   # Arecibo, Bayamón, Caguas, Carolina, Mayagüez, Ponce, San Juan
# Tren Urbano: (label, station you board at, terminal you're heading to)
TRAINS = [("→ Sagrado", "Rio Piedras", "Sagrado"),      # boards at Río Piedras
          ("→ Bayamón", "Universidad", "Bayamon")]     # boards at Universidad
GTFS_URL = "https://docs.pr.gov/files/ATI/DATOS_ABIERTOS/GTFS/PRITA_GTFS.zip"   # ATI open data
# ---------------------------------------------------

SCREENS = {"pw3": (1072, 1448), "pw4": (1072, 1448), "pw5": (1236, 1648),
           "pw1": (758, 1024), "pw2": (758, 1024)}
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
FONT_B = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
FONT_L = "/usr/share/fonts/truetype/dejavu/DejaVuSans-ExtraLight.ttf"

WMO = {0: ("Despejado", "sun"), 1: ("Mayormente despejado", "sun"), 2: ("Parcialmente nublado", "partly"),
       3: ("Nublado", "cloud"), 45: ("Neblina", "cloud"), 48: ("Neblina", "cloud"),
       51: ("Llovizna", "rain"), 53: ("Llovizna", "rain"), 55: ("Llovizna", "rain"),
       61: ("Lluvia ligera", "rain"), 63: ("Lluvia", "rain"), 65: ("Lluvia fuerte", "rain"),
       80: ("Aguaceros", "rain"), 81: ("Aguaceros", "rain"), 82: ("Aguaceros fuertes", "rain"),
       95: ("Tormenta", "storm"), 96: ("Tormenta", "storm"), 99: ("Tormenta", "storm")}

DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
DIAS_CORTO = ["lun", "mar", "mié", "jue", "vie", "sáb", "dom"]
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
         "septiembre", "octubre", "noviembre", "diciembre"]


def hora(t, minutos=False):
    """1 pm / 1:30 pm"""
    h = t.hour % 12 or 12
    suf = "am" if t.hour < 12 else "pm"
    return f"{h}:{t.minute:02d} {suf}" if minutos else f"{h} {suf}"


def day_kind(code, prob, cloud):
    """The day's main condition: rain only if the chance is 30% or more, otherwise by clouds."""
    if prob is not None and prob >= 30:
        return "storm" if code in (95, 96, 99) else "rain"
    if cloud is not None:
        return "sun" if cloud < 30 else "partly" if cloud < 70 else "cloud"
    kind = WMO.get(code, ("", "cloud"))[1]
    return "partly" if kind in ("rain", "storm") else kind


def aqi_level(v):
    """0-5, the six US EPA categories."""
    for i, lim in enumerate([50, 100, 150, 200, 300]):
        if v <= lim:
            return i
    return 5


def air_icon(d, level, cx, cy, r, w):
    """Face that gets worse with the air: smile, neutral, frown, sad, mask, dark mask."""
    d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=0, width=w, fill=0 if level == 5 else 255)
    ink = 255 if level == 5 else 0
    ey, ex, er = cy - r * 0.25, r * 0.35, max(2, int(r * 0.11))
    for sx in (-1, 1):                                   # eyes
        d.ellipse([cx + sx * ex - er, ey - er, cx + sx * ex + er, ey + er], fill=ink)
    my, mw = cy + r * 0.35, r * 0.45
    if level == 0:
        d.arc([cx - mw, my - mw * 0.9, cx + mw, my + mw * 0.5], 20, 160, fill=ink, width=w)
    elif level == 1:
        d.line([cx - mw * 0.8, my, cx + mw * 0.8, my], fill=ink, width=w)
    elif level in (2, 3):
        depth = 0.35 if level == 2 else 0.7
        d.arc([cx - mw, my - mw * depth * 0.5, cx + mw, my + mw * depth * 1.6], 200, 340, fill=ink, width=w)
    else:                                                # mask over mouth and nose
        top, bot = cy + r * 0.02, cy + r * 0.72
        d.rounded_rectangle([cx - r * 0.62, top, cx + r * 0.62, bot], radius=r * 0.15,
                            outline=ink, width=w, fill=255 if level == 4 else 0)
        for k in (0.35, 0.55):                           # pleats
            yy = top + (bot - top) * k
            d.line([cx - r * 0.45, yy, cx + r * 0.45, yy], fill=0 if level == 4 else 255, width=max(1, w // 2))
        for sx in (-1, 1):                               # ear straps
            d.line([cx + sx * r * 0.62, top + r * 0.08, cx + sx * r * 0.95, cy - r * 0.1], fill=ink, width=w)


def train_icon(d, cx, cy, r, w):
    """Front view of a metro train on rails."""
    top, bot, half = cy - r, cy + r * 0.75, r * 0.72
    d.rounded_rectangle([cx - half, top, cx + half, bot], radius=r * 0.3, outline=0, width=w, fill=255)
    d.rounded_rectangle([cx - half * 0.72, top + r * 0.22, cx + half * 0.72, top + r * 0.85],
                        radius=r * 0.1, fill=0)                     # windshield
    ly = bot - r * 0.38
    for sx in (-1, 1):                                              # headlights
        d.ellipse([cx + sx * half * 0.55 - r * 0.11, ly - r * 0.11,
                   cx + sx * half * 0.55 + r * 0.11, ly + r * 0.11], fill=0)
        d.line([cx + sx * half * 0.6, bot, cx + sx * half * 1.05, cy + r * 1.15], fill=0, width=w)  # rails
    d.line([cx - half * 1.25, cy + r * 1.15, cx + half * 1.25, cy + r * 1.15], fill=0, width=w)


def aqi_gauge(d, v, cx, cy, r, ring, S):
    """Half-circle gauge: the six US EPA categories as equal sections, light to dark,
    threshold numbers outside, needle at the value, value + category below."""
    import math
    bounds = [(0, 50), (51, 100), (101, 150), (151, 200), (201, 300), (301, 500)]
    shades = [235, 200, 160, 115, 65, 20]
    box = [cx - r, cy - r, cx + r, cy + r]
    for i, sh in enumerate(shades):
        d.arc(box, 180 + 30 * i, 180 + 30 * (i + 1), fill=sh, width=ring)
    d.arc(box, 180, 360, fill=0, width=max(2, S(3)))                       # outer edge
    inner = [cx - r + ring, cy - r + ring, cx + r - ring, cy + r - ring]
    d.arc(inner, 180, 360, fill=0, width=max(2, S(3)))                     # inner edge
    tf = f(FONT_B, S(20))
    for i in range(7):                                                      # dividers + thresholds
        ang = math.radians(180 + 30 * i)
        x1, y1 = cx + (r - ring) * math.cos(ang), cy + (r - ring) * math.sin(ang)
        x2, y2 = cx + r * math.cos(ang), cy + r * math.sin(ang)
        d.line([x1, y1, x2, y2], fill=0, width=max(2, S(3)))
        if 0 < i < 6:
            lab = str(bounds[i - 1][1])
            lx, ly = cx + (r + S(20)) * math.cos(ang), cy + (r + S(20)) * math.sin(ang)
            d.text((lx - d.textlength(lab, font=tf) / 2, ly - S(12)), lab, font=tf, fill=0)
    if v is None:
        msg, mf = "sin datos", f(FONT_B, S(28))
        d.text((cx - d.textlength(msg, font=mf) / 2, cy - S(50)), msg, font=mf, fill=0)
        return
    lvl = aqi_level(v)
    lo, hi = bounds[lvl]
    frac = min(1, max(0, (v - lo) / (hi - lo)))
    ang = math.radians(180 + 30 * (lvl + frac))
    tip = (cx + (r - S(8)) * math.cos(ang), cy + (r - S(8)) * math.sin(ang))
    d.line([cx, cy, tip[0], tip[1]], fill=255, width=S(13))                # white edge
    d.line([cx, cy, tip[0], tip[1]], fill=0, width=S(7))                   # needle
    d.ellipse([cx - S(14), cy - S(14), cx + S(14), cy + S(14)], fill=0)
    nf = f(FONT_B, S(46))
    num = str(v)
    d.text((cx - d.textlength(num, font=nf) / 2, cy + S(16)), num, font=nf, fill=0)
    lab, lf = aqi_label(v), f(FONT_B, S(26))
    while d.textlength(lab, font=lf) > 2 * r + S(20) and lf.size > S(16):
        lf = f(FONT_B, lf.size - 1)
    d.text((cx - d.textlength(lab, font=lf) / 2, cy + S(70)), lab, font=lf, fill=0)


def aqi_label(v):
    """US EPA air-quality categories, in Spanish."""
    for lim, name in [(50, "Buena"), (100, "Moderada"), (150, "Dañina p/ sensibles"),
                      (200, "Dañina"), (300, "Muy dañina")]:
        if v <= lim:
            return name
    return "Peligrosa"


def dust_label(v):
    """Rough guide for surface Saharan dust (µg/m³); not an official scale."""
    if v < 20:
        return "poco"
    if v < 60:
        return "moderado"
    if v < 150:
        return "alto"
    return "muy alto"


def f(path, size):
    return ImageFont.truetype(path, size)


# ---------------- data ----------------
def demo_data(now):
    days = [(now + dt.timedelta(days=i)) for i in range(6)]
    return {
        "temp": 81, "feels": 86, "code": 2, "humidity": 74, "wind": 12,
        "hourly": [(now.replace(minute=0) + dt.timedelta(hours=h), t, p) for h, t, p in
                   zip(range(0, 12, 2), [81, 83, 84, 82, 79, 77], [10, 20, 60, 40, 10, 5])],
        "daily": [(d, hi, lo, day_kind(c, pr, cl), pr) for d, hi, lo, c, pr, cl in
                  zip(days, [84, 85, 83, 86, 84, 85], [74, 75, 74, 76, 75, 74],
                      [80, 80, 63, 0, 2, 95], [20, 40, 70, 10, 20, 35], [45, 60, 85, 15, 75, 70])],
        "events": [("9:00 am", "Dentista — Dra. Rivera"), ("12:30 pm", "Almuerzo con Ana"),
                   ("Mañana", "Recogido de basura"), ("dom", "Cena familiar")],
        "quote": "Poco a poco se anda lejos. — Refrán",
        "air": {"aqi": 62, "dust": 48.0},
        "trains": {TRAINS[0][0]: [now + dt.timedelta(minutes=m) for m in (4, 14, 24)],
                   TRAINS[1][0]: [now + dt.timedelta(minutes=m) for m in (9, 19, 29)]},
    }


def live_data(now):
    import requests
    w = requests.get("https://api.open-meteo.com/v1/forecast", timeout=20, params={
        "latitude": LAT, "longitude": LON, "temperature_unit": UNITS, "wind_speed_unit": "mph",
        "current": "temperature_2m,apparent_temperature,weather_code,relative_humidity_2m,wind_speed_10m",
        "hourly": "temperature_2m,precipitation_probability,cloud_cover",
        "daily": "temperature_2m_max,temperature_2m_min,weather_code,precipitation_probability_max",
        "timezone": "auto", "forecast_days": 6}).json()
    c = w["current"]
    hrs = [(dt.datetime.fromisoformat(t), round(tt), p) for t, tt, p in
           zip(w["hourly"]["time"], w["hourly"]["temperature_2m"],
               w["hourly"]["precipitation_probability"])]
    hrs = [h for h in hrs if h[0] >= now.replace(minute=0, second=0, microsecond=0)][:12:2]
    # daytime (6 am - 6 pm) average cloud cover per date
    clouds = {}
    for t, cc in zip(w["hourly"]["time"], w["hourly"]["cloud_cover"]):
        t = dt.datetime.fromisoformat(t)
        if 6 <= t.hour < 18 and cc is not None:
            clouds.setdefault(t.date(), []).append(cc)
    daily = []
    for d, hi, lo, code, prob in zip(w["daily"]["time"], w["daily"]["temperature_2m_max"],
                                     w["daily"]["temperature_2m_min"], w["daily"]["weather_code"],
                                     w["daily"]["precipitation_probability_max"]):
        d = dt.datetime.fromisoformat(d)
        cl = clouds.get(d.date())
        cloud = sum(cl) / len(cl) if cl else None
        daily.append((d, round(hi), round(lo), day_kind(code, prob, cloud), prob))
    return {"temp": round(c["temperature_2m"]), "feels": round(c["apparent_temperature"]),
            "code": c["weather_code"], "humidity": c["relative_humidity_2m"],
            "wind": round(c["wind_speed_10m"]), "hourly": hrs, "daily": daily,
            "events": fetch_events(now) if ICS_URLS else None, "air": fetch_air(), "trains": train_departures(now), "quote": pick_quote(now)}


def fetch_events(now, limit=5):
    """Upcoming events for the next 7 days, recurring events included."""
    import requests
    from icalendar import Calendar
    import recurring_ical_events
    local_tz = dt.datetime.now().astimezone().tzinfo
    start, end = now - dt.timedelta(hours=1), now + dt.timedelta(days=7)
    found = []
    for url in ICS_URLS:
        cal = Calendar.from_ical(requests.get(url, timeout=20).content)
        for ev in recurring_ical_events.of(cal).between(start, end):
            d = ev["DTSTART"].dt
            all_day = not isinstance(d, dt.datetime)
            if all_day:
                d = dt.datetime.combine(d, dt.time())
            elif d.tzinfo:
                d = d.astimezone(local_tz).replace(tzinfo=None)
            found.append((d, all_day, str(ev.get("SUMMARY", "(no title)"))))
    found.sort()
    res = []
    for d, all_day, title in found[:limit]:
        if d.date() == now.date():
            label = "Hoy" if all_day else hora(d, True)
        elif d.date() == now.date() + dt.timedelta(days=1):
            label = "Mañana"
        else:
            label = DIAS_CORTO[d.weekday()]
        res.append((label, title))
    return res


def fetch_air():
    """Air quality + Saharan dust (Open-Meteo / CAMS). Returns None if unavailable."""
    import requests
    try:
        r = requests.get("https://air-quality-api.open-meteo.com/v1/air-quality", timeout=20, params={
            "latitude": LAT, "longitude": LON, "current": "us_aqi,dust", "timezone": "auto"}).json()
        c = r["current"]
        return {"aqi": c.get("us_aqi"), "dust": c.get("dust")}
    except Exception as e:
        print("air quality unavailable:", e)
        return None


def _plain(t):
    import unicodedata
    return "".join(ch for ch in unicodedata.normalize("NFD", t) if unicodedata.category(ch) != "Mn").lower().strip()


def fetch_luma():
    """Customers without power, from LUMA's public outage feed (undocumented, may change)."""
    import requests
    try:
        r = requests.get("https://api.miluma.lumapr.com/miluma-outage-api/outage/regionsWithoutService",
                         timeout=20, headers={
                             "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                                           "(KHTML, like Gecko) Chrome/123.0 Safari/537.36",
                             "Origin": "https://miluma.lumapr.com", "Referer": "https://miluma.lumapr.com/"})
        r.raise_for_status()
        data = r.json()
        region = next((g for g in data["regions"] if _plain(g["name"]) == _plain(LUMA_REGION)), None)
        t = data["totals"]
        return {
            "region_name": region["name"] if region else LUMA_REGION,
            "region_out": region["totalClientsWithoutService"] if region else None,
            "region_pct": region["percentageClientsWithoutService"] if region else None,
            "island_out": t["totalClientsWithoutService"],
            "island_pct": t["totalPercentageWithoutService"],
            "updated": data.get("timestamp", ""),
        }
    except Exception as e:
        print("LUMA data unavailable:", e)
        return None


def train_departures(now, zip_bytes=None, count=3):
    """Next scheduled Tren Urbano departures for each entry in TRAINS, from ATI's GTFS schedule.
    Returns {label: [datetime, ...]} or None. Schedule only, not live positions."""
    import csv, io, zipfile
    try:
        if zip_bytes is None:
            import requests
            r = requests.get(GTFS_URL, timeout=60, headers={"User-Agent": "Mozilla/5.0 kindle-dash"})
            r.raise_for_status()
            zip_bytes = r.content
        z = zipfile.ZipFile(io.BytesIO(zip_bytes))
        names = {n.split("/")[-1]: n for n in z.namelist()}

        def table(name):
            if name not in names:
                return []
            raw = z.read(names[name]).decode("utf-8-sig", errors="replace")
            return [{k.strip(): (v or "").strip() for k, v in row.items() if k}
                    for row in csv.DictReader(io.StringIO(raw))]

        def secs(t):
            h, m, sec = (int(x) for x in t.split(":"))
            return h * 3600 + m * 60 + sec

        routes = table("routes.txt")
        rail = {r["route_id"] for r in routes
                if r.get("route_type") in ("0", "1", "2", "12")
                or "tren" in _plain(r.get("route_long_name", "") + " " + r.get("route_short_name", ""))}
        trips = {t["trip_id"]: t for t in table("trips.txt") if t["route_id"] in rail}
        stops = {st["stop_id"]: _plain(st.get("stop_name", "")) for st in table("stops.txt")}

        seq = {}                                   # trip_id -> [(sequence, stop_id, departure_secs)]
        for row in table("stop_times.txt"):
            if row["trip_id"] in trips:
                dep = row.get("departure_time") or row.get("arrival_time")
                seq.setdefault(row["trip_id"], []).append(
                    (int(row["stop_sequence"]), row["stop_id"], secs(dep) if dep else None))
        for v in seq.values():
            v.sort()

        freqs = {}
        for f_ in table("frequencies.txt"):
            if f_["trip_id"] in trips:
                freqs.setdefault(f_["trip_id"], []).append(
                    (secs(f_["start_time"]), secs(f_["end_time"]), int(f_["headway_secs"])))

        cal = {c["service_id"]: c for c in table("calendar.txt")}
        exc = {}
        for c in table("calendar_dates.txt"):
            exc[(c["service_id"], c["date"])] = c["exception_type"]
        wd = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]

        def runs(service, day):
            key = day.strftime("%Y%m%d")
            if exc.get((service, key)) == "1":
                return True
            if exc.get((service, key)) == "2":
                return False
            c = cal.get(service)
            return bool(c) and c["start_date"] <= key <= c["end_date"] and c.get(wd[day.weekday()]) == "1"

        out = {}
        for label, origin, dest in TRAINS:
            o, dn = _plain(origin), _plain(dest)
            times = []
            for trip_id, st in seq.items():
                oi = next((i for i, (_, sid, _) in enumerate(st) if o in stops.get(sid, "")), None)
                di = next((i for i, (_, sid, _) in enumerate(st) if dn in stops.get(sid, "")), None)
                if oi is None or di is None or di <= oi or st[oi][2] is None:
                    continue                      # train doesn't go from origin toward dest
                first = st[0][2] if st[0][2] is not None else st[oi][2]
                offset = st[oi][2] - first
                if trip_id in freqs:
                    starts = [t for a, b, h in freqs[trip_id] for t in range(a, b, h)]
                else:
                    starts = [first]
                for back in (1, 0, -1):           # yesterday's late trips, today, tomorrow
                    day = (now - dt.timedelta(days=back)).date()
                    if not runs(trips[trip_id]["service_id"], day):
                        continue
                    base = dt.datetime.combine(day, dt.time())
                    for t0 in starts:
                        when = base + dt.timedelta(seconds=t0 + offset)
                        if when >= now:
                            times.append(when)
            out[label] = sorted(set(times))[:count]
        return out if any(out.values()) else None
    except Exception as e:
        print("Tren Urbano schedule unavailable:", e)
        return None


def pick_quote(now):
    if QUOTES_FILE and os.path.exists(QUOTES_FILE):
        lines = [l.strip() for l in open(QUOTES_FILE) if l.strip()]
        return lines[now.timetuple().tm_yday % len(lines)]
    return ""


# ---------------- drawing ----------------
def icon(d, kind, cx, cy, r, w=4):
    def sun(x, y, rr):
        d.ellipse([x - rr, y - rr, x + rr, y + rr], outline=0, width=w)
        import math
        for i in range(8):
            a = i * math.pi / 4
            d.line([x + math.cos(a) * rr * 1.4, y + math.sin(a) * rr * 1.4,
                    x + math.cos(a) * rr * 1.9, y + math.sin(a) * rr * 1.9], fill=0, width=w)

    def cloud(x, y, rr, fill=255):
        d.ellipse([x - rr * 1.6, y - rr * 0.2, x - rr * 0.2, y + rr * 0.9], fill=fill, outline=0, width=w)
        d.ellipse([x - rr * 0.9, y - rr * 0.9, x + rr * 0.7, y + rr * 0.7], fill=fill, outline=0, width=w)
        d.ellipse([x + rr * 0.1, y - rr * 0.3, x + rr * 1.6, y + rr * 0.9], fill=fill, outline=0, width=w)
        d.rectangle([x - rr * 1.2, y + rr * 0.1, x + rr * 1.2, y + rr * 0.9 - w], fill=fill)
        d.line([x - rr * 1.1, y + rr * 0.9 - w // 2, x + rr * 1.1, y + rr * 0.9 - w // 2], fill=0, width=w)

    if kind == "sun":
        sun(cx, cy, r * 0.55)
    elif kind == "partly":
        sun(cx - r * 0.35, cy - r * 0.35, r * 0.4)
        cloud(cx + r * 0.15, cy + r * 0.15, r * 0.55)
    elif kind == "cloud":
        cloud(cx, cy, r * 0.6)
    elif kind in ("rain", "storm"):
        cloud(cx, cy - r * 0.2, r * 0.6)
        for dx in (-0.5, 0, 0.5):
            x = cx + dx * r
            if kind == "rain":
                d.line([x, cy + r * 0.5, x - r * 0.15, cy + r * 0.85], fill=0, width=w)
        if kind == "storm":
            d.polygon([(cx, cy + r * 0.4), (cx - r * 0.25, cy + r * 0.75), (cx, cy + r * 0.72),
                       (cx - r * 0.12, cy + r * 1.05), (cx + r * 0.25, cy + r * 0.6),
                       (cx + r * 0.02, cy + r * 0.62)], fill=0)


def wrap(d, text, font, width):
    words, lines, cur = text.split(), [], ""
    for wd in words:
        t = (cur + " " + wd).strip()
        if d.textlength(t, font=font) <= width:
            cur = t
        else:
            lines.append(cur); cur = wd
    if cur:
        lines.append(cur)
    return lines


def render(data, now, size):
    """Bold, high-contrast layout: date, today (now / min / max), next 5 days, quote."""
    W, H = size
    s = W / 1072                          # everything is laid out for 1072 wide and scaled
    S = lambda v: int(v * s)
    img = Image.new("L", (W, H), 255)
    d = ImageDraw.Draw(img)
    M = S(60)

    def center(txt, fnt, cx, y, fill=0):
        d.text((cx - d.textlength(txt, font=fnt) / 2, y), txt, font=fnt, fill=fill)

    # ---- header: day, date, time
    d.text((M, S(50)), DIAS[now.weekday()].upper(), font=f(FONT_B, S(44)), fill=0)
    d.text((M, S(104)), f"{now.day} de {MESES[now.month - 1]}", font=f(FONT_B, S(76)), fill=0)
    lf = f(FONT_B, S(26))
    tf = f(FONT_B, S(40))
    tstr = hora(now, True)
    d.text((W - M - d.textlength("Actualizado", font=lf), S(52)), "Actualizado", font=lf, fill=0)
    d.text((W - M - d.textlength(tstr, font=tf), S(84)), tstr, font=tf, fill=0)
    d.line([M, S(220), W - M, S(220)], fill=0, width=S(6))

    # ---- today: icon, current temp, max / min
    today = data["daily"][0]
    _, hi, lo, kind, _ = today
    icon(d, kind, M + S(120), S(380), S(130), w=S(9))
    mf = f(FONT_B, S(60))
    lab = f(FONT_B, S(30))
    xr = W - M - S(210)
    ttxt = f"{data['temp']}°"
    bsize = 210
    while bsize > 100 and d.textlength(ttxt, font=f(FONT_B, S(bsize))) > xr - S(30) - (M + S(270)):
        bsize -= 5
    big = f(FONT_B, S(bsize))
    d.text((M + S(270), S(250) + S((210 - bsize) * 0.6)), ttxt, font=big, fill=0)
    d.text((xr, S(270)), "MÁX", font=lab, fill=0)
    d.text((xr, S(305)), f"{hi}°", font=mf, fill=0)
    d.text((xr, S(395)), "MÍN", font=lab, fill=0)
    d.text((xr, S(430)), f"{lo}°", font=mf, fill=0)
    d.line([M, S(540), W - M, S(540)], fill=0, width=S(6))

    # ---- next 3 days (left) + air quality (right)
    nxt = data["daily"][1:4]
    colw = (W - 2 * M) / 5
    for i, (day, dhi, dlo, dkind, prob) in enumerate(nxt):
        cx = M + colw * (i + 0.5)
        center(DIAS_CORTO[day.weekday()].upper(), f(FONT_B, S(38)), cx, S(570))
        icon(d, dkind, cx, S(700), S(70), w=S(6))
        center(f"{dhi}°", f(FONT_B, S(46)), cx, S(790))
        center(f"{dlo}°", f(FONT_B, S(36)), cx, S(848), fill=70)
    sep = M + colw * 3 + S(8)
    d.line([sep, S(565), sep, S(895)], fill=0, width=S(3))
    xa = sep + S(48)
    d.text((xa, S(570)), "AIRE", font=f(FONT_B, S(38)), fill=0)
    air = data.get("air")
    aqi = round(air["aqi"]) if air and air.get("aqi") is not None else None
    aqi_gauge(d, aqi, xa + (W - M - xa) / 2, S(790), S(135), S(30), S)
    d.line([M, S(915), W - M, S(915)], fill=0, width=S(6))

    # ---- Tren Urbano, full width
    logo_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tren_logo.png")
    if os.path.exists(logo_path):
        logo = Image.open(logo_path).convert("L")
        lh = S(165)
        logo = logo.resize((int(logo.width * lh / logo.height), lh), Image.LANCZOS)
        img.paste(logo, (M, S(985)))
    else:
        train_icon(d, M + S(60), S(1080), S(62), S(6))
    xt = M + S(215)
    d.text((xt, S(935)), "TREN URBANO", font=f(FONT_B, S(38)), fill=0)
    nf = f(FONT, S(24))
    d.text((W - M - d.textlength("horario", font=nf), S(948)), "horario", font=nf, fill=0)
    trains = data.get("trains")
    lf2, bigt, smt = f(FONT_B, S(32)), f(FONT_B, S(54)), f(FONT_B, S(36))
    colw_t = (W - M - xt) / 2
    for k_, (label, _, _) in enumerate(TRAINS[:2]):
        xc = xt + k_ * colw_t
        d.text((xc, S(990)), label, font=lf2, fill=0)
        times = (trains or {}).get(label) or []
        if not times:
            d.text((xc, S(1035)), "sin datos", font=smt, fill=0)
            continue
        d.text((xc, S(1030)), hora(times[0], True), font=bigt, fill=0)
        rest = "  ·  ".join(hora(t, True).replace(" am", "").replace(" pm", "") for t in times[1:])
        d.text((xc, S(1100)), rest, font=smt, fill=0)

    # ---- data credits (required by Open-Meteo / CAMS), then trim the empty bottom
    ff = f(FONT, S(20))
    foot = "Datos: Open-Meteo · CAMS · ATI (no afiliado)"
    d.text(((W - d.textlength(foot, font=ff)) / 2, S(1175)), foot, font=ff, fill=0)
    return img.crop((0, 0, W, min(H, S(1210))))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="dash.png")
    ap.add_argument("--model", default="pw4", choices=SCREENS)
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--rotate", type=int, default=0, help="degrees, if mounted sideways")
    a = ap.parse_args()
    now = dt.datetime.now()
    data = demo_data(now) if a.demo else live_data(now)
    img = render(data, now, SCREENS[a.model])
    if a.rotate:
        img = img.rotate(a.rotate, expand=True)
    img.save(a.out)
    print("wrote", a.out, img.size)
