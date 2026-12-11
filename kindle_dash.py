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
        "luma": {"region_name": "San Juan", "region_out": 4511, "region_pct": 1.78,
                 "island_out": 83919, "island_pct": 5.7, "updated": "12/11/2026 03:20 PM"},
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
            "events": fetch_events(now) if ICS_URLS else None, "air": fetch_air(), "luma": fetch_luma(), "quote": pick_quote(now)}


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

    # ---- next days
    nxt = data["daily"][1:6]
    colw = (W - 2 * M) / max(len(nxt), 1)
    for i, (day, dhi, dlo, dkind, prob) in enumerate(nxt):
        cx = M + colw * (i + 0.5)
        center(DIAS_CORTO[day.weekday()].upper(), f(FONT_B, S(38)), cx, S(570))
        icon(d, dkind, cx, S(700), S(70), w=S(6))
        center(f"{dhi}°", f(FONT_B, S(46)), cx, S(790))
        center(f"{dlo}°", f(FONT_B, S(36)), cx, S(848), fill=70)
    d.line([M, S(915), W - M, S(915)], fill=0, width=S(6))

    # ---- air quality / Saharan dust (left) and LUMA outages (right)
    half = (W - 2 * M) / 2
    hf, vf, sf = f(FONT_B, S(30)), f(FONT_B, S(46)), f(FONT_B, S(28))
    xl, xr2, y0 = M, M + half + S(20), S(935)
    d.line([M + half, S(940), M + half, S(1110)], fill=0, width=S(3))

    d.text((xl, y0), "AIRE", font=hf, fill=0)
    air = data.get("air")
    if air and air.get("aqi") is not None:
        aqi = round(air["aqi"])
        air_icon(d, aqi_level(aqi), xl + S(48), y0 + S(105), S(44), S(5))
        xl = M + S(112)
        d.text((xl, y0 + S(40)), str(aqi), font=vf, fill=0)
        lx = xl + d.textlength(str(aqi), font=vf) + S(12)
        lab = aqi_label(aqi)
        lf = sf
        while d.textlength(lab, font=lf) > M + half - S(15) - lx and lf.size > S(18):
            lf = f(FONT_B, lf.size - 1)
        d.text((lx, y0 + S(56)), lab, font=lf, fill=0)
        if air.get("dust") is not None:
            dust = round(air["dust"])
            d.text((xl, y0 + S(102)), f"Polvo: {dust} µg/m³", font=sf, fill=0)
            d.text((xl, y0 + S(138)), f"({dust_label(dust)})", font=sf, fill=0)
    else:
        d.text((xl, y0 + S(50)), "sin datos", font=sf, fill=0)

    luma = data.get("luma")
    d.text((xr2, y0), f"LUZ · {luma['region_name'].upper() if luma else LUMA_REGION.upper()}", font=hf, fill=0)
    if luma and luma.get("region_out") is not None:
        out = luma["region_out"]
        d.text((xr2, y0 + S(40)), f"{out:,}".replace(",", ","), font=vf, fill=0)
        d.text((xr2 + d.textlength(f"{out:,}", font=vf) + S(12), y0 + S(56)),
               f"sin luz ({luma['region_pct']:.1f}%)", font=sf, fill=0)
        d.text((xr2, y0 + S(102)), f"Isla: {luma['island_out']:,} ({luma['island_pct']:.1f}%)", font=sf, fill=0)
        hm = luma.get("updated", "")
        try:
            hm = hora(dt.datetime.strptime(hm, "%m/%d/%Y %I:%M %p"), True)
        except Exception:
            pass
        if hm:
            d.text((xr2, y0 + S(138)), f"LUMA {hm}", font=sf, fill=0)
    else:
        d.text((xr2, y0 + S(50)), "sin datos de LUMA", font=sf, fill=0)
    d.line([M, S(1125), W - M, S(1125)], fill=0, width=S(6))

    # ---- data credits (required by Open-Meteo / CAMS), then trim the empty bottom
    ff = f(FONT, S(20))
    foot = "Datos: Open-Meteo · CAMS · LUMA"
    d.text((W - M - d.textlength(foot, font=ff), S(1140)), foot, font=ff, fill=0)
    return img.crop((0, 0, W, min(H, S(1180))))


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
