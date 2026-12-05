#!/usr/bin/env python3
"""
Analisis BTC otomatis (Scalping / Intraday / Swing)
===================================================
Mengambil candle dari Indodax (exchange lokal Indonesia, tidak diblokir), dengan cadangan
Binance/Bybit/OKX atau file CSV. Juga mengambil indeks Fear & Greed (alternative.me), lalu
menghitung RSI, Bollinger Bands, MA, ATR, dan Fibonacci, dan menyimpulkan bias beserta rencana.

Tidak butuh library tambahan, cukup Python 3.8+.

Contoh:
    python analisis_btc.py                          # akan ditanya: scalping/intraday/swing
    python analisis_btc.py --mode swing
    python analisis_btc.py --csv data_btc.csv      # pakai file candle sendiri
    python analisis_btc.py --mode scalping --watch 60      # refresh tiap 60 detik
    python analisis_btc.py --mode intraday --etf -715 --liq-up 57985 --liq-up-size 1368 \
                           --liq-dn 50000 --liq-dn-size 400 --macro risk-off \
                           --balance 1000 --risk 1

Data ETF, klaster likuidasi, dan pandangan makro tidak tersedia gratis lewat API,
jadi diisi manual lewat opsi di atas (boleh dikosongkan).

Bukan nasihat keuangan. Skor = kesepakatan indikator, bukan probabilitas profit.
"""

import argparse
import json
import math
import os
import sys
import time
import urllib.request
import urllib.parse
import webbrowser

MODES = {
    "scalping": dict(n="SCALPING", tf="15m", ma=[9, 21, 50], t="ema", fib=60, atr=1.0, rr=(1.5, 2.5),
                     w=dict(trend=2, rsi=2, bb=1.5, fib=1, liq=2, fg=.3, etf=.2, mac=.5)),
    "intraday": dict(n="INTRADAY", tf="1h", ma=[20, 50, 100], t="ema", fib=100, atr=1.5, rr=(1.5, 2.5),
                     w=dict(trend=2, rsi=1.5, bb=1, fib=1.5, liq=1.5, fg=.7, etf=.7, mac=1)),
    "swing": dict(n="SWING", tf="1d", ma=[50, 100, 200], t="sma", fib=120, atr=2.0, rr=(2, 3.5),
                  w=dict(trend=2.5, rsi=1, bb=.7, fib=1.5, liq=.8, fg=1.2, etf=1.5, mac=1.5)),
}

NEWS_URL = "https://id.investing.com/"

# ---------------------------------------------------------------- warna terminal
os.system("")  # mengaktifkan warna ANSI di Windows 10+
G, R, Y, C, D, B, X = "\033[92m", "\033[91m", "\033[93m", "\033[96m", "\033[90m", "\033[1m", "\033[0m"


# ---------------------------------------------------------------- ambil data
def http_json(url, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def parse_rows(d):
    """Membaca beberapa format candle: list of dict (Indodax), list of list, atau UDF {t,o,h,l,c}."""
    if isinstance(d, dict):
        if "t" in d and "o" in d and "c" in d:
            return [dict(o=float(o), h=float(h), l=float(l), c=float(c))
                    for o, h, l, c in zip(d["o"], d["h"], d["l"], d["c"])]
        for k in ("data", "result", "candles"):
            if k in d:
                return parse_rows(d[k])
        return []
    out = []
    for r in d if isinstance(d, list) else []:
        t = None
        if isinstance(r, dict):
            g = {str(k).lower(): v for k, v in r.items()}
            if not all(k in g for k in ("open", "high", "low", "close")):
                continue
            t = float(g.get("time", g.get("t", len(out))))
            c = dict(o=float(g["open"]), h=float(g["high"]), l=float(g["low"]), c=float(g["close"]))
        elif isinstance(r, (list, tuple)) and len(r) >= 5:
            t = float(r[0])
            c = dict(o=float(r[1]), h=float(r[2]), l=float(r[3]), c=float(r[4]))
        else:
            continue
        out.append((t, c))
    out.sort(key=lambda x: x[0])
    return [c for _, c in out]


TF_SEC = {"5m": 300, "15m": 900, "30m": 1800, "1h": 3600, "4h": 14400, "1d": 86400}


def from_indodax(symbol, tf):
    tfm = {"5m": "15", "15m": "15", "30m": "30", "1h": "60", "4h": "240", "1d": "1D"}[tf]
    now = int(time.time())
    frm = now - 400 * TF_SEC["15m" if tf == "5m" else tf]
    q = urllib.parse.urlencode(dict(symbol=symbol, tf=tfm, **{"from": frm, "to": now}))
    d = http_json(f"https://indodax.com/tradingview/history_v2?{q}")
    rows = parse_rows(d)
    if len(rows) < 30:
        raise ValueError(f"data kurang/format tak dikenal: {str(d)[:200]}")
    return rows


def from_binance(symbol, tf):
    d = http_json(f"https://api.binance.com/api/v3/klines?symbol={symbol}&interval={tf}&limit=500")
    return parse_rows(d)


def from_bybit(symbol, tf):
    iv = {"5m": "5", "15m": "15", "30m": "30", "1h": "60", "4h": "240", "1d": "D"}[tf]
    d = http_json(f"https://api.bybit.com/v5/market/kline?category=spot&symbol={symbol}&interval={iv}&limit=400")
    return parse_rows(d["result"]["list"])


def from_okx(symbol, tf):
    bar = {"5m": "5m", "15m": "15m", "30m": "30m", "1h": "1H", "4h": "4H", "1d": "1D"}[tf]
    d = http_json(f"https://www.okx.com/api/v5/market/candles?instId={symbol.replace('USDT', '-USDT')}&bar={bar}&limit=300")
    return parse_rows(d["data"])


def from_csv(path):
    rows = []
    with open(path, encoding="utf-8-sig") as f:
        lines = [l.strip().replace(";", ",").replace("\t", ",") for l in f if l.strip()]
    hd = [x.strip().lower() for x in lines[0].split(",")]
    ix = (hd.index("open"), hd.index("high"), hd.index("low"), hd.index("close")) if "open" in hd else (1, 2, 3, 4)
    for l in lines:
        p = [x.strip() for x in l.split(",")]
        try:
            rows.append(dict(o=float(p[ix[0]]), h=float(p[ix[1]]), l=float(p[ix[2]]), c=float(p[ix[3]])))
        except (ValueError, IndexError):
            continue
    return rows


def fetch_candles(symbol, tf, sumber):
    """Mengembalikan (nama_sumber, candle). Urutan 'auto': Indodax lalu exchange global."""
    gsym = symbol.upper().replace("IDR", "USDT")
    plan = {"indodax": [("Indodax", lambda: from_indodax(symbol.upper(), tf))],
            "global": [("Binance", lambda: from_binance(gsym, tf)), ("Bybit", lambda: from_bybit(gsym, tf)),
                       ("OKX", lambda: from_okx(gsym, tf))]}
    order = plan["indodax"] + plan["global"] if sumber == "auto" else plan[sumber]
    errs = []
    for name, fn in order:
        try:
            data = fn()
            if len(data) >= 30:
                return name, data
        except Exception as e:  # noqa
            errs.append(f"{name}: {e}")
    raise SystemExit("Gagal mengambil candle.\n" + "\n".join(errs) +
                     "\nCek internet/VPN, atau pakai --csv file_candle.csv")


def fetch_kurs():
    """Kurs USD/IDR (pendekatan dari USDT/IDR Indodax), dipakai untuk konversi level dolar."""
    try:
        return float(http_json("https://indodax.com/api/ticker/usdtidr")["ticker"]["last"])
    except Exception:
        return None


def fetch_fng():
    try:
        d = http_json("https://api.alternative.me/fng/?limit=1")["data"][0]
        return int(d["value"]), d["value_classification"]
    except Exception:
        return None, None


# ---------------------------------------------------------------- indikator
def sma(a, p):
    out, s = [], 0.0
    for i, x in enumerate(a):
        s += x
        if i >= p:
            s -= a[i - p]
        out.append(s / p if i >= p - 1 else None)
    return out


def ema(a, p):
    out, k, e = [], 2 / (p + 1), None
    for i, x in enumerate(a):
        if i < p - 1:
            out.append(None)
            continue
        e = sum(a[:p]) / p if i == p - 1 else x * k + e * (1 - k)
        out.append(e)
    return out


def rsi(a, p=14):
    out, g, l = [None], 0.0, 0.0
    for i in range(1, len(a)):
        d = a[i] - a[i - 1]
        u, w = max(d, 0), max(-d, 0)
        if i <= p:
            g += u
            l += w
            if i == p:
                g, l = g / p, l / p
                out.append(100.0 if l == 0 else 100 - 100 / (1 + g / l))
            else:
                out.append(None)
        else:
            g, l = (g * (p - 1) + u) / p, (l * (p - 1) + w) / p
            out.append(100.0 if l == 0 else 100 - 100 / (1 + g / l))
    return out


def atr(h, l, c, p=14):
    tr = [h[0] - l[0]] + [max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1])) for i in range(1, len(c))]
    out, a = [], None
    for i, t in enumerate(tr):
        if i < p - 1:
            out.append(None)
            continue
        a = sum(tr[:p]) / p if i == p - 1 else (a * (p - 1) + t) / p
        out.append(a)
    return out


def bollinger(a, p=20, k=2):
    m = sma(a, p)
    up, lo = [], []
    for i in range(len(a)):
        if m[i] is None:
            up.append(None)
            lo.append(None)
            continue
        sd = math.sqrt(sum((x - m[i]) ** 2 for x in a[i - p + 1:i + 1]) / p)
        up.append(m[i] + k * sd)
        lo.append(m[i] - k * sd)
    return m, up, lo


def clamp(x, a, b):
    return max(a, min(b, x))


def f0(x, d=0):
    return "n/a" if x is None else f"{x:,.{d}f}"


# ---------------------------------------------------------------- analisis
def analyze(cd, mode, ex):
    m = MODES[mode]
    C, H, L = [x["c"] for x in cd], [x["h"] for x in cd], [x["l"] for x in cd]
    n, px = len(C), C[-1]
    fn = ema if m["t"] == "ema" else sma
    mas = [(p, fn(C, p)[-1]) for p in m["ma"]]
    r = rsi(C)[-1]
    a = atr(H, L, C)[-1]
    mid_s, up_s, lo_s = bollinger(C)
    mid, up, lo = mid_s[-1], up_s[-1], lo_s[-1]
    T = m["t"].upper()
    fac = []

    # tren MA
    sc, notes = [], []
    for p, v in mas:
        if v is not None:
            sc.append(1 if px > v else -1)
            notes.append(f"harga {'di atas' if px > v else 'di bawah'} {T}{p}")
    for i in range(len(mas) - 1):
        if mas[i][1] is not None and mas[i + 1][1] is not None:
            sc.append(1 if mas[i][1] > mas[i + 1][1] else -1)
            notes.append(f"{T}{mas[i][0]} {'>' if mas[i][1] > mas[i + 1][1] else '<'} {T}{mas[i + 1][0]}")
    if sc:
        fac.append(("Tren MA", sum(sc) / len(sc), m["w"]["trend"], "; ".join(notes)))

    # RSI
    if r is not None:
        s = -.5 if r > 75 else .5 if r < 25 else clamp((r - 50) / 20, -1, 1)
        t = ("Overbought, risiko koreksi" if r > 75 else "Oversold, peluang pantulan (belum tentu dasar)" if r < 25
             else "Momentum naik" if r > 55 else "Momentum turun" if r < 45 else "Netral")
        fac.append((f"RSI(14) = {r:.1f}", s, m["w"]["rsi"], t))

    # Bollinger
    if up is not None:
        pb = (px - lo) / (up - lo)
        s = -.3 if pb > 1 else .3 if pb < 0 else clamp((pb - .5) * 2, -1, 1)
        bws = [(up_s[i] - lo_s[i]) / mid_s[i] for i in range(max(0, n - 50), n) if up_s[i] is not None]
        bw = (up - lo) / mid
        extra = (" · squeeze, waspadai breakout" if bw < .7 * sum(bws) / len(bws)
                 else " · band melebar, volatilitas tinggi" if bw > 1.5 * sum(bws) / len(bws) else "")
        t = ("Di luar band atas (jenuh beli)" if pb > 1 else "Di luar band bawah (jenuh jual)" if pb < 0
             else "Di atas garis tengah" if pb > .5 else "Di bawah garis tengah") + extra
        fac.append((f"Bollinger %B = {pb:.2f}", s, m["w"]["bb"], t))

    # Fibonacci
    N = min(m["fib"], n)
    st = n - N
    hi, lw = max(H[st:]), min(L[st:])
    hi_i = st + H[st:].index(hi)
    lo_i = st + L[st:].index(lw)
    upswing = lo_i < hi_i
    rg = hi - lw
    ratios = [0, .236, .382, .5, .618, .786, 1]
    fib = [(q, hi - q * rg if upswing else lw + q * rg) for q in ratios]
    ext = [(e, hi + (e - 1) * rg if upswing else lw - (e - 1) * rg) for e in (1.272, 1.618)]
    ret = (hi - px) / rg if upswing else (px - lw) / rg
    s = .7 if ret < .382 else .3 if ret < .5 else 0 if ret < .618 else -.5 if ret < .786 else -1
    s = s if upswing else -s
    fac.append((f"Fibonacci ({'swing naik' if upswing else 'swing turun'})", s, m["w"]["fib"],
                f"Retracement {ret * 100:.1f}% dari swing {f0(lw)} – {f0(hi)}"
                + (" (golden zone)" if .5 <= ret <= .618 else "")))

    # likuidasi
    lu, lus, ld, lds = ex.get("lu"), ex.get("lus"), ex.get("ld"), ex.get("lds")
    if (lu and lus) or (ld and lds):
        aa = lus / max(.2, abs(lu - px) / px * 100) if lu and lus else 0
        bb_ = lds / max(.2, abs(px - ld) / px * 100) if ld and lds else 0
        s = (aa - bb_) / (aa + bb_) * .7
        fac.append(("Likuiditas / likuidasi", s, m["w"]["liq"],
                    ("Klaster short di atas lebih menarik harga (magnet naik)" if aa > bb_
                     else "Klaster long di bawah lebih menarik harga (magnet turun)") + ". Magnet, bukan jaminan arah"))

    # sentimen, ETF, makro
    fg = ex.get("fg")
    if fg is not None:
        fac.append((f"Fear & Greed = {fg}", (50 - fg) / 50 * .6, m["w"]["fg"],
                    "Ketakutan ekstrem, kontra-indikator condong naik" if fg <= 25 else
                    "Keserakahan ekstrem, kontra-indikator condong turun" if fg >= 75 else "Zona moderat"))
    etf = ex.get("etf")
    if etf is not None:
        fac.append((f"Arus ETF = {etf:,.0f} jt", clamp(etf / 500, -1, 1), m["w"]["etf"],
                    "Arus masuk bersih" if etf > 0 else "Arus keluar bersih" if etf < 0 else "Datar"))
    mac = ex.get("mac")
    if mac is not None:
        fac.append(("Makro / berita", mac * .8, m["w"]["mac"], {1: "Risk-on", 0: "Netral", -1: "Risk-off"}[mac]))

    sw = sum(f[2] for f in fac)
    score = round(sum(f[1] * f[2] for f in fac) / sw * 100)
    bias = "BULLISH" if score >= 25 else "BEARISH" if score <= -25 else "NETRAL"
    conf = "Tinggi" if abs(score) >= 55 else "Sedang" if abs(score) >= 35 else "Rendah"
    agree = sum(1 for f in fac if f[1] * score > 0 and abs(f[1]) > .1)

    levels = [(p, f"Fib {q}") for q, p in fib] + [(p, f"Fib ext {e}") for e, p in ext]
    if up is not None:
        levels += [(up, "BB atas"), (mid, "BB tengah"), (lo, "BB bawah")]
    levels += [(v, f"{T}{p}") for p, v in mas if v is not None]
    if lu:
        levels.append((lu, "Klaster short liq"))
    if ld:
        levels.append((ld, "Klaster long liq"))
    above = sorted([x for x in levels if x[0] > px])[:4]
    below = sorted([x for x in levels if x[0] <= px], reverse=True)[:4]

    return dict(m=m, px=px, a=a, r=r, up=up, mid=mid, lo=lo, mas=mas, fac=fac, score=score, bias=bias,
                conf=conf, agree=agree, above=above, below=below, hi=hi, lw=lw)


# ---------------------------------------------------------------- tampilan
def render(res, src, tf, bal, risk, cur="$", kurs=None):
    m, px, a = res["m"], res["px"], res["a"]
    idr = cur == "Rp"
    dp = 0 if idr else 1
    P = lambda x: f"{cur}{f0(x, dp)}"
    spot = src == "Indodax"
    col = G if res["bias"] == "BULLISH" else R if res["bias"] == "BEARISH" else Y
    line = "═" * 78
    print(f"\n{Y}{line}{X}\n{B}{Y} BTC ANALYTICS · {m['n']} · TF {tf} · sumber {src}{X}   {D}{time.strftime('%d %b %Y %H:%M:%S')}{X}\n{Y}{line}{X}")
    usd = f"   (≈ ${px / kurs:,.0f})" if idr and kurs else ""
    print(f" Harga terakhir : {B}{P(px)}{X}{usd}      ATR(14): {P(a)}")
    print(f" Bias           : {col}{B}{res['bias']}{X}   Skor {col}{res['score']:+d}{X} (−100…+100)   "
          f"Keyakinan: {res['conf']}   Faktor searah: {res['agree']}/{len(res['fac'])}")
    print(f"\n{Y} KONTRIBUSI FAKTOR{X}")
    for k, s, w, t in res["fac"]:
        c = G if s > .1 else R if s < -.1 else Y
        bar = ("█" * int(abs(s) * 8)).ljust(8)
        print(f"  {k:<30} {c}{s:+.2f} {bar}{X} bobot {w:<4} {D}{t}{X}")

    print(f"\n{Y} INDIKATOR{X}")
    print("  " + " · ".join(f"{m['t'].upper()}{p}={f0(v)}" for p, v in res["mas"]))
    print(f"  RSI(14)={f0(res['r'], 1)} · BB(20,2) = {f0(res['lo'])} / {f0(res['mid'])} / {f0(res['up'])}")

    print(f"\n{Y} LEVEL KUNCI{X}")
    for p, lab in reversed(res["above"]):
        print(f"  {R}Resisten{X} {P(p):>20}  {(p - px) / px * 100:+.2f}%  {D}{lab}{X}")
    print(f"  {B}Harga{X}    {P(px):>20}")
    for p, lab in res["below"]:
        print(f"  {G}Support{X}  {P(p):>20}  {(p - px) / px * 100:+.2f}%  {D}{lab}{X}")

    print(f"\n{Y} RENCANA TRADE ({m['n']}) — ENTRY, STOP LOSS, TARGET{X}")
    k = m["atr"] * a
    rr1, rr2 = m["rr"]
    ab_, be_ = res["above"], res["below"]
    # level terdekat yang jaraknya minimal 0,5× ATR, supaya entry alternatif bermakna
    far_up = [x for x in ab_ if x[0] - px >= 0.5 * a]
    far_dn = [x for x in be_ if px - x[0] >= 0.5 * a]
    res1 = far_up[0] if far_up else (px + k, "1× ATR di atas")
    sup1 = far_dn[0] if far_dn else (px - k, "1× ATR di bawah")

    def block(title, side, entry, why):
        sg = 1 if side == "LONG" else -1
        sl, t1, t2 = entry - sg * k, entry + sg * rr1 * k, entry + sg * rr2 * k
        c = G if side == "LONG" else R
        print(f"  {c}{B}{title}{X}")
        print(f"    Entry     : {B}{P(entry)}{X}  {D}{why}{X}")
        print(f"    Stop loss : {R}{P(sl)}{X}  {D}({m['atr']}× ATR = {P(k)}, {abs(sl - entry) / entry * 100:.2f}% dari entry){X}")
        print(f"    Target 1  : {G}{P(t1)}{X}  {D}(R:R 1:{rr1}){X}")
        print(f"    Target 2  : {G}{P(t2)}{X}  {D}(R:R 1:{rr2}){X}")

    if res["bias"] == "BULLISH":
        block("LONG — masuk sekarang", "LONG", px, "harga saat ini")
        block(f"LONG — tunggu pullback ke {sup1[1]}", "LONG", sup1[0], "entry lebih murah, tapi bisa tidak tersentuh")
    elif res["bias"] == "BEARISH":
        block("SHORT — masuk sekarang" + (" (butuh exchange futures/CFD)" if spot else ""), "SHORT", px, "harga saat ini")
        block(f"SHORT — tunggu rally ke {res1[1]}" + (" (butuh exchange futures/CFD)" if spot else ""), "SHORT", res1[0], "entry lebih tinggi, tapi bisa tidak tersentuh")
        if spot:
            print(f"  {Y}Indodax adalah pasar spot (tidak bisa short). Bagi pembeli spot: jangan beli sebelum ada konfirmasi:{X}")
            block(f"LONG — hanya jika close di atas {res1[1]}", "LONG", res1[0], "konfirmasi pembalikan")
    else:
        print(f"  {Y}Bias belum jelas: tunggu harga memilih arah (breakout).{X}")
        block(f"LONG — jika close menembus {res1[1]}", "LONG", res1[0], "konfirmasi naik")
        block(f"SHORT — jika close menembus {sup1[1]}" + (" (butuh exchange futures/CFD)" if spot else ""), "SHORT", sup1[0], "konfirmasi turun")

    rusd = bal * risk / 100
    q = rusd / k
    porsi = q * px / bal * 100
    print(f"  {B}Ukuran posisi{X} (berlaku untuk tiap skenario): {q:.6f} BTC · risiko {P(rusd)} ({risk}% dari {P(bal)}) · nilai ≈ {P(q * px)} ({porsi:.0f}% modal)")
    if spot and porsi > 100:
        print(f"  {Y}Perhatian: ukuran melebihi modal (spot tanpa leverage). Kecilkan risiko atau gunakan stop lebih dekat.{X}")

    print(f"\n{Y} BERITA & KALENDER EKONOMI{X}")
    print(f"  Cek potensi berita sebelum entry: {C}{NEWS_URL}{X}")
    print(f"  {D}Hindari membuka posisi tepat sebelum/sesudah rilis data AS, keputusan suku bunga The Fed, atau berita besar: volatilitas bisa melonjak.{X}")

    print(f"\n{D} Bukan nasihat keuangan. Skor = kesepakatan indikator, bukan peluang profit. "
          f"Selalu pakai stop loss.{X}\n")


def main():
    ap = argparse.ArgumentParser(description="Analisis BTC otomatis")
    ap.add_argument("--mode", choices=MODES, help="scalping / intraday / swing (kalau kosong, akan ditanya)")
    ap.add_argument("--tf", choices=["5m", "15m", "30m", "1h", "4h", "1d"], help="timeframe (default mengikuti mode)")
    ap.add_argument("--sumber", choices=["auto", "indodax", "global"], default="auto",
                    help="auto = Indodax dulu, lalu Binance/Bybit/OKX")
    ap.add_argument("--symbol", default="BTCIDR", help="BTCIDR (default), atau BTCUSDT")
    ap.add_argument("--csv", help="pakai file candle sendiri (kolom time,open,high,low,close; terlama ke terbaru)")
    ap.add_argument("--fg", type=int, help="isi Fear & Greed manual (default: ambil otomatis)")
    ap.add_argument("--no-fg", action="store_true", help="jangan ambil Fear & Greed")
    ap.add_argument("--etf", type=float, help="net flow ETF BTC, US$ juta (negatif = keluar)")
    ap.add_argument("--liq-up", type=float, help="harga klaster likuidasi short di atas (US$)")
    ap.add_argument("--liq-up-size", type=float, help="ukuran klaster atas, US$ juta")
    ap.add_argument("--liq-dn", type=float, help="harga klaster likuidasi long di bawah (US$)")
    ap.add_argument("--liq-dn-size", type=float, help="ukuran klaster bawah, US$ juta")
    ap.add_argument("--kurs", type=float, help="kurs USD/IDR manual (default: dari USDT/IDR Indodax)")
    ap.add_argument("--berita", action="store_true", help="buka investing.com di browser untuk cek berita")
    ap.add_argument("--rupiah", action="store_true", help="tampilkan dalam Rupiah (default: USD)")
    ap.add_argument("--macro", choices=["risk-on", "netral", "risk-off"])
    ap.add_argument("--balance", type=float, help="modal (default $1000; Rp10.000.000 bila --rupiah)")
    ap.add_argument("--risk", type=float, default=1.0, help="risiko per trade (%%)")
    ap.add_argument("--watch", type=int, default=0, help="refresh otomatis tiap N detik")
    a = ap.parse_args()

    if not a.mode:
        print("\nPilih mode trading:")
        print("  1) Scalping  (TF 15 menit, hitungan menit-jam)")
        print("  2) Intraday  (TF 1 jam, selesai dalam sehari)")
        print("  3) Swing     (TF harian, hitungan hari-minggu)")
        pil = input("Ketik 1, 2, atau 3 lalu Enter [default 2]: ").strip()
        a.mode = {"1": "scalping", "2": "intraday", "3": "swing"}.get(pil, "intraday")

    tf = a.tf or MODES[a.mode]["tf"]
    macro = {"risk-on": 1, "netral": 0, "risk-off": -1}.get(a.macro)
    print("Mengambil data, mohon tunggu...")
    while True:
        note = None
        if a.csv:
            src, cd = "CSV", from_csv(a.csv)
            if len(cd) < 30:
                raise SystemExit("File CSV minimal 30 candle (kolom: time,open,high,low,close).")
            idr = a.symbol.upper().endswith("IDR") and max(x["c"] for x in cd) > 1e7
        else:
            cd = None
            if not a.rupiah and a.symbol.upper().endswith("IDR") and a.sumber in ("auto", "indodax"):
                try:  # coba pair USDT langsung di Indodax (harga dolar asli)
                    cd = from_indodax(a.symbol.upper().replace("IDR", "USDT"), tf)
                    src, idr = "Indodax", False
                except Exception:
                    cd = None
            if cd is None:
                src, cd = fetch_candles(a.symbol, tf, a.sumber)
                idr = src == "Indodax" and a.symbol.upper().endswith("IDR")
        kurs = (a.kurs or fetch_kurs()) if idr else None
        if idr and not a.rupiah:
            if not kurs:
                raise SystemExit("Kurs USD/IDR tidak bisa diambil. Isi manual, contoh: --kurs 16500 (atau pakai --rupiah).")
            cd = [dict(o=x["o"] / kurs, h=x["h"] / kurs, l=x["l"] / kurs, c=x["c"] / kurs) for x in cd]
            note = f"Harga dikonversi dari Rupiah ke USD dengan kurs {kurs:,.0f}; bisa sedikit beda dari harga BTC/USDT global."
            idr = False
        cur = "Rp" if idr else "$"
        bal = a.balance or (10_000_000 if idr else 1000)
        fg = a.fg
        if fg is None and not a.no_fg:
            fg, _ = fetch_fng()
        lu, ld = a.liq_up, a.liq_dn
        if idr and (lu or ld):
            if not kurs:
                print("Kurs USD/IDR tidak tersedia; isi --kurs atau level likuidasi diabaikan.")
                lu = ld = None
            else:
                lu = lu * kurs if lu else None
                ld = ld * kurs if ld else None
        ex = dict(fg=fg, etf=a.etf, lu=lu, lus=a.liq_up_size, ld=ld, lds=a.liq_dn_size, mac=macro)
        if note:
            print(f"{D}{note}{X}")
        render(analyze(cd, a.mode, ex), src, tf, bal, a.risk, cur, kurs if cur == "Rp" else None)
        if a.berita:
            webbrowser.open(NEWS_URL)
            a.berita = False
        if not a.watch:
            break
        try:
            time.sleep(a.watch)
        except KeyboardInterrupt:
            break


if __name__ == "__main__":
    main()
