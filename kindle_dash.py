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


def f(path, size):
    return ImageFont.truetype(path, size)


# ---------------- data ----------------
def demo_data(now):
    days = [(now + dt.timedelta(days=i)) for i in range(5)]
    return {
        "temp": 81, "feels": 86, "code": 2, "humidity": 74, "wind": 12,
        "hourly": [(now.replace(minute=0) + dt.timedelta(hours=h), t, p) for h, t, p in
                   zip(range(0, 12, 2), [81, 83, 84, 82, 79, 77], [10, 20, 60, 40, 10, 5])],
        "daily": [(d, hi, lo, c) for d, hi, lo, c in
                  zip(days, [84, 85, 83, 86, 84], [74, 75, 74, 76, 75], [2, 80, 63, 0, 1])],
        "events": [("9:00 am", "Dentista — Dra. Rivera"), ("12:30 pm", "Almuerzo con Ana"),
                   ("Mañana", "Recogido de basura"), ("dom", "Cena familiar")],
        "quote": "Poco a poco se anda lejos. — Refrán",
    }


def live_data(now):
    import requests
    w = requests.get("https://api.open-meteo.com/v1/forecast", timeout=20, params={
        "latitude": LAT, "longitude": LON, "temperature_unit": UNITS, "wind_speed_unit": "mph",
        "current": "temperature_2m,apparent_temperature,weather_code,relative_humidity_2m,wind_speed_10m",
        "hourly": "temperature_2m,precipitation_probability",
        "daily": "temperature_2m_max,temperature_2m_min,weather_code",
        "timezone": "auto", "forecast_days": 5}).json()
    c = w["current"]
    hrs = [(dt.datetime.fromisoformat(t), round(tt), p) for t, tt, p in
           zip(w["hourly"]["time"], w["hourly"]["temperature_2m"],
               w["hourly"]["precipitation_probability"])]
    hrs = [h for h in hrs if h[0] >= now.replace(minute=0, second=0, microsecond=0)][:12:2]
    daily = [(dt.datetime.fromisoformat(d), round(hi), round(lo), code) for d, hi, lo, code in
             zip(w["daily"]["time"], w["daily"]["temperature_2m_max"],
                 w["daily"]["temperature_2m_min"], w["daily"]["weather_code"])]
    return {"temp": round(c["temperature_2m"]), "feels": round(c["apparent_temperature"]),
            "code": c["weather_code"], "humidity": c["relative_humidity_2m"],
            "wind": round(c["wind_speed_10m"]), "hourly": hrs, "daily": daily,
            "events": fetch_events(now) if ICS_URLS else None, "quote": pick_quote(now)}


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
    W, H = size
    s = W / 1072                          # scale everything off the PW3/4 layout
    S = lambda v: int(v * s)
    img = Image.new("L", (W, H), 255)
    d = ImageDraw.Draw(img)
    M = S(64)

    # header: date + time
    d.text((M, S(56)), DIAS[now.weekday()].upper(), font=f(FONT_B, S(34)), fill=0)
    d.text((M, S(104)), f"{now.day} de {MESES[now.month - 1]}", font=f(FONT_L, S(78)), fill=0)
    tstr = hora(now, True)
    tf = f(FONT, S(40))
    d.text((W - M - d.textlength(tstr, font=tf), S(64)), tstr, font=tf, fill=0)
    upd = "actualizado " + hora(now, True)
    sf = f(FONT, S(22))
    d.text((W - M - d.textlength(upd, font=sf), S(116)), upd, font=sf, fill=110)
    d.line([M, S(236), W - M, S(236)], fill=0, width=S(4))

    # current weather
    desc, kind = WMO.get(data["code"], ("—", "cloud"))
    icon(d, kind, M + S(120), S(390), S(120), w=S(6))
    unit = "°"
    d.text((M + S(290), S(270)), f"{data['temp']}{unit}", font=f(FONT_L, S(190)), fill=0)
    x2 = M + S(690)
    dfont = f(FONT_B, S(34))
    dlines = wrap(d, desc, dfont, W - M - x2)
    if len(dlines) > 2:
        dfont = f(FONT_B, S(28)); dlines = wrap(d, desc, dfont, W - M - x2)[:2]
    for i, line in enumerate(dlines):
        d.text((x2, S(300 + i * 40)), line, font=dfont, fill=0)
    dy = 40 * (len(dlines) - 1)
    small = f(FONT, S(28))
    for i, line in enumerate([f"Sensación {data['feels']}{unit}", f"Humedad {data['humidity']}%",
                              f"Viento {data['wind']} mph", PLACE]):
        d.text((x2, S(354 + dy + i * 40)), line, font=small, fill=60 if i == 3 else 0)

    # hourly strip
    y0 = S(560)
    colw = (W - 2 * M) / len(data["hourly"])
    for i, (t, temp, p) in enumerate(data["hourly"]):
        cx = M + colw * (i + 0.5)
        lab = hora(t)
        for txt, fnt, yy, col in [(lab, f(FONT, S(26)), y0, 80),
                                  (f"{temp}°", f(FONT_B, S(38)), y0 + S(40), 0)]:
            d.text((cx - d.textlength(txt, font=fnt) / 2, yy), txt, font=fnt, fill=col)
        # rain-chance bar
        bh = S(70)
        bx0, bx1 = cx - S(22), cx + S(22)
        by = y0 + S(100)
        d.rectangle([bx0, by, bx1, by + bh], outline=0, width=S(2))
        if p:
            d.rectangle([bx0, by + bh - bh * p / 100, bx1, by + bh], fill=0)
        pt = f"{p}%"
        d.text((cx - d.textlength(pt, font=f(FONT, S(22))) / 2, by + bh + S(8)), pt,
               font=f(FONT, S(22)), fill=80)
    d.line([M, S(800), W - M, S(800)], fill=0, width=S(2))

    # 5-day
    y1 = S(825)
    colw = (W - 2 * M) / len(data["daily"])
    for i, (day, hi, lo, code) in enumerate(data["daily"]):
        cx = M + colw * (i + 0.5)
        lab = "Hoy" if i == 0 else DIAS_CORTO[day.weekday()]
        fb = f(FONT_B, S(28))
        d.text((cx - d.textlength(lab, font=fb) / 2, y1), lab, font=fb, fill=0)
        icon(d, WMO.get(code, ("", "cloud"))[1], cx, y1 + S(95), S(52), w=S(3))
        hl = f"{hi}° / {lo}°"
        d.text((cx - d.textlength(hl, font=small) / 2, y1 + S(165)), hl, font=small, fill=0)
    d.line([M, S(1040), W - M, S(1040)], fill=0, width=S(2))

    # agenda
    y2 = S(1062)
    if data["events"] is None:          # no calendar connected: just the saying, bigger
        if data.get("quote"):
            qf = f(FONT_L, S(40))
            texto, _, autor = data["quote"].partition(" — ")
            lines = wrap(d, f"“{texto.strip()}”", qf, W - 2 * M)[:4]
            for i, l in enumerate(lines):
                d.text((M, y2 + S(30) + i * S(56)), l, font=qf, fill=40)
            if autor:
                af = f(FONT_B, S(28))
                d.text((W - M - d.textlength("— " + autor, font=af), y2 + S(40) + len(lines) * S(56)),
                       "— " + autor, font=af, fill=60)
        return img
    d.text((M, y2), "PRÓXIMO", font=f(FONT_B, S(26)), fill=0)
    ef, eb = f(FONT, S(32)), f(FONT_B, S(30))
    events = data["events"] or [("", "Nada programado")]
    for i, (when, what) in enumerate(events[:4]):
        yy = y2 + S(48) + i * S(52)
        d.text((M, yy), when, font=eb, fill=0)
        d.text((M + S(200), yy), what, font=ef, fill=0)

    # footer quote
    if data.get("quote"):
        qf = f(FONT_L, S(26))
        lines = wrap(d, f"“{data['quote']}”", qf, W - 2 * M)[:2]
        for i, l in enumerate(lines):
            d.text((M, H - S(110) + i * S(36)), l, font=qf, fill=60)
    return img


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
