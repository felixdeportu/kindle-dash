#!/usr/bin/env python3
"""
Dashboard del Kindle: genera una imagen en escala de grises (weather.png) con
el clima, la calidad del aire y las próximas salidas del Tren Urbano.
GitHub Actions la corre y la publica en Surge; el Kindle la enseña en su navegador.

Clima y aire: Open-Meteo (gratis, sin clave).
Tren Urbano: tren_horario.json, el horario de la ATI guardado en este repo.

Uso:
  pip install pillow requests
  python3 kindle_dash.py --out weather.png --model pw1          # datos reales
  python3 kindle_dash.py --out weather.png --model pw1 --demo   # datos de ejemplo, sin red
"""
import argparse, datetime as dt, json, os

from PIL import Image, ImageDraw, ImageFont

# ---------------- settings you edit ----------------
# Each can also be set as an environment variable (GitHub Actions secrets use these).
LAT = float(os.environ.get("DASH_LAT") or 18.4655)      # San Juan, PR
LON = float(os.environ.get("DASH_LON") or -66.1057)
PLACE = os.environ.get("DASH_PLACE") or "San Juan"
UNITS = os.environ.get("DASH_UNITS") or "fahrenheit"    # or "celsius"
# Tren Urbano: (label, station you board at, terminal you're heading to)
TRAINS = [("→ Sagrado", "Rio Piedras", "Sagrado"),      # boards at Río Piedras
          ("→ Bayamón", "Universidad", "Bayamon")]     # boards at Universidad
HERE = os.path.dirname(os.path.abspath(__file__))
TRAIN_FILE = os.path.join(HERE, "tren_horario.json")   # ATI schedule, valid through Dec 31, 2027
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


RAIN_PROB, RAIN_MM = 50, 1.0   # rain only when it's 50%+ likely AND at least 1 mm is expected


def day_kind(code, prob, cloud, mm=None):
    """The day's main condition: rain only if it's likely and enough to matter, otherwise by clouds."""
    if prob is not None and prob >= RAIN_PROB and (mm is None or mm >= RAIN_MM):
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


def f(path, size):
    return ImageFont.truetype(path, size)


# ---------------- data ----------------
def demo_data(now):
    days = [(now + dt.timedelta(days=i)) for i in range(6)]
    return {
        "temp": 92, "real": 84,
        "daily": [(d, hi, lo, day_kind(c, pr, cl), pr) for d, hi, lo, c, pr, cl in
                  zip(days, [95, 96, 93, 97, 95, 96], [80, 81, 80, 82, 81, 80],
                      [80, 80, 63, 0, 2, 95], [20, 40, 70, 10, 20, 35], [45, 60, 85, 15, 75, 70])],
        "air": {"aqi": 62, "dust": 48.0},
        "trains": {TRAINS[0][0]: [now + dt.timedelta(minutes=m) for m in (4, 14, 24)],
                   TRAINS[1][0]: [now + dt.timedelta(minutes=m) for m in (9, 19, 29)]},
    }


def get_json(url, params, headers=None, tries=4, waits=(10, 30, 60)):
    """GET a JSON API, retrying when it is slow or down (Open-Meteo sometimes times out for a minute or two)."""
    import time, requests
    for n in range(tries):
        try:
            r = requests.get(url, params=params, headers=headers, timeout=(10, 30))
            if r.status_code in (429, 500, 502, 503, 504):
                raise requests.HTTPError(f"HTTP {r.status_code}")
            r.raise_for_status()
            js = r.json()
            if isinstance(js, dict) and js.get("error"):      # Open-Meteo answers {"error": true, "reason": ...}
                raise requests.HTTPError(js.get("reason") or "error in reply")
            return js
        except (requests.ConnectionError, requests.Timeout, requests.HTTPError) as e:
            if n == tries - 1:
                raise
            wait = waits[min(n, len(waits) - 1)]
            print(f"{url} failed ({e}); trying again in {wait} s")
            time.sleep(wait)


def live_data(now):
    w = get_json("https://api.open-meteo.com/v1/forecast", params={
        "latitude": LAT, "longitude": LON, "temperature_unit": UNITS,
        "current": "temperature_2m,apparent_temperature",
        "hourly": "cloud_cover,precipitation_probability,precipitation,weather_code",
        "daily": "apparent_temperature_max,apparent_temperature_min,weather_code,precipitation_probability_max,precipitation_sum",
        "timezone": "auto", "forecast_days": 6})
    c = w["current"]
    # daytime (6 am - 6 pm) average cloud cover per date
    clouds = {}
    for t, cc in zip(w["hourly"]["time"], w["hourly"]["cloud_cover"]):
        t = dt.datetime.fromisoformat(t)
        if 6 <= t.hour < 18 and cc is not None:
            clouds.setdefault(t.date(), []).append(cc)
    daily = []
    for d, hi, lo, code, prob, mm in zip(w["daily"]["time"], w["daily"]["apparent_temperature_max"],
                                         w["daily"]["apparent_temperature_min"], w["daily"]["weather_code"],
                                         w["daily"]["precipitation_probability_max"], w["daily"]["precipitation_sum"]):
        d = dt.datetime.fromisoformat(d)
        cl = clouds.get(d.date())
        cloud = sum(cl) / len(cl) if cl else None
        daily.append((d, round(hi), round(lo), day_kind(code, prob, cloud, mm), prob))
    d0, hi0, lo0, _, _ = daily[0]
    daily[0] = (d0, hi0, lo0, today_kind(w), None)
    # every temperature on the screen is "feels like" (heat index); the real one is shown small
    return {"temp": round(c["apparent_temperature"]), "real": round(c["temperature_2m"]), "daily": daily,
            "air": fetch_air(), "trains": train_departures(now), "alerts": fetch_alerts()}


def today_kind(w):
    """Today's icon from the hours still ahead, so a morning shower stops counting once it has passed."""
    H, cur = w["hourly"], w["current"]["time"][:13]
    prob, mm, storm, day_cl, all_cl = 0, 0.0, False, [], []
    for i, t in enumerate(H["time"]):
        if t[:10] != cur[:10] or t[:13] < cur:
            continue
        p = H["precipitation_probability"][i] or 0
        prob, mm = max(prob, p), mm + (H["precipitation"][i] or 0)
        storm = storm or (p >= RAIN_PROB and H["weather_code"][i] in (95, 96, 99))
        if H["cloud_cover"][i] is not None:
            all_cl.append(H["cloud_cover"][i])
            if 6 <= int(t[11:13]) < 18:
                day_cl.append(H["cloud_cover"][i])
    cl = day_cl or all_cl
    return day_kind(95 if storm else 0, prob, sum(cl) / len(cl) if cl else None, mm)


# National Weather Service alerts, with the Spanish names the San Juan office uses
# (Aviso = warning, Vigilancia = watch, Advertencia = advisory).
ALERTS_ES = {
    "Hurricane Warning": "Aviso de huracán", "Hurricane Watch": "Vigilancia de huracán",
    "Hurricane Local Statement": "Declaración local de huracán",
    "Tropical Storm Warning": "Aviso de tormenta tropical", "Tropical Storm Watch": "Vigilancia de tormenta tropical",
    "Storm Surge Warning": "Aviso de marejada ciclónica", "Storm Surge Watch": "Vigilancia de marejada ciclónica",
    "Extreme Wind Warning": "Aviso de vientos extremos", "Tornado Warning": "Aviso de tornado", "Tornado Watch": "Vigilancia de tornado",
    "Severe Thunderstorm Warning": "Aviso de tronada severa", "Severe Thunderstorm Watch": "Vigilancia de tronada severa",
    "Flash Flood Warning": "Aviso de inundaciones repentinas", "Flash Flood Watch": "Vigilancia de inundaciones repentinas",
    "Flood Warning": "Aviso de inundaciones", "Flood Watch": "Vigilancia de inundaciones", "Flood Advisory": "Advertencia de inundaciones",
    "Coastal Flood Warning": "Aviso de inundaciones costeras", "Coastal Flood Watch": "Vigilancia de inundaciones costeras",
    "Coastal Flood Advisory": "Advertencia de inundaciones costeras",
    "Extreme Heat Warning": "Aviso de calor extremo", "Excessive Heat Warning": "Aviso de calor extremo",
    "Extreme Heat Watch": "Vigilancia de calor extremo", "Excessive Heat Watch": "Vigilancia de calor extremo",
    "Heat Advisory": "Advertencia de calor", "High Wind Warning": "Aviso de vientos fuertes", "High Wind Watch": "Vigilancia de vientos fuertes",
    "Wind Advisory": "Advertencia de viento",
    "Tsunami Warning": "Aviso de tsunami", "Tsunami Watch": "Vigilancia de tsunami", "Tsunami Advisory": "Advertencia de tsunami",
    "Air Quality Alert": "Alerta de calidad del aire", "Special Weather Statement": "Declaración especial del tiempo",
    "Hydrologic Outlook": "Perspectiva hidrológica", "Dense Fog Advisory": "Advertencia de neblina densa",
}
# Marine-only alerts are left out (beaches, surf and boats); storm surge, coastal flooding and tsunamis stay because they reach land.
MARINE = {"Rip Current Statement", "Beach Hazards Statement", "High Surf Advisory", "High Surf Warning", "Small Craft Advisory",
          "Small Craft Advisory for Hazardous Seas", "Small Craft Advisory for Rough Bar", "Small Craft Advisory for Winds",
          "Marine Weather Statement", "Special Marine Warning", "Hazardous Seas Warning", "Hazardous Seas Watch",
          "Gale Warning", "Gale Watch", "Storm Warning", "Storm Watch", "Hurricane Force Wind Warning", "Hurricane Force Wind Watch",
          "Brisk Wind Advisory", "Low Water Advisory", "Marine Dense Fog Advisory"}
SEVERITY = {"Extreme": 0, "Severe": 1, "Moderate": 2, "Minor": 3}


def alert_type(event):
    return "warn" if "Warning" in event else "watch" if "Watch" in event else "adv" if "Advisory" in event else "stmt"


def fetch_alerts():
    """Active NWS alerts for this point: [(event, ends datetime or None)], most serious first. [] if none or unavailable."""
    try:
        js = get_json("https://api.weather.gov/alerts/active", params={"point": f"{LAT:.4f},{LON:.4f}"}, tries=2,
                      headers={"User-Agent": "kindle-dash (personal dashboard)", "Accept": "application/geo+json"})
        seen, out = set(), []
        for f_ in js.get("features", []):
            p = f_["properties"]
            if p["event"] in seen or p["event"] in MARINE:
                continue                          # one line per type; no marine alerts
            seen.add(p["event"])
            end = p.get("ends") or p.get("expires")
            end = dt.datetime.fromisoformat(end).astimezone().replace(tzinfo=None) if end else None
            out.append((SEVERITY.get(p.get("severity"), 4), "warn watch adv stmt".index(alert_type(p["event"])), p["event"], end))
        return [(ev, end) for _, _, ev, end in sorted(out, key=lambda x: x[:2])]
    except Exception as e:
        print("NWS alerts unavailable:", e)
        return []


def fetch_air():
    """Air quality + Saharan dust (Open-Meteo / CAMS). Returns None if unavailable."""
    try:
        r = get_json("https://air-quality-api.open-meteo.com/v1/air-quality", tries=2, params={
            "latitude": LAT, "longitude": LON, "current": "us_aqi,dust", "timezone": "auto"})
        c = r["current"]
        return {"aqi": c.get("us_aqi"), "dust": c.get("dust")}
    except Exception as e:
        print("air quality unavailable:", e)
        return None


def _plain(t):
    import unicodedata
    return "".join(ch for ch in unicodedata.normalize("NFD", t) if unicodedata.category(ch) != "Mn").lower().strip()


def train_departures(now, count=3):
    """Next scheduled Tren Urbano departures for each entry in TRAINS, from tren_horario.json.
    Returns {label: [datetime, ...]} or None. Schedule only, not live positions."""
    try:
        with open(TRAIN_FILE, encoding="utf-8") as fh:
            T = json.load(fh)

        def runs(service, day):
            key = day.strftime("%Y%m%d")
            e = T["exc"].get(key, {}).get(service)
            if e is not None:
                return e == 1                     # 1 = added that day (holidays run the Saturday schedule), 2 = removed
            days, start, end = T["services"][service]
            return days[(day.weekday() + 1) % 7] == "1" and start <= key <= end   # days string starts on Sunday

        out = {}
        for label, origin, dest in TRAINS:
            o, dn = _plain(origin), _plain(dest)
            times = set()
            for D in T["directions"]:
                names = [_plain(n) for n in D["stops"]]
                oi = next((i for i, n in enumerate(names) if o in n), None)
                di = next((i for i, n in enumerate(names) if dn in n), None)
                if oi is None or di is None or di <= oi:
                    continue                      # this direction doesn't go from origin toward dest
                for back in (1, 0, -1):           # yesterday's late trips, today, tomorrow
                    day = (now - dt.timedelta(days=back)).date()
                    base = dt.datetime.combine(day, dt.time())
                    for offs, service, start in D["trips"]:
                        if runs(str(service), day):
                            when = base + dt.timedelta(minutes=start + D["offs"][offs][oi])
                            if when >= now:
                                times.add(when)
            out[label] = sorted(times)[:count]
        return out if any(out.values()) else None
    except Exception as e:
        print("Tren Urbano schedule unavailable:", e)
        return None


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


def render(data, now, size):
    """Bold, high-contrast layout: date, today (now / max / min), next 3 days + air quality, Tren Urbano."""
    W, H = size
    s = W / 1072                          # everything is laid out for 1072 wide and scaled
    S = lambda v: int(v * s)
    img = Image.new("L", (W, H), 255)
    d = ImageDraw.Draw(img)
    M = S(60)

    def center(txt, fnt, cx, y, fill=0):
        d.text((cx - d.textlength(txt, font=fnt) / 2, y), txt, font=fnt, fill=fill)

    # ---- header: day, date, time. With NWS alerts, the date shrinks to one line and the alerts
    # take its place, so the image is always the same size (no scrolling on the Kindle).
    alerts = data.get("alerts") or []
    lf = f(FONT_B, S(26))
    tstr = hora(now, True)
    if not alerts:
        d.text((M, S(50)), DIAS[now.weekday()].upper(), font=f(FONT_B, S(44)), fill=0)
        d.text((M, S(104)), f"{now.day} de {MESES[now.month - 1]}", font=f(FONT_B, S(76)), fill=0)
        tf = f(FONT_B, S(40))
        d.text((W - M - d.textlength("Actualizado", font=lf), S(52)), "Actualizado", font=lf, fill=0)
        d.text((W - M - d.textlength(tstr, font=tf), S(84)), tstr, font=tf, fill=0)
    else:
        upd = f"Actualizado {tstr}"
        d.text((W - M - d.textlength(upd, font=lf), S(52)), upd, font=lf, fill=0)
        date, df = f"{DIAS[now.weekday()].capitalize()}, {now.day} de {MESES[now.month - 1]}", f(FONT_B, S(46))
        while d.textlength(date, font=df) > W - 2 * M - d.textlength(upd, font=lf) - S(30) and df.size > S(28):
            df = f(FONT_B, df.size - 1)
        d.text((M, S(40)), date, font=df, fill=0)
        draw_alerts(d, alerts, now, M, W - M, S(108), S(208), S)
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
    if data.get("real") is not None:                                       # the big number is "feels like"
        sub, sf = f"Se siente · real {data['real']}°", f(FONT_B, S(32))
        while d.textlength(sub, font=sf) > xr - S(30) - (M + S(270)) and sf.size > S(20):
            sf = f(FONT_B, sf.size - 1)
        d.text((M + S(280), S(478)), sub, font=sf, fill=0)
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
    logo_path = os.path.join(HERE, "tren_logo.png")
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

    # ---- data credits (required by Open-Meteo / CAMS / NWS), then trim the empty bottom
    ff = f(FONT, S(20))
    foot = "Datos: Open-Meteo · CAMS · NWS · ATI (no afiliado)"
    d.text(((W - d.textlength(foot, font=ff)) / 2, S(1175)), foot, font=ff, fill=0)
    return img.crop((0, 0, W, min(H, S(1210))))


def draw_alerts(d, alerts, now, x0, x1, y0, y1, S):
    """NWS alerts in the band y0..y1: one tall bar, or two slim ones (the 2nd says how many more).
    Black bar = warning, dark gray = watch, outlined = advisory or statement."""
    shown = alerts[:2]
    gap = S(6)
    h = (y1 - y0 - gap * (len(shown) - 1)) // len(shown)
    for k, (ev, end) in enumerate(shown):
        y = y0 + k * (h + gap)
        bg, ink = {"warn": (0, 255), "watch": (80, 255)}.get(alert_type(ev), (255, 0))
        d.rounded_rectangle([x0, y, x1, y + h], radius=S(12), fill=bg, outline=0, width=S(4))
        t = int(h * 0.55)                                              # warning triangle
        tx, ty = x0 + S(20), y + (h - t) // 2
        d.polygon([(tx, ty + t), (tx + t * 0.58, ty), (tx + t * 1.16, ty + t)], outline=ink, width=S(4))
        d.line([tx + t * 0.58, ty + t * 0.35, tx + t * 0.58, ty + t * 0.65], fill=ink, width=S(4))
        d.ellipse([tx + t * 0.58 - S(3), ty + t * 0.75, tx + t * 0.58 + S(3), ty + t * 0.75 + S(6)], fill=ink)
        name = ALERTS_ES.get(ev, ev)
        if k == 1 and len(alerts) > 2:
            name += f" (+{len(alerts) - 2})"
        until = until_txt(end, now) if end else ""
        uf = f(FONT_B, max(S(20), int(h * (0.34 if len(shown) == 1 else 0.48))))
        af = f(FONT_B, max(S(22), int(h * (0.42 if len(shown) == 1 else 0.62))))
        d.text((x1 - S(20) - d.textlength(until, font=uf), y + (h - uf.size) // 2 - S(2)), until, font=uf, fill=ink)
        xn = tx + t * 1.16 + S(18)
        room = x1 - S(20) - d.textlength(until, font=uf) - S(16) - xn
        while d.textlength(name, font=af) > room and af.size > S(18):
            af = f(FONT_B, af.size - 1)
        d.text((xn, y + (h - af.size) // 2 - S(3)), name, font=af, fill=ink)


def until_txt(end, now):
    """hasta 8 pm / hasta mañana 8 am / hasta jueves 6 am"""
    n = (end.date() - now.date()).days
    return "hasta " + ("" if n <= 0 else "mañana " if n == 1 else DIAS[end.weekday()] + " ") + hora(end, end.minute != 0)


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
