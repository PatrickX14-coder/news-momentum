#!/usr/bin/env python3
"""
News Momentum – morgendlicher Nachrichten-Screener für Aktien.

Wertet öffentliche Schlagzeilen (Yahoo-Finance-RSS) der letzten Stunden aus,
bewertet sie mit einem einfachen Stimmungs-Lexikon (EN/DE) und zeigt die Aktien
mit dem stärksten positiven Nachrichten-Momentum als HTML-Bericht an.

WICHTIG: Das ist ein Informationswerkzeug, keine Anlageberatung. Ein positives
Nachrichtenbild sagt einen Tagesgewinn NICHT zuverlässig voraus; oft ist die
Nachricht beim Börsenstart bereits eingepreist.

Nur Python-Standardbibliothek (läuft mit dem Python 3 von macOS, ab 3.8).
"""

import datetime as dt
import email.utils
import http.cookiejar
import html
import json
import math
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor

APP_DIR = os.path.expanduser("~/Library/Application Support/NewsMomentum")
CONFIG_PATH = os.path.join(APP_DIR, "config.json")
REPORT_DIR = os.path.join(APP_DIR, "reports")

DEFAULT_CONFIG = {
    "lookback_hours": 18,
    "top_n": 10,
    "min_headlines": 2,
    # Beobachtungslisten nach Index (Yahoo-Symbole). Frei anpassbar in config.json.
    # Stand der DAX-Liste: Ende 2026; Indexänderungen bitte selbst nachtragen.
    "groups": {
        "DAX": [
            "ADS.DE", "AIR.DE", "ALV.DE", "BAS.DE", "BAYN.DE", "BEI.DE", "BMW.DE",
            "BNR.DE", "CBK.DE", "CON.DE", "DTG.DE", "DBK.DE", "DB1.DE", "DHL.DE",
            "DTE.DE", "EOAN.DE", "ENR.DE", "FRE.DE", "G1A.DE", "G24.DE", "HEI.DE",
            "HEN3.DE", "HNR1.DE", "HOT.DE", "IFX.DE", "MBG.DE", "MRK.DE", "MTX.DE",
            "MUV2.DE", "QIA.DE", "RHM.DE", "RWE.DE", "SAP.DE", "SHL.DE", "SIE.DE",
            "SRT3.DE", "SY1.DE", "VNA.DE", "VOW3.DE", "ZAL.DE",
        ],
        "NASDAQ": [
            "AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META", "TSLA", "AVGO", "COST",
            "NFLX", "AMD", "PLTR", "ADBE", "CSCO", "PEP", "TMUS", "INTC", "QCOM",
            "TXN", "AMGN", "ISRG", "INTU", "BKNG", "MU", "AMAT", "LRCX", "PANW",
            "ADI", "GILD", "CMCSA", "HON", "SBUX", "MRVL", "CRWD", "ABNB", "PYPL",
            "ASML", "ARM", "COIN", "SMCI", "MRNA",
        ],
        # nur in der Gesamtliste
        "Weitere": ["JPM", "BAC", "XOM", "LLY", "PFE", "UBER", "DIS"],
    },
}

VIEWS = [("all", "Alle Werte (Gesamt)", None), ("dax", "DAX", "DAX"), ("nasdaq", "NASDAQ", "NASDAQ")]

POSITIVE = {
    # Englisch
    "beat", "beats", "tops", "surge", "surges", "soar", "soars", "jump", "jumps",
    "rally", "rallies", "record", "upgrade", "upgraded", "raises", "raised",
    "boost", "boosts", "strong", "growth", "profit", "wins", "win", "approval",
    "approved", "partnership", "deal", "buyback", "outperform", "bullish",
    "gain", "gains", "rise", "rises", "higher", "breakthrough", "expands",
    "exceeds", "optimistic", "upbeat", "accelerates", "contract", "award",
    # Deutsch
    "steigt", "steigen", "plus", "gewinn", "gewinne", "rekord", "hochgestuft",
    "kaufempfehlung", "übertrifft", "erhöht", "anhebung", "auftrag", "zulassung",
    "wachstum", "stark", "starke", "kurssprung", "aufwärts", "zuversichtlich",
}
NEGATIVE = {
    # Englisch
    "miss", "misses", "plunge", "plunges", "drop", "drops", "fall", "falls",
    "slump", "slumps", "sink", "sinks", "downgrade", "downgraded", "cut", "cuts",
    "lawsuit", "probe", "investigation", "recall", "weak", "loss", "losses",
    "warning", "warns", "bearish", "underperform", "decline", "declines",
    "lower", "layoffs", "fraud", "fine", "fined", "halt", "delay", "delayed",
    "tumble", "tumbles", "concern", "concerns", "risk", "sell-off", "selloff",
    # Deutsch
    "fällt", "fallen", "minus", "verlust", "verluste", "abgestuft", "warnung",
    "senkt", "gesenkt", "klage", "rückruf", "schwach", "schwache", "einbruch",
    "kurssturz", "stellenabbau", "ermittlungen", "abwärts",
}
STRONG = {"beat", "beats", "upgrade", "upgraded", "downgrade", "downgraded",
          "approval", "approved", "fraud", "plunge", "plunges", "soar", "soars",
          "hochgestuft", "abgestuft", "kurssturz", "kurssprung", "rekord", "record"}

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) NewsMomentum/1.0"


def load_config():
    os.makedirs(APP_DIR, exist_ok=True)
    if not os.path.exists(CONFIG_PATH):
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(DEFAULT_CONFIG, f, indent=2, ensure_ascii=False)
        return dict(DEFAULT_CONFIG)
    with open(CONFIG_PATH, encoding="utf-8") as f:
        cfg = json.load(f)
    cfg.pop("watchlist", None)          # alte Version (vor 2.2), ersetzt durch "groups"
    merged = dict(DEFAULT_CONFIG)
    merged.update(cfg)
    return merged


def http_get(url, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def fetch_headlines(symbol, since):
    url = ("https://feeds.finance.yahoo.com/rss/2.0/headline?s="
           + urllib.parse.quote(symbol) + "&region=US&lang=en-US")
    items = []
    try:
        root = ET.fromstring(http_get(url))
    except Exception:
        return items
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        desc = (it.findtext("description") or "").strip()
        pub = it.findtext("pubDate")
        try:
            when = email.utils.parsedate_to_datetime(pub) if pub else None
        except Exception:
            when = None
        if when is None or when < since:
            continue
        items.append({"title": title, "link": link, "desc": desc, "when": when})
    return items


def _chart(symbol, rng, interval):
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/"
           + urllib.parse.quote(symbol) + "?range=%s&interval=%s" % (rng, interval))
    res = json.loads(http_get(url))["chart"]["result"][0]
    ts = res.get("timestamp") or []
    cl = res["indicators"]["quote"][0].get("close") or []
    pts = [(t, c) for t, c in zip(ts, cl) if c is not None]
    return res["meta"], pts


def fetch_daily(symbol):
    """Tageskurse eines Jahres: letzter Schluss, Vortagesveränderung, übliche
    Tagesschwankung (3 Monate) und Trendkennzahlen (3/12 Monate, 200-Tage-Linie)."""
    out = {"name": symbol, "last": None, "chg": None, "cur": "", "sigma": None,
           "r3m": None, "r12m": None, "vs200": None}
    try:
        meta, daily = _chart(symbol, "1y", "1d")
    except Exception:
        return out
    out["name"] = meta.get("shortName") or meta.get("longName") or symbol
    out["cur"] = meta.get("currency", "")
    closes = [c for _, c in daily]
    if not closes:
        return out
    last = closes[-1]
    out["last"] = last
    if len(closes) >= 2:
        out["chg"] = (last / closes[-2] - 1) * 100
    recent = closes[-64:]
    rets = [recent[i] / recent[i - 1] - 1 for i in range(1, len(recent))]
    if len(rets) >= 10:
        m = sum(rets) / len(rets)
        out["sigma"] = math.sqrt(sum((x - m) ** 2 for x in rets) / (len(rets) - 1))
    if len(closes) > 63:
        out["r3m"] = last / closes[-64] - 1
    if len(closes) > 200:
        out["r12m"] = last / closes[0] - 1
        out["vs200"] = last / (sum(closes[-200:]) / 200) - 1
    return out


def fetch_hourly(symbol):
    try:
        return _chart(symbol, "5d", "60m")[1]
    except Exception:
        return []


# --- Yahoo-Sitzung (Cookie + Prüfcode "crumb") für die Kennzahlen -------------
_CJ = http.cookiejar.CookieJar()
_OPENER = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(_CJ))
_CRUMB = {"value": None}
_CRUMB_LOCK = threading.Lock()


def _open(url, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    return _OPENER.open(req, timeout=timeout)


def yahoo_crumb(renew=False):
    with _CRUMB_LOCK:
        if _CRUMB["value"] is None or renew:
            _CRUMB["value"] = ""
            for cookie_url in ("https://fc.yahoo.com", "https://finance.yahoo.com/"):
                try:
                    _open(cookie_url, timeout=10).read()
                except Exception:
                    pass  # fc.yahoo.com antwortet mit 404, setzt aber das Cookie
                try:
                    crumb = _open("https://query1.finance.yahoo.com/v1/test/getcrumb",
                                  timeout=10).read().decode("utf-8").strip()
                    if crumb and "<" not in crumb and len(crumb) < 40:
                        _CRUMB["value"] = crumb
                        break
                except Exception:
                    continue
        return _CRUMB["value"]


def _raw(d, key):
    v = (d or {}).get(key)
    if isinstance(v, dict):
        v = v.get("raw")
    return v if isinstance(v, (int, float)) else None


def fetch_fundamentals(symbol):
    """KGV, KUV, Gewinnmarge, Eigenkapitalrendite, Verschuldung. Fehlende Werte = None."""
    out = {"pe": None, "loss": False, "ps": None, "margin": None, "roe": None, "de": None}
    for attempt in range(3):
        crumb = yahoo_crumb(renew=attempt == 1)
        if not crumb:
            return out
        url = ("https://query2.finance.yahoo.com/v10/finance/quoteSummary/"
               + urllib.parse.quote(symbol)
               + "?modules=summaryDetail,financialData,defaultKeyStatistics&crumb="
               + urllib.parse.quote(crumb))
        try:
            data = json.loads(_open(url).read())
            res = data["quoteSummary"]["result"][0]
            break
        except urllib.error.HTTPError as e:
            if e.code == 429:
                time.sleep(2 + attempt * 2)
            continue
        except Exception:
            return out
    else:
        return out
    sd, fd, ks = res.get("summaryDetail"), res.get("financialData"), res.get("defaultKeyStatistics")
    out["pe"] = _raw(sd, "trailingPE")
    eps = _raw(ks, "trailingEps")
    if out["pe"] is None and eps is not None and eps < 0:
        out["loss"] = True
    out["ps"] = _raw(sd, "priceToSalesTrailing12Months")
    out["margin"] = _raw(fd, "profitMargins")
    out["roe"] = _raw(fd, "returnOnEquity")
    out["de"] = _raw(fd, "debtToEquity")
    return out


# --- Kennzahlen-Bewertung ------------------------------------------------------
CATEGORIES = [("val", "Bewertung"), ("qual", "Qualität"), ("trend", "Trend"), ("news", "Nachrichten")]


def percentiles(values, higher_is_better):
    """values: {symbol: zahl oder None} -> {symbol: 0..100}; None bleibt None."""
    have = [(v, k) for k, v in values.items() if v is not None]
    out = {k: None for k in values}
    if len(have) < 3:
        return out
    have.sort(key=lambda t: t[0], reverse=not higher_is_better)
    # schlechtester Wert zuerst -> 0, bester -> 100; Gleichstände gemittelt
    n = len(have)
    i = 0
    while i < n:
        j = i
        while j + 1 < n and have[j + 1][0] == have[i][0]:
            j += 1
        score = 100.0 * ((i + j) / 2) / (n - 1)
        for t in range(i, j + 1):
            out[have[t][1]] = score
        i = j + 1
    return out


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def score_universe(symbols, fund, daily, analysed):
    """Bewertet die Aktien relativ zueinander. Liefert sortierte Liste von dicts."""
    big = 10 ** 9
    pe = {s: (big if fund[s]["loss"] else (fund[s]["pe"] if fund[s]["pe"] and fund[s]["pe"] > 0 else None))
          for s in symbols}
    p = {
        "pe": percentiles(pe, False),
        "ps": percentiles({s: fund[s]["ps"] for s in symbols}, False),
        "margin": percentiles({s: fund[s]["margin"] for s in symbols}, True),
        "roe": percentiles({s: fund[s]["roe"] for s in symbols}, True),
        "de": percentiles({s: fund[s]["de"] for s in symbols}, False),
        "r3m": percentiles({s: daily[s]["r3m"] for s in symbols}, True),
        "r12m": percentiles({s: daily[s]["r12m"] for s in symbols}, True),
        "vs200": percentiles({s: daily[s]["vs200"] for s in symbols}, True),
        "news": percentiles({s: analysed[s]["momentum"] for s in symbols}, True),
    }
    rows = []
    for s in symbols:
        cat = {
            "val": _mean([p["pe"][s], p["ps"][s]]),
            "qual": _mean([p["margin"][s], p["roe"][s], p["de"][s]]),
            "trend": _mean([p["r3m"][s], p["r12m"][s], p["vs200"][s]]),
            "news": p["news"][s],
        }
        available = [c for c in cat.values() if c is not None]
        if len(available) < 2:
            continue  # zu wenige Daten für eine faire Einordnung
        rows.append({"symbol": s, "cat": cat, "total": sum(available) / len(available),
                     "missing": 4 - len(available)})
    rows.sort(key=lambda r: -r["total"])
    return rows


PHRASES = {
    "val": ("günstig bewertet", "hoch bewertet"),
    "qual": ("hohe Profitabilität", "schwache Profitabilität"),
    "trend": ("starker Kurstrend", "schwacher Kurstrend"),
    "news": ("positives Nachrichtenbild", "negatives Nachrichtenbild"),
}


def summary_sentence(cat):
    good = [PHRASES[k][0] for k, _ in CATEGORIES if cat.get(k) is not None and cat[k] >= 67]
    bad = [PHRASES[k][1] for k, _ in CATEGORIES if cat.get(k) is not None and cat[k] <= 33]
    if good and bad:
        txt = ", ".join(good) + ", aber " + ", ".join(bad)
    elif good:
        txt = ", ".join(good)
    elif bad:
        txt = ", ".join(bad)
    else:
        txt = "in allen Kategorien im Mittelfeld"
    return txt[0].upper() + txt[1:] + "."


def build_chart_svg(q, headlines):
    """Kursverlauf der letzten 5 Handelstage (Stundenkurse) mit Markierungen der
    Schlagzeilen, rechts daneben das übliche Schwankungsband für einen Tag
    (±1σ und ±2σ der bisherigen Tagesrenditen). Das Band ist keine Prognose."""
    series = q.get("series") or []
    if len(series) < 2:
        return "<p class='chartnote'>Keine Kursdaten verfügbar.</p>"
    W, H = 760, 180
    x0, x1, xb = 56, 610, 720          # Verlauf von x0 bis x1, Band bis xb
    yt, yb = 14, H - 26
    prices = [c for _, c in series]
    last = prices[-1]
    sigma = q.get("sigma")
    lo, hi = min(prices), max(prices)
    if sigma:
        lo = min(lo, last * (1 - 2 * sigma))
        hi = max(hi, last * (1 + 2 * sigma))
    pad = (hi - lo) * 0.05 or last * 0.01
    lo, hi = lo - pad, hi + pad

    def X(i):
        return x0 + (x1 - x0) * i / (len(series) - 1)

    def Y(p):
        return yb - (yb - yt) * (p - lo) / (hi - lo)

    parts = ['<svg class="chart" viewBox="0 0 %d %d" xmlns="http://www.w3.org/2000/svg">' % (W, H)]
    # Gitter + Achsenbeschriftung
    for k in range(4):
        p = lo + (hi - lo) * (k + 0.5) / 4
        parts.append('<line class="grid" x1="%d" x2="%d" y1="%.1f" y2="%.1f"/>' % (x0, xb, Y(p), Y(p)))
        parts.append('<text class="ax" x="%d" y="%.1f" text-anchor="end">%.2f</text>' % (x0 - 6, Y(p) + 4, p))
    # Tagesgrenzen
    prev_day = None
    for i, (t, _) in enumerate(series):
        day = dt.datetime.fromtimestamp(t).strftime("%d.%m.")
        if day != prev_day:
            parts.append('<line class="day" x1="%.1f" x2="%.1f" y1="%d" y2="%d"/>' % (X(i), X(i), yt, yb))
            parts.append('<text class="ax" x="%.1f" y="%d">%s</text>' % (X(i) + 3, H - 8, day))
            prev_day = day
    # Schlagzeilen-Markierungen
    times = [t for t, _ in series]
    for h in headlines[:8]:
        ht = h["when"].timestamp()
        idx = 0
        for i, t in enumerate(times):
            if t <= ht:
                idx = i
        if ht < times[0]:
            continue
        cls = "mpos" if h["score"] > 0 else ("mneg" if h["score"] < 0 else "mneu")
        parts.append('<line class="%s" x1="%.1f" x2="%.1f" y1="%d" y2="%d"><title>%s</title></line>' % (
            cls, X(idx), X(idx), yt, yb, html.escape(h["title"])))
    # Kursverlauf
    pts = " ".join("%.1f,%.1f" % (X(i), Y(p)) for i, p in enumerate(prices))
    parts.append('<polyline class="price" points="%s"/>' % pts)
    parts.append('<circle class="dot" cx="%.1f" cy="%.1f" r="3"/>' % (X(len(prices) - 1), Y(last)))
    # Schwankungsband
    if sigma:
        for mult, cls in ((2, "band2"), (1, "band1")):
            parts.append('<polygon class="%s" points="%.1f,%.1f %d,%.1f %d,%.1f"/>' % (
                cls, x1, Y(last), xb, Y(last * (1 + mult * sigma)), xb, Y(last * (1 - mult * sigma))))
        parts.append('<line class="mid" x1="%d" x2="%d" y1="%.1f" y2="%.1f"/>' % (x1, xb, Y(last), Y(last)))
        parts.append('<text class="ax" x="%d" y="%.1f">+%.1f %%</text>' % (xb + 4, Y(last * (1 + sigma)) + 4, sigma * 100))
        parts.append('<text class="ax" x="%d" y="%.1f">−%.1f %%</text>' % (xb + 4, Y(last * (1 - sigma)) + 4, sigma * 100))
        parts.append('<text class="ax" x="%d" y="%d">übliche Tagesschwankung</text>' % (x1 + 4, H - 8))
    parts.append("</svg>")
    note = ("Stundenkurse der letzten 5 Handelstage · senkrechte Linien = Schlagzeilen "
            "(grün positiv, rot negativ; Maus darüber zeigt den Titel)")
    if sigma:
        note += (" · Band rechts: so stark schwankte die Aktie in den letzten 3 Monaten an "
                 "einem Tag (dunkel ±1σ ≈ 2 von 3 Tagen, hell ±2σ ≈ 19 von 20 Tagen). "
                 "<b>Keine Prognose</b> – die Richtung ist offen.")
    return "".join(parts) + "<p class='chartnote'>%s</p>" % note


WORD = re.compile(r"[a-zäöüß\-]+")


def score_text(text):
    s = 0.0
    for w in WORD.findall(text.lower()):
        weight = 2.0 if w in STRONG else 1.0
        if w in POSITIVE:
            s += weight
        elif w in NEGATIVE:
            s -= weight
    return s


def analyse(symbol, since):
    heads = fetch_headlines(symbol, since)
    seen, uniq = set(), []
    for h in heads:
        key = h["title"].lower()[:80]
        if key not in seen:
            seen.add(key)
            h["score"] = score_text(h["title"] + " " + h["desc"])
            uniq.append(h)
    n = len(uniq)
    sentiment = sum(h["score"] for h in uniq) / n if n else 0.0
    positive_share = (sum(1 for h in uniq if h["score"] > 0) / n) if n else 0.0
    # Momentum: Stimmung × Nachrichtenmenge (gedämpft)
    momentum = sentiment * math.log1p(n)
    return {"symbol": symbol, "n": n, "sentiment": sentiment,
            "pos_share": positive_share, "momentum": momentum,
            "headlines": sorted(uniq, key=lambda h: -h["score"])}


def build_rows(results, quotes):
    rows = []
    for i, r in enumerate(results, 1):
        q = quotes.get(r["symbol"], {})
        chg = q.get("chg")
        chg_s = "–" if chg is None else ("%+.2f %%" % chg)
        chg_cls = "" if chg is None else ("pos" if chg >= 0 else "neg")
        last = q.get("last")
        last_s = "–" if last is None else ("%.2f %s" % (last, q.get("cur", "")))
        heads = "".join(
            '<li><span class="%s">%+.0f</span> <a href="%s">%s</a> <small>%s</small></li>' % (
                "pos" if h["score"] > 0 else ("neg" if h["score"] < 0 else "neu"),
                h["score"], html.escape(h["link"]), html.escape(h["title"]),
                h["when"].astimezone().strftime("%d.%m. %H:%M"))
            for h in r["headlines"][:4])
        rows.append(
            "<tbody class='item' data-search='%s' data-momentum='%.4f' data-n='%d' data-chg='%s'>" % (
                html.escape((r["symbol"] + " " + q.get("name", "")).lower(), quote=True),
                r["momentum"], r["n"], "" if chg is None else "%.4f" % chg) +
            "<tr><td class='rank'>%d</td><td><b>%s</b><br><small>%s</small></td><td>%.2f</td>"
            "<td>%d</td><td>%.0f %%</td><td>%s</td><td class='%s'>%s</td>"
            "<td><ul>%s</ul></td></tr>"
            "<tr class='chartrow'><td></td><td colspan=7><details><summary>Grafik</summary>"
            "%s</details></td></tr></tbody>" % (
                i, html.escape(r["symbol"]), html.escape(q.get("name", "")),
                r["momentum"], r["n"], r["pos_share"] * 100, last_s, chg_cls, chg_s, heads,
                build_chart_svg(q, r["headlines"])))
    return "\n".join(rows) or "<tbody><tr><td colspan=8>Keine ausreichenden Nachrichten gefunden.</td></tr></tbody>"


def _fmt(v, kind):
    if v is None:
        return "–"
    if kind == "pct":
        return "%+.1f %%" % (v * 100)
    if kind == "pct0":
        return "%.1f %%" % (v * 100)
    if kind == "x":
        return "%.1f" % v
    return str(v)


def _scorecell(v):
    if v is None:
        return "<td class='sc na'>–</td>"
    cls = "hi" if v >= 67 else ("lo" if v <= 33 else "mid")
    return ("<td class='sc'><div class='bar'><span class='%s' style='width:%d%%'></span></div>"
            "<b>%d</b></td>" % (cls, max(3, int(v)), int(round(v))))


def build_score_rows(rows, daily, fund, analysed):
    out = []
    for i, r in enumerate(rows, 1):
        s = r["symbol"]
        d, f, a = daily[s], fund[s], analysed[s]
        pe = "Verlust" if f["loss"] else _fmt(f["pe"], "x")
        details = (
            "<table class='kz'><tr><th>Bewertung</th><th>Qualität</th><th>Trend</th><th>Nachrichten</th></tr>"
            "<tr><td>KGV %s<br>KUV %s</td>"
            "<td>Gewinnmarge %s<br>Eigenkapitalrendite %s<br>Verschuldung (FK/EK) %s</td>"
            "<td>3 Monate %s<br>12 Monate %s<br>zur 200-Tage-Linie %s</td>"
            "<td>%d Meldungen<br>Momentum %.2f</td></tr></table>"
            "<p class='chartnote'>Punkte 0–100 = Platz im Vergleich zu den anderen Werten dieser Liste "
            "(100 = bester Wert der Liste).%s</p>" % (
                pe, _fmt(f["ps"], "x"),
                _fmt(f["margin"], "pct0"), _fmt(f["roe"], "pct0"),
                "–" if f["de"] is None else "%.0f %%" % f["de"],
                _fmt(d["r3m"], "pct"), _fmt(d["r12m"], "pct"), _fmt(d["vs200"], "pct"),
                a["n"], a["momentum"],
                " Fehlende Kennzahlen sind nicht eingerechnet." if r["missing"] or None in (
                    f["pe"], f["ps"], f["margin"], f["roe"], f["de"]) else ""))
        def _d(v):
            return "" if v is None else "%.4f" % v
        out.append(
            "<tbody class='item' data-search='%s' data-total='%s' data-val='%s' data-qual='%s' "
            "data-trend='%s' data-news='%s' data-margin='%s' data-roe='%s'>" % (
                html.escape((s + " " + d.get("name", "")).lower(), quote=True),
                _d(r["total"]), _d(r["cat"]["val"]), _d(r["cat"]["qual"]), _d(r["cat"]["trend"]),
                _d(r["cat"]["news"]), _d(f["margin"]), _d(f["roe"])) +
            "<tr><td class='rank'>%d</td><td><b>%s</b><br><small>%s</small></td>%s%s%s%s%s"
            "<td class='sum'>%s</td></tr>"
            "<tr class='chartrow'><td></td><td colspan=7><details><summary>Kennzahlen</summary>%s"
            "</details></td></tr></tbody>" % (
                i, html.escape(s), html.escape(d.get("name", "")),
                _scorecell(r["total"]), _scorecell(r["cat"]["val"]), _scorecell(r["cat"]["qual"]),
                _scorecell(r["cat"]["trend"]), _scorecell(r["cat"]["news"]),
                html.escape(summary_sentence(r["cat"])), details))
    return "\n".join(out) or "<tbody><tr><td colspan=8>Keine ausreichenden Daten gefunden.</td></tr></tbody>"


def build_report(news_views, score_views, quotes, daily, fund, analysed, cfg, now):
    nav, sections = [], []
    first = True
    nav.append("<h3>Nachrichten-Momentum</h3>")
    for k, lbl, res, n in news_views:
        key = "news-" + k
        nav.append('<button data-view="%s">%s</button>' % (key, html.escape(lbl)))
        sections.append(
            '<section class="view" data-view="%s"%s><h2>Nachrichten-Momentum · %s</h2>'
            '<div class="meta">%d Werte geprüft · Top %d nach positiven und zahlreichen Schlagzeilen</div>'
            '<table><thead><tr><th>#</th><th>Aktie</th><th>Momentum</th><th>Meldungen</th><th>positiv</th>'
            '<th>Letzter Schluss</th><th>Vortag</th><th>Top-Schlagzeilen</th></tr></thead>%s</table>'
            '<p class="empty" hidden>Keine Aktie passt zur Suche.</p></section>' % (
                key, "" if first else " hidden", html.escape(lbl), n, len(res), build_rows(res, quotes)))
        first = False
    nav.append("<h3>Kennzahlen-Bewertung</h3>")
    for k, lbl, rows, n in score_views:
        key = "score-" + k
        nav.append('<button data-view="%s">%s</button>' % (key, html.escape(lbl)))
        sections.append(
            '<section class="view" data-view="%s" hidden><h2>Kennzahlen-Bewertung · %s</h2>'
            '<div class="meta">%d Werte bewertet · Rangfolge nach dem Durchschnitt der vier Kategorien. '
            'Eine Kennzahlen-Rangfolge ist <b>keine Kauf- oder Verkaufsempfehlung</b> und sagt nichts über '
            'den Kurs am nächsten Tag.</div>'
            '<table><thead><tr><th>#</th><th>Aktie</th><th>Gesamt</th><th>Bewertung</th><th>Qualität</th>'
            '<th>Trend</th><th>Nachrichten</th><th>Einordnung</th></tr></thead>%s</table>'
            '<p class="empty" hidden>Keine Aktie passt zur Suche.</p></section>' % (
                key, html.escape(lbl), len(rows), build_score_rows(rows, daily, fund, analysed)))
    return """<!DOCTYPE html><html lang="de"><head><meta charset="utf-8">
<title>News Momentum %(date)s</title><style>
body{font:14px -apple-system,Helvetica,sans-serif;margin:0;color:#222;background:#fafafa}
.layout{display:flex;min-height:100vh}
aside{width:190px;flex:none;background:#f0f0f2;border-right:1px solid #ddd;padding:18px 10px;position:sticky;top:0;height:100vh;box-sizing:border-box}
aside h3{font-size:11px;text-transform:uppercase;letter-spacing:.04em;color:#888;margin:16px 8px 6px}
aside h3:first-child{margin-top:0}
aside button{display:block;width:100%%;text-align:left;font:inherit;border:0;background:none;padding:6px 10px;border-radius:6px;cursor:pointer;color:#222}
aside button:hover{background:#e3e3e8} aside button.active{background:#1a56c4;color:#fff}
main{flex:1;min-width:0;padding:22px 24px}
h1{font-size:22px;margin:0 0 4px} h2{font-size:17px;margin:4px 0 4px}
.note{background:#fff4d6;border:1px solid #e8c96b;padding:10px 14px;border-radius:8px;margin:14px 0}
.meta{font-size:12px;color:#777;margin:0 0 8px}
.toolbar{display:flex;align-items:center;gap:10px;margin:0 0 14px;flex-wrap:wrap}
.toolbar input{font:inherit;padding:6px 10px;border:1px solid #c8c8c8;border-radius:8px;width:280px;background:#fff}
.toolbar label{color:#666;font-size:13px}
.toolbar select{font:inherit;padding:5px 8px;border:1px solid #c8c8c8;border-radius:8px;background:#fff}
.empty{color:#888;padding:12px 4px}
table{border-collapse:collapse;width:100%%;background:#fff} th,td{border-bottom:1px solid #e5e5e5;padding:8px;vertical-align:top;text-align:left}
th{background:#f0f0f0} ul{margin:0;padding-left:16px} li{margin:2px 0}
.pos{color:#0a7d32;font-weight:600} .neg{color:#b3261e;font-weight:600} .neu{color:#777}
a{color:#1a56c4;text-decoration:none} small{color:#777}
td.sc{white-space:nowrap;min-width:84px} td.sc b{font-size:12px;margin-left:6px}
.bar{display:inline-block;width:52px;height:7px;background:#e6e6e6;border-radius:4px;vertical-align:middle;overflow:hidden}
.bar span{display:block;height:100%%;border-radius:4px}
.bar .hi{background:#1fa971} .bar .mid{background:#e0a43a} .bar .lo{background:#d9534f}
td.na{color:#aaa} td.sum{color:#444;max-width:260px}
table.kz{width:auto;margin:4px 0;font-size:12px} table.kz th,table.kz td{padding:4px 12px 4px 0;background:none;border:0}
tr.chartrow td{border-bottom:2px solid #d5d5d5;padding-top:0}
details summary{display:inline-block;cursor:pointer;list-style:none;font-size:12px;padding:2px 10px;
border:1px solid #c8c8c8;border-radius:12px;color:#1a56c4;background:#f5f8ff;user-select:none}
details summary::-webkit-details-marker{display:none}
details summary::before{content:"▸ ";} details[open] summary::before{content:"▾ ";}
details[open] summary{margin-bottom:6px}
.chart{width:100%%;max-width:820px;height:auto;display:block}
.chart .grid{stroke:#ececec} .chart .day{stroke:#d8d8d8;stroke-dasharray:2 3}
.chart .ax{font-size:10px;fill:#888}
.chart .price{fill:none;stroke:#1a56c4;stroke-width:1.8;stroke-linejoin:round}
.chart .dot{fill:#1a56c4} .chart .mid{stroke:#1a56c4;stroke-dasharray:3 3;opacity:.6}
.chart .band1{fill:#1a56c4;opacity:.22} .chart .band2{fill:#1a56c4;opacity:.09}
.chart .mpos{stroke:#0a7d32;stroke-width:1.5;opacity:.7} .chart .mneg{stroke:#b3261e;stroke-width:1.5;opacity:.7}
.chart .mneu{stroke:#999;stroke-width:1;opacity:.6}
.chartnote{font-size:11px;color:#777;margin:2px 0 6px}
@media (prefers-color-scheme:dark){body{background:#1e1e1e;color:#ddd}table{background:#262626}th{background:#333}td,th{border-color:#3a3a3a}.note{background:#3a3220;border-color:#6b5a2a}a{color:#7aa7ff}
.toolbar input,.toolbar select{background:#2a2a2a;color:#ddd;border-color:#444}
aside{background:#252528;border-color:#333} aside button{color:#ddd} aside button:hover{background:#333} aside button.active{background:#3d6fe0}
.bar{background:#3a3a3a} td.sum{color:#bbb} table.kz th,table.kz td{background:none}
.chart .grid{stroke:#333}.chart .day{stroke:#444}.chart .price,.chart .mid{stroke:#7aa7ff}.chart .dot{fill:#7aa7ff}.chart .band1,.chart .band2{fill:#7aa7ff}tr.chartrow td{border-color:#444}details summary{background:#26324a;border-color:#3d4d6e;color:#7aa7ff}}
</style></head><body><div class="layout">
<aside>%(nav)s</aside>
<main>
<h1>News Momentum – %(date)s</h1>
<small>Stand %(time)s · Nachrichten der letzten %(hours)d Std.</small>
<div class="note"><b>Kein Anlagerat.</b> Beide Ansichten ordnen Aktien nur nach öffentlichen Daten:
Schlagzeilen bzw. Kennzahlen im Vergleich zu den anderen Werten der Liste. Das sagt den Kursverlauf
nicht zuverlässig voraus. Prüfe die Daten selbst, bevor du handelst.</div>
<div class="toolbar">
  <input id="q" type="search" placeholder="Aktie suchen (Name oder Kürzel) …" autocomplete="off">
  <label for="sort">Sortieren nach</label>
  <select id="sort"></select>
</div>
%(sections)s
</main></div>
<script>
(function(){
  var buttons=document.querySelectorAll('aside button');
  var q=document.getElementById('q'), sortSel=document.getElementById('sort');
  var SORTS={
    news:[['momentum','Nachrichten-Momentum'],['n','Anzahl Meldungen'],['chg','Veränderung zum Vortag']],
    score:[['total','Gesamtpunkte'],['qual','Qualität (Profitabilität, Bilanz)'],
           ['margin','Profitabilität: Gewinnmarge'],['roe','Profitabilität: Eigenkapitalrendite'],
           ['val','Bewertung (günstig zuerst)'],['trend','Kurstrend'],['news','Nachrichtenbild']]
  };
  var current=null;
  function kind(v){return v.indexOf('score-')===0?'score':'news';}
  function fillSorts(k){
    var keep=sortSel.value;
    sortSel.innerHTML=SORTS[k].map(function(o){return '<option value="'+o[0]+'">'+o[1]+'</option>';}).join('');
    if(SORTS[k].some(function(o){return o[0]===keep;})){sortSel.value=keep;}
  }
  function apply(){
    var sec=document.querySelector('.view[data-view="'+current+'"]'); if(!sec){return;}
    var table=sec.querySelector('table'), items=[].slice.call(sec.querySelectorAll('tbody.item'));
    var key=sortSel.value, term=(q.value||'').trim().toLowerCase();
    items.sort(function(a,b){
      var x=a.dataset[key], y=b.dataset[key];
      var xn=(x===''||x===undefined)?-Infinity:parseFloat(x), yn=(y===''||y===undefined)?-Infinity:parseFloat(y);
      return yn-xn;
    });
    var shown=0;
    items.forEach(function(it){
      table.appendChild(it);
      var ok=!term||it.dataset.search.indexOf(term)>=0;
      it.hidden=!ok;
      if(ok){shown++; var r=it.querySelector('td.rank'); if(r){r.textContent=shown;}}
    });
    var empty=sec.querySelector('.empty'); if(empty){empty.hidden=!(items.length&&shown===0);}
  }
  function show(v){
    var found=false;
    document.querySelectorAll('.view').forEach(function(s){var on=s.dataset.view===v;s.hidden=!on;found=found||on;});
    if(!found){return false;}
    current=v;
    buttons.forEach(function(b){b.classList.toggle('active',b.dataset.view===v);});
    fillSorts(kind(v));
    try{localStorage.setItem('nm-view2',v);}catch(e){}
    apply();
    window.scrollTo(0,0);
    return true;
  }
  buttons.forEach(function(b){b.addEventListener('click',function(){show(b.dataset.view);});});
  q.addEventListener('input',apply);
  sortSel.addEventListener('change',apply);
  var saved=null; try{saved=localStorage.getItem('nm-view2');}catch(e){}
  if(!(saved&&show(saved))){show(buttons[0].dataset.view);}
})();
</script>
</body></html>""" % {
        "date": now.strftime("%d.%m.%Y"), "time": now.strftime("%H:%M"),
        "hours": cfg["lookback_hours"], "nav": "".join(nav), "sections": "".join(sections)}


def notify(title, text):
    script = 'display notification %s with title %s' % (
        json.dumps(text), json.dumps(title))
    try:
        subprocess.run(["osascript", "-e", script], check=False, timeout=10)
    except Exception:
        pass


def main():
    cfg = load_config()
    now = dt.datetime.now().astimezone()
    since = now - dt.timedelta(hours=cfg["lookback_hours"])
    groups = cfg["groups"]
    syms = []
    for lst in groups.values():
        for sym in lst:
            if sym not in syms:
                syms.append(sym)

    with ThreadPoolExecutor(max_workers=12) as ex:
        analysed = dict(zip(syms, ex.map(lambda s: analyse(s, since), syms)))

    def rank(symbols):
        res = [analysed[x] for x in symbols
               if analysed[x]["n"] >= cfg["min_headlines"] and analysed[x]["momentum"] > 0]
        res.sort(key=lambda r: -r["momentum"])
        return res[: cfg["top_n"]]

    views = []
    for key, label, group in VIEWS:
        members = syms if group is None else groups.get(group, [])
        if group is not None and not members:
            continue
        views.append((key, label, rank(members), len(members)))
    top = views[0][2]

    with ThreadPoolExecutor(max_workers=12) as ex:
        daily = dict(zip(syms, ex.map(fetch_daily, syms)))
    with ThreadPoolExecutor(max_workers=4) as ex:
        fund = dict(zip(syms, ex.map(fetch_fundamentals, syms)))

    need = sorted({r["symbol"] for _, _, res, _ in views for r in res})
    with ThreadPoolExecutor(max_workers=12) as ex:
        hourly = dict(zip(need, ex.map(fetch_hourly, need)))
    quotes = {}
    for sym in need:
        q = dict(daily[sym])
        q["series"] = hourly.get(sym, [])
        quotes[sym] = q

    score_views = []
    for key, label, group in VIEWS:
        members = syms if group is None else groups.get(group, [])
        if group is not None and not members:
            continue
        score_views.append((key, label, score_universe(members, fund, daily, analysed), len(members)))

    os.makedirs(REPORT_DIR, exist_ok=True)
    path = os.path.join(REPORT_DIR, "report-%s.html" % now.strftime("%Y-%m-%d"))
    with open(path, "w", encoding="utf-8") as f:
        f.write(build_report(views, score_views, quotes, daily, fund, analysed, cfg, now))

    if "--notify" in sys.argv:
        if top:
            notify("News Momentum", "Top heute: " + ", ".join(r["symbol"] for r in top[:3]))
        else:
            notify("News Momentum", "Heute keine Werte mit klar positivem Nachrichtenbild.")
    if "--no-open" not in sys.argv:
        subprocess.run(["open", path], check=False)
    print(path)


if __name__ == "__main__":
    main()
