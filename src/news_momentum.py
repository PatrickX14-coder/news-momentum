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
import html
import json
import math
import os
import re
import subprocess
import sys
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


def fetch_quote(symbol):
    """Kursdaten als Kontext (keine Prognose):
    - letzter Schluss und Veränderung zum Vortag
    - Stundenkurse der letzten 5 Handelstage (für die Grafik)
    - typische Tagesschwankung: Standardabweichung der Tagesrenditen (ca. 3 Monate)
    """
    out = {"name": symbol, "last": None, "chg": None, "cur": "",
           "series": [], "sigma": None}
    try:
        meta, daily = _chart(symbol, "3mo", "1d")
        out["name"] = meta.get("shortName") or meta.get("longName") or symbol
        out["cur"] = meta.get("currency", "")
        closes = [c for _, c in daily]
        if closes:
            out["last"] = closes[-1]
        if len(closes) >= 2:
            out["chg"] = (closes[-1] / closes[-2] - 1) * 100
        rets = [closes[i] / closes[i - 1] - 1 for i in range(1, len(closes))]
        if len(rets) >= 10:
            m = sum(rets) / len(rets)
            out["sigma"] = math.sqrt(sum((x - m) ** 2 for x in rets) / (len(rets) - 1))
    except Exception:
        pass
    try:
        _, hourly = _chart(symbol, "5d", "60m")
        out["series"] = hourly
    except Exception:
        pass
    return out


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
            "<tr><td>%d</td><td><b>%s</b><br><small>%s</small></td><td>%.2f</td>"
            "<td>%d</td><td>%.0f %%</td><td>%s</td><td class='%s'>%s</td>"
            "<td><ul>%s</ul></td></tr>"
            "<tr class='chartrow'><td></td><td colspan=7><details><summary>Grafik</summary>"
            "%s</details></td></tr>" % (
                i, html.escape(r["symbol"]), html.escape(q.get("name", "")),
                r["momentum"], r["n"], r["pos_share"] * 100, last_s, chg_cls, chg_s, heads,
                build_chart_svg(q, r["headlines"])))
    return "\n".join(rows) or "<tr><td colspan=8>Keine ausreichenden Nachrichten gefunden.</td></tr>"


def build_report(views, quotes, cfg, now):
    """views: Liste von (key, label, results, anzahl_geprueft)"""
    options = "".join('<option value="%s">%s</option>' % (k, html.escape(lbl))
                      for k, lbl, _, _ in views)
    sections = "".join(
        '<section class="view" data-view="%s"%s>'
        '<div class="meta">%d Werte geprüft · Top %d nach Nachrichten-Momentum</div>'
        '<table><tr><th>#</th><th>Aktie</th><th>Momentum</th><th>Meldungen</th><th>positiv</th>'
        '<th>Letzter Schluss</th><th>Vortag</th><th>Top-Schlagzeilen</th></tr>%s</table></section>' % (
            k, "" if i == 0 else " hidden", n, len(res), build_rows(res, quotes))
        for i, (k, _, res, n) in enumerate(views))
    return """<!DOCTYPE html><html lang="de"><head><meta charset="utf-8">
<title>News Momentum %(date)s</title><style>
body{font:14px -apple-system,Helvetica,sans-serif;margin:24px;color:#222;background:#fafafa}
h1{font-size:22px;margin:0 0 4px} .note{background:#fff4d6;border:1px solid #e8c96b;padding:10px 14px;border-radius:8px;margin:14px 0}
.toolbar{display:flex;align-items:center;gap:10px;margin:4px 0 10px}
.toolbar label{font-weight:600}
.toolbar select{font:inherit;font-size:14px;padding:4px 8px;border-radius:6px;border:1px solid #c8c8c8;background:#fff}
.meta{font-size:12px;color:#777;margin:0 0 6px}
table{border-collapse:collapse;width:100%%;background:#fff} th,td{border-bottom:1px solid #e5e5e5;padding:8px;vertical-align:top;text-align:left}
th{background:#f0f0f0} ul{margin:0;padding-left:16px} li{margin:2px 0}
.pos{color:#0a7d32;font-weight:600} .neg{color:#b3261e;font-weight:600} .neu{color:#777}
a{color:#1a56c4;text-decoration:none} small{color:#777}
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
.toolbar select{background:#2a2a2a;color:#ddd;border-color:#444}
.chart .grid{stroke:#333}.chart .day{stroke:#444}.chart .price,.chart .mid{stroke:#7aa7ff}.chart .dot{fill:#7aa7ff}.chart .band1,.chart .band2{fill:#7aa7ff}tr.chartrow td{border-color:#444}details summary{background:#26324a;border-color:#3d4d6e;color:#7aa7ff}}
</style></head><body>
<h1>News Momentum – %(date)s</h1>
<small>Stand %(time)s · Nachrichten der letzten %(hours)d Std.</small>
<div class="note"><b>Kein Anlagerat.</b> Die Rangliste misst nur, wie positiv und wie zahlreich die
Schlagzeilen sind. Das sagt den Tagesverlauf nicht zuverlässig voraus – gute Nachrichten sind
zur Eröffnung oft schon im Kurs. Prüfe die Meldungen selbst, bevor du handelst.</div>
<div class="toolbar"><label for="view">Auswahl:</label><select id="view">%(options)s</select></div>
%(sections)s
<script>
(function(){
  var sel=document.getElementById('view');
  function show(v){
    document.querySelectorAll('.view').forEach(function(s){s.hidden=(s.dataset.view!==v);});
    try{localStorage.setItem('nm-view',v);}catch(e){}
  }
  try{var saved=localStorage.getItem('nm-view');
      if(saved&&sel.querySelector('option[value="'+saved+'"]')){sel.value=saved;}}catch(e){}
  sel.addEventListener('change',function(){show(sel.value);});
  show(sel.value);
})();
</script>
</body></html>""" % {
        "date": now.strftime("%d.%m.%Y"), "time": now.strftime("%H:%M"),
        "hours": cfg["lookback_hours"], "options": options, "sections": sections}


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

    need = sorted({r["symbol"] for _, _, res, _ in views for r in res})
    with ThreadPoolExecutor(max_workers=12) as ex:
        quotes = dict(zip(need, ex.map(fetch_quote, need)))

    os.makedirs(REPORT_DIR, exist_ok=True)
    path = os.path.join(REPORT_DIR, "report-%s.html" % now.strftime("%Y-%m-%d"))
    with open(path, "w", encoding="utf-8") as f:
        f.write(build_report(views, quotes, cfg, now))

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
