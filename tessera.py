#!/usr/bin/env python3
"""
tessera.py - baut aus beliebigen Fotos (Immich-Album oder Ordner) ein Foto-Mosaik
mit Schriftzug oder Form, z. B. fuer Plane, Poster oder Leinwand.

Ablauf:
  1. Bilder holen   (Immich-Album per API oder lokaler Ordner)
  2. Aussortieren   (unscharf, zu dunkel/hell, Duplikate)
  3. Beste Bilder   (Schaerfe + Farbigkeit) fuer alle Rasterfelder auswaehlen
  4. Anordnen       (Farbverlauf: Farbton von links nach rechts, hell -> dunkel von oben nach unten)
  5. Form sichtbar  (Schriftzug/Form in voller Farbe, Rest abgedunkelt/aufgehellt -
                     oder mit --render color: Bilder nach Farbe verteilt, Motiv aus den Bildfarben)
  6. Ausgabe        (JPEG + PDF in Druckgroesse, Vorschau, auswahl.csv)

Beispiele:
  export IMMICH_API_KEY=xxxxxxxx
  python3 tessera.py --immich https://immich.example.de --album "Urlaub" --text "HELLO\nWORLD" --out mosaik

  python3 tessera.py --input-dir ./fotos --shape heart --out mosaik
  python3 tessera.py --input-dir ./fotos --mask meine_form.png --out mosaik
  python3 tessera.py --input-dir ./fotos --text "HELLO" --render color --out mosaik

Benoetigt: Python 3.9+, pip install pillow numpy
"""
import argparse
import colorsys
import csv
import json
import math
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

try:  # optional: HEIC/HEIF-Fotos (iPhone) lesen, pip install pillow-heif
    from pillow_heif import register_heif_opener
    register_heif_opener()
except ImportError:
    pass

Image.MAX_IMAGE_PIXELS = None
EXT = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".tif", ".tiff"}


# ----------------------------------------------------------------- Immich ---
def immich_get(url, key, binary=False, payload=None):
    headers = {"x-api-key": key}
    body = None
    if payload is not None:  # POST mit JSON
        body = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
        headers["Accept"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            data = r.read()
    except urllib.error.HTTPError as e:
        body = e.read()[:300].decode("utf-8", "replace")
        raise RuntimeError(
            f"Immich antwortet mit HTTP {e.code} auf {url}\n{body}\n"
            "Pruefe URL und API-Key. Der Key braucht Rechte fuer Alben und Bilder "
            "(album.read, asset.read, asset.view) oder 'Alle'.") from None
    except urllib.error.URLError as e:
        raise RuntimeError(f"Immich nicht erreichbar ({url}): {e.reason}") from None
    try:
        return data if binary else json.loads(data)
    except ValueError:
        raise RuntimeError(f"Keine JSON-Antwort von {url}. Stimmt die Immich-URL "
                           f"(ohne /api am Ende)? Anfang der Antwort: {data[:120]!r}") from None


def album_assets_via_search(base, key, album_id):
    """Neuere Immich-Versionen liefern die Bilder nicht mehr in /api/albums/{id}."""
    items, page = [], 1
    while True:
        res = immich_get(f"{base}/api/search/metadata", key, payload={
            "albumIds": [album_id], "type": "IMAGE", "size": 1000, "page": page})
        block = res.get("assets", {})
        items.extend(block.get("items", []))
        nxt = block.get("nextPage")
        if not nxt:
            return items
        page = int(nxt)


def fetch_album(base, key, album, cache):
    base = re.sub(r"/api/?$", "", base.strip().rstrip("/"))
    found = {}
    for query in ("", "?shared=true"):  # eigene und mit mir geteilte Alben
        try:
            for a in immich_get(f"{base}/api/albums{query}", key):
                found[a["id"]] = a
        except RuntimeError:
            if not query:
                raise
    albums = list(found.values())
    want = album.strip().lower()
    match = [a for a in albums if a["id"] == album or a["albumName"].strip().lower() == want]
    if not match:
        part = [a for a in albums if want in a["albumName"].strip().lower()]
        if len(part) == 1:
            match = part
    if not match:
        names = ", ".join(f"'{a['albumName']}'" for a in sorted(albums, key=lambda x: x["albumName"])) or "(keine)"
        sys.exit(f"Album '{album}' nicht gefunden. Das Konto des API-Keys sieht {len(albums)} Alben: {names}")
    detail = immich_get(f"{base}/api/albums/{match[0]['id']}", key)
    assets = [a for a in detail.get("assets", []) if a.get("type") == "IMAGE"]
    if not assets:
        try:
            assets = [a for a in album_assets_via_search(base, key, match[0]["id"])
                      if a.get("type", "IMAGE") == "IMAGE"]
        except RuntimeError as e:
            print(f"Suche nach Album-Bildern fehlgeschlagen: {e}")
    print(f"Album '{match[0]['albumName']}': {len(assets)} Bilder "
          f"(Immich meldet {match[0].get('assetCount', '?')} Eintraege insgesamt)")
    if not assets:
        print("Hinweis: Enthaelt das Album nur Videos? Fehlt dem API-Key 'asset.read'?")
    cache.mkdir(parents=True, exist_ok=True)
    files = []
    for i, a in enumerate(assets, 1):
        p = cache / f"{a['id']}.jpg"
        if not p.exists():
            try:
                p.write_bytes(immich_get(
                    f"{base}/api/assets/{a['id']}/thumbnail?size=preview", key, True))
            except Exception as e:  # noqa
                print(f"  uebersprungen {a.get('originalFileName', a['id'])}: {e}")
                continue
        files.append(p)
        if i % 100 == 0 or i == len(assets):
            print(f"  geladen {i}/{len(assets)}", end="\r", flush=True)
    print()
    return files


# --------------------------------------------------------------- Analyse ----
def analyse(path):
    try:
        im = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    except Exception:
        return None
    w, h = im.size
    if min(w, h) < 200:
        return None
    s = min(w, h)
    l, t = (w - s) // 2, (h - s) // 2
    sq = im.crop((l, t, l + s, t + s)).resize((256, 256), Image.LANCZOS)
    a = np.asarray(sq, dtype=np.float32)
    gray = a @ np.array([0.299, 0.587, 0.114], dtype=np.float32)
    lap = (4 * gray[1:-1, 1:-1] - gray[:-2, 1:-1] - gray[2:, 1:-1]
           - gray[1:-1, :-2] - gray[1:-1, 2:])
    rg = a[..., 0] - a[..., 1]
    yb = 0.5 * (a[..., 0] + a[..., 1]) - a[..., 2]
    color = math.hypot(rg.std(), yb.std()) + 0.3 * math.hypot(rg.mean(), yb.mean())
    g9 = np.asarray(sq.convert("L").resize((9, 8), Image.LANCZOS), dtype=np.float32)
    dhash = (g9[:, 1:] > g9[:, :-1]).flatten()
    mean = a.reshape(-1, 3).mean(0) / 255.0
    hue, sat, val = colorsys.rgb_to_hsv(*[float(x) for x in mean])
    ratio = w / h
    orient = 1 if ratio > 1.2 else (2 if ratio < 0.83 else 0)  # 0 quadratisch, 1 quer, 2 hoch
    return dict(path=path, sharp=float(lap.var()), bright=float(gray.mean()), rgb=mean,
                color=float(color), dhash=dhash, hue=hue, sat=sat, light=float(gray.mean()),
                orient=orient, reason="")


def rank01(values):
    order = np.argsort(np.argsort(values))
    return order / max(1, len(values) - 1)


def filter_and_pick(infos, n_cells, drop_blurry, fill=True):
    # 1) unscharf
    sharp = np.array([d["sharp"] for d in infos])
    thr = np.quantile(sharp, drop_blurry)
    for d in infos:
        if d["sharp"] < thr:
            d["reason"] = "unscharf"
    # 2) Helligkeit
    for d in infos:
        if not d["reason"] and not (45 <= d["bright"] <= 232):
            d["reason"] = "zu dunkel" if d["bright"] < 45 else "zu hell"
    # 3) Duplikate (aehnlichstes Bild mit hoechster Schaerfe bleibt)
    kept_hash = []
    for d in sorted((x for x in infos if not x["reason"]), key=lambda x: -x["sharp"]):
        if kept_hash:
            dist = np.count_nonzero(np.array(kept_hash) != d["dhash"], axis=1).min()
            if dist <= 5:
                d["reason"] = "Duplikat/sehr aehnlich"
                continue
        kept_hash.append(d["dhash"])
    good = [d for d in infos if not d["reason"]]
    if not good:
        print("WARNUNG: alle Bilder waeren aussortiert worden - Filter werden uebergangen.")
        for d in infos:
            d["reason"] = ""
        good = list(infos)
    # 4) Bestenauswahl
    score = rank01([d["sharp"] for d in good]) + rank01([d["color"] for d in good])
    order = np.argsort(-score)
    chosen = [good[i] for i in order[:n_cells]]
    for i in order[n_cells:]:
        good[i]["reason"] = "nicht benoetigt (Platz voll)"
    if fill and len(chosen) < n_cells:
        print(f"WARNUNG: nur {len(chosen)} brauchbare Bilder fuer {n_cells} Felder - "
              f"Bilder werden mehrfach verwendet. Mit --cols weniger Felder waehlen "
              f"oder --drop-blurry senken.")
        k = 0
        base = list(chosen)
        while len(chosen) < n_cells:
            chosen.append(base[k % len(base)])
            k += 1
    return chosen


# ----------------------------------------------------------- Anordnung ------
def arrange(chosen, cols, rows, mode):
    grid = [[None] * cols for _ in range(rows)]
    if mode == "hue":
        key = lambda d: (d["hue"] - 0.6) % 1.0  # Blau -> Rot -> Orange -> Gelb -> Gruen
        lst = sorted(chosen, key=key)
        for c in range(cols):
            chunk = sorted(lst[c * rows:(c + 1) * rows], key=lambda d: -d["light"])
            for r, d in enumerate(chunk):
                grid[r][c] = d
    else:  # light: oben hell -> unten dunkel
        lst = sorted(chosen, key=lambda d: -d["light"])
        for r in range(rows):
            chunk = sorted(lst[r * cols:(r + 1) * cols], key=lambda d: (d["hue"] - 0.6) % 1.0)
            for c, d in enumerate(chunk):
                grid[r][c] = d
    return grid


SHAPES = {1: (3, 2), 2: (2, 3), 0: (2, 2)}  # Ausrichtung -> (Breite, Hoehe) in Einheiten


def pack_mixed(pool, U, V, seed=7):
    """Fuellt ein U x V Einheiten-Raster mit Feldern unterschiedlicher Form
    (quer 3x2, hoch 2x3, quadratisch 2x2). Farbverlauf: Farbton links->rechts,
    hell oben -> dunkel unten, mit etwas Zufall fuer den chaotischen Look."""
    rng = np.random.default_rng(seed)
    n = len(pool)
    hk = np.array([(d["hue"] - 0.6) % 1.0 for d in pool])
    lt = np.array([d["light"] for d in pool]) / 255.0
    orient = np.array([d["orient"] for d in pool])
    hk_s, lt_s = np.sort(hk), np.sort(lt)
    avail = np.ones(n, bool)
    occ = np.zeros((V, U), bool)
    placements = []
    reused = False

    def free(r, c, w, h):
        return r + h <= V and c + w <= U and not occ[r:r + h, c:c + w].any()

    def pick(mask, th, tl):
        idx = np.flatnonzero(mask)
        cost = np.abs(hk[idx] - th) + 0.6 * np.abs(lt[idx] - tl)
        k = min(4, idx.size)
        best = idx[np.argpartition(cost, k - 1)[:k]]
        return int(rng.choice(best))

    for r in range(V):
        c = 0
        while c < U:
            if occ[r, c]:
                c += 1
                continue
            if not avail.any():
                avail[:] = True
                reused = True
            run = 0
            while c + run < U and not occ[r, c + run]:
                run += 1
            th = hk_s[int(min(1.0, (c + 1.5) / U) * (n - 1))]
            tl = lt_s[int((1 - min(1.0, (r + 1.5) / V)) * (n - 1))]
            cands = []
            for strict in (True, False):
                for o, (w, h) in SHAPES.items():
                    if w > run or not free(r, c, w, h) or not (avail & (orient == o)).any():
                        continue
                    if strict and (run - w == 1 or V - (r + h) == 1):
                        continue
                    cands.append(o)
                if cands:
                    break
            if cands:
                weights = np.array([(avail & (orient == o)).sum() for o in cands], float)
                o = int(rng.choice(cands, p=weights / weights.sum()))
                w, h = SHAPES[o]
                i = pick(avail & (orient == o), th, tl)
            else:  # Luecke: beliebiges Foto zugeschnitten einpassen
                w = min(run, 3)
                h = 1
                while h < 3 and free(r, c, w, h + 1):
                    h += 1
                i = pick(avail, th, tl)
            avail[i] = False
            occ[r:r + h, c:c + w] = True
            placements.append((r, c, w, h, pool[i]))
            c += w
    if reused:
        print("Hinweis: Bilder mussten teilweise mehrfach verwendet werden.")
    return placements


# ---------------------------------------------------------------- Maske -----
def find_font(size):
    for p in ("DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
              "Arial Bold.ttf", "arialbd.ttf", "/Library/Fonts/Arial Bold.ttf",
              "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"):
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            continue
    return ImageFont.load_default()


def mask_text(W, H, text):
    text = text.replace("\\n", "\n")
    m = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(m)
    lo, hi = 10, 4 * H
    while hi - lo > 2:
        mid = (lo + hi) // 2
        f = find_font(mid)
        b = d.multiline_textbbox((0, 0), text, font=f, align="center")
        if (b[2] - b[0]) <= 0.92 * W and (b[3] - b[1]) <= 0.8 * H:
            lo = mid
        else:
            hi = mid
    f = find_font(lo)
    d.multiline_text((W / 2, H / 2), text, font=f, fill=255, anchor="mm", align="center")
    return m


def mask_shape(W, H, shape):
    w, h = W // 4, H // 4
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    if shape == "circle":
        r = min(w, h) * 0.45
        inside = (xx - w / 2) ** 2 + (yy - h / 2) ** 2 <= r * r
    elif shape == "heart":
        unit = h / 2.6
        x = (xx - w / 2) / unit
        y = (h / 2 - yy) / unit + 0.125
        inside = (x * x + y * y - 1) ** 3 - x * x * y ** 3 <= 0
    else:
        sys.exit("Unbekannte Form (heart, circle)")
    m = Image.fromarray((inside * 255).astype(np.uint8))
    return m.resize((W, H), Image.LANCZOS).filter(ImageFilter.GaussianBlur(2))


def mask_file(W, H, path, invert):
    m = ImageOps.exif_transpose(Image.open(path)).convert("L")
    if invert:
        m = ImageOps.invert(m)
    m = ImageOps.contain(m, (W, H), Image.LANCZOS)
    canvas = Image.new("L", (W, H), 0)
    canvas.paste(m, ((W - m.width) // 2, (H - m.height) // 2))
    return canvas


def make_background(col, kind):
    if kind == "dark":
        return ImageEnhance.Brightness(ImageEnhance.Color(col).enhance(0.35)).enhance(0.38)
    if kind == "light":
        return Image.blend(ImageEnhance.Color(col).enhance(0.4),
                           Image.new("RGB", col.size, (255, 255, 255)), 0.72)
    g = ImageOps.autocontrast(col.convert("L"), cutoff=1)
    return ImageOps.colorize(g, (20, 20, 20), (200, 200, 200))


# ------------------------------------------------------- Farbdarstellung ----
def rgb2lab(rgb):
    """sRGB (0..1, Form (..., 3)) -> CIE-Lab (D65)."""
    rgb = np.asarray(rgb, dtype=np.float64)
    lin = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
    m = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]])
    xyz = lin @ m.T / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]),
                     200 * (f[..., 1] - f[..., 2])], -1)


def lab2rgb(lab):
    lab = np.asarray(lab, dtype=np.float64)
    fy = (lab[..., 0] + 16) / 116
    f = np.stack([fy + lab[..., 1] / 500, fy, fy - lab[..., 2] / 200], -1)
    xyz = np.where(f > 0.2069, f ** 3, (f - 16 / 116) / 7.787) * np.array([0.95047, 1.0, 1.08883])
    m = np.array([[3.2406, -1.5372, -0.4986], [-0.9689, 1.8758, 0.0415], [0.0557, -0.2040, 1.0570]])
    lin = np.clip(xyz @ m.T, 0, 1)
    return np.where(lin <= 0.0031308, 12.92 * lin, 1.055 * lin ** (1 / 2.4) - 0.055)


def parse_color(value):
    from PIL import ImageColor
    try:
        return np.array(ImageColor.getrgb(value)[:3], dtype=np.float64) / 255.0
    except ValueError:
        sys.exit(f"Unbekannte Farbe '{value}' (z. B. '#d02020', 'red' oder 'auto')")


def auto_colors(pool, coverage, tone):
    """Teilt die Bilder nach Helligkeit im Verhaeltnis Motiv/Hintergrund auf und
    nimmt die typische Farbe jeder Gruppe. So reichen die Bilder fuer beide Seiten."""
    lab = rgb2lab(np.array([d["rgb"] for d in pool]))
    order = np.argsort(lab[:, 0])  # dunkel -> hell
    k = int(round(len(pool) * (1 - coverage))) if tone == "light" else int(round(len(pool) * coverage))
    k = min(max(k, 1), len(pool) - 1)
    low, high = lab[order[:k]], lab[order[k:]]
    text, bg = (high, low) if tone == "light" else (low, high)
    # Zielhelligkeit etwas zu den Extremen ziehen, damit der Abstand groesser wird
    qt, qb = (65, 35) if tone == "light" else (35, 65)
    t, g = np.median(text, 0), np.median(bg, 0)
    t[0], g[0] = np.percentile(text[:, 0], qt), np.percentile(bg[:, 0], qb)
    return lab2rgb(t), lab2rgb(g)


def color_dist(lab, target, w_ab):
    """Delta E, bei dem der Farbton (a, b) mit w_ab gewichtet wird. w_ab = 1: volle
    Farbe zaehlt; klein: fast nur die Helligkeit zaehlt (fuer 'auto'-Farben)."""
    d = lab - target
    return np.sqrt(d[..., 0] ** 2 + w_ab ** 2 * (d[..., 1] ** 2 + d[..., 2] ** 2))


def assign_by_color(placements, pool, cov, text_rgb, bg_rgb, w_text, w_bg, orient_aware, seed):
    """Verteilt die Bilder so auf die Felder, dass ihre mittlere Farbe moeglichst
    gut zur Zielfarbe des Feldes passt (Motivfarbe, Hintergrundfarbe oder Mischung
    an den Kanten). Gierig, extreme Felder zuerst, Wiederverwendung nur wenn noetig."""
    rng = np.random.default_rng(seed)
    n, m = len(pool), len(placements)
    P = rgb2lab(np.array([d["rgb"] for d in pool]))
    T = rgb2lab(bg_rgb[None] * (1 - cov[:, None]) + text_rgb[None] * cov[:, None])
    wab = w_bg * (1 - cov) + w_text * cov
    po = np.array([d["orient"] for d in pool])
    shape2o = {v: k for k, v in SHAPES.items()}
    want = [shape2o.get((w, h), -1) for _, _, w, h, _ in placements]
    q = rank01([d["sharp"] for d in pool]) + rank01([d["color"] for d in pool])
    qpen = (2 - q) * 2.0  # Schaerfe/Farbigkeit als leichter Bonus
    limit = max(1, math.ceil(m / n))
    uses = np.zeros(n, int)
    order = np.argsort(-np.abs(cov - 0.5) + rng.random(m) * 0.2)
    out = [None] * m
    for j in order:
        cost = color_dist(P, T[j], wab[j]) + qpen + uses * 30.0 + rng.random(n)
        if orient_aware and want[j] >= 0:
            cost = cost + np.where(po == want[j], 0.0, 40.0)
        cost[uses >= limit] = np.inf
        i = int(np.argmin(cost))
        uses[i] += 1
        out[j] = i
    if limit > 1:
        print(f"Hinweis: zu wenige Bilder, einzelne Bilder werden bis zu {limit}x verwendet.")
    return [(r, c, w, h, pool[i]) for (r, c, w, h, _), i in zip(placements, out)], T, wab


def tint_tile(arr, mask_crop, target_lab, w_ab, text_rgb, bg_rgb, w_text, w_bg, tint, tol, edge):
    """Faerbt eine Kachel leicht in Richtung Zielfarbe, aber nur so weit wie noetig:
    Abweichung bis 'tol' (Delta E) bleibt, darueber wird bis hoechstens 'tint'
    verschoben. Teilweise abgedeckte Kacheln bekommen mindestens 'edge', damit die
    Buchstabenkante auch quer durch ein Bild scharf bleibt. Bei 'auto'-Farben
    (kleines w) wird nur die Helligkeit angeglichen, der Farbton bleibt."""
    a = arr.astype(np.float32) / 255.0
    mean = a.reshape(-1, 3).mean(0)
    de = float(color_dist(rgb2lab(mean), target_lab, w_ab))
    s = min(tint, max(0.0, 1 - tol / de)) if de > 0 else 0.0
    mc = mask_crop.astype(np.float32) / 255.0
    partial = 0.03 < mc.mean() < 0.97
    if partial:
        s = max(s, edge)
    if s <= 0:
        return arr, de, 0.0
    tgt = bg_rgb.astype(np.float32) + mc[..., None] * (text_rgb - bg_rgb).astype(np.float32)
    full = tgt - mean
    luma = np.array([0.299, 0.587, 0.114], dtype=np.float32)
    gray = (full @ luma)[..., None]  # reine Helligkeitsverschiebung
    wp = (w_bg + mc * (w_text - w_bg))[..., None]
    a = a + s * (wp * full + (1 - wp) * gray)
    return (np.clip(a, 0, 1) * 255 + 0.5).astype(np.uint8), de, s


def ensure_contrast(final, mask, min_contrast):
    """Misst den Helligkeitsabstand Motiv/Hintergrund (L*) und dunkelt die dunklere
    Seite zusaetzlich ab, falls er unter 'min_contrast' liegt."""
    small = final.copy()
    small.thumbnail((600, 600))
    sm = np.asarray(mask.resize(small.size, Image.BOX), dtype=np.float32) / 255.0
    L = rgb2lab(np.asarray(small, dtype=np.float64) / 255.0)[..., 0]
    inside, outside = sm > 0.9, sm < 0.1
    if not inside.any() or not outside.any():
        return final
    lt, lb = float(L[inside].mean()), float(L[outside].mean())
    print(f"Helligkeitsabstand Motiv/Hintergrund: {abs(lt - lb):.0f} (Ziel >= {min_contrast:.0f})")
    if abs(lt - lb) >= min_contrast:
        return final
    dark_is_bg = lb <= lt
    l_dark, l_light = (lb, lt) if dark_is_bg else (lt, lb)
    goal = max(5.0, l_light - min_contrast)
    f = max(0.35, (goal / max(l_dark, 1.0)) ** 1.4)  # L* -> lineare Helligkeit (grob)
    print(f"  zusaetzlich abgedunkelt: {'Hintergrund' if dark_is_bg else 'Motiv'} auf {f:.0%}")
    arr = np.array(final)
    mk = np.asarray(mask)
    step = 256
    for y in range(0, arr.shape[0], step):
        w = mk[y:y + step].astype(np.float32) / 255.0
        if dark_is_bg:
            w = 1 - w
        fac = 1 - (1 - f) * w
        arr[y:y + step] = (arr[y:y + step] * fac[..., None] + 0.5).astype(np.uint8)
    return Image.fromarray(arr)


# ----------------------------------------------------------------- main -----
def build_parser():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    src = ap.add_argument_group("Quelle")
    src.add_argument("--immich", help="Immich-URL, z. B. https://immich.example.de")
    src.add_argument("--album", help="Albumname oder -ID")
    src.add_argument("--api-key", default=os.environ.get("IMMICH_API_KEY"),
                     help="Immich-API-Key (oder Umgebungsvariable IMMICH_API_KEY)")
    src.add_argument("--input-dir", help="Statt Immich: Ordner mit Bildern")
    src.add_argument("--cache", default="immich_cache", help="Download-Ordner (Standard: immich_cache)")
    shp = ap.add_argument_group("Motiv (eins davon)")
    shp.add_argument("--text", help="Schriftzug, \\n fuer Zeilenumbruch")
    shp.add_argument("--shape", choices=["heart", "circle"], help="Eingebaute Form")
    shp.add_argument("--mask", help="Eigenes Bild (weiss = Motiv, schwarz = Hintergrund)")
    shp.add_argument("--invert-mask", action="store_true", help="Maske umkehren")
    lay = ap.add_argument_group("Layout")
    lay.add_argument("--width-cm", type=float, default=150, help="Druckbreite in cm (Standard 150)")
    lay.add_argument("--height-cm", type=float, default=100, help="Druckhoehe in cm (Standard 100)")
    lay.add_argument("--cols", type=int, default=36, help="Bilder pro Reihe (Standard 36 -> ca. 4,2 cm)")
    lay.add_argument("--dpi", type=int, default=100, help="Druckaufloesung (Plane: 100-150)")
    lay.add_argument("--gap-mm", type=float, default=1.0, help="Fuge zwischen Bildern in mm (0 = keine)")
    lay.add_argument("--gap-color", default="#ffffff", help="Farbe der Fuge (Standard weiss)")
    lay.add_argument("--background", choices=["dark", "light", "mono"], default="dark",
                     help="Wie der Bereich ausserhalb des Motivs aussieht")
    lay.add_argument("--dim", type=float, default=None,
                     help="Staerke der Abdunklung ausserhalb des Motivs: 1 = voll (Standard bei "
                          "--render dim), 0.5 = halb, 0 = keine. Bei --render color "
                          "standardmaessig 0, kann aber zusaetzlich gesetzt werden. Leer = Standard")
    lay.add_argument("--sort", choices=["hue", "light"], default="hue",
                     help="hue: Farbverlauf links->rechts; light: hell oben -> dunkel unten")
    lay.add_argument("--layout", choices=["mixed", "squares"], default="mixed",
                     help="mixed: Quer-/Hoch-/Quadratformate gemischt (chaotisch); squares: alles quadratisch")
    lay.add_argument("--seed", type=int, default=7, help="Zufallswert fuer den gemischten Modus")
    rnd = ap.add_argument_group("Darstellung des Motivs")
    rnd.add_argument("--render", choices=["dim", "color"], default="dim",
                     help="dim: Motiv in voller Farbe, Rest abgedunkelt (Standard);\n"
                          "color: Bilder werden nach ihrer Farbe verteilt, das Motiv entsteht "
                          "aus den Farben der Bilder selbst")
    rnd.add_argument("--text-color", default="auto",
                     help="Zielfarbe des Motivs bei --render color, z. B. '#f0d040' oder 'auto'")
    rnd.add_argument("--bg-color", default="auto",
                     help="Zielfarbe des Hintergrunds bei --render color, z. B. '#203050' oder 'auto'")
    rnd.add_argument("--text-tone", choices=["light", "dark"], default="light",
                     help="Bei auto-Farben: Motiv aus den hellen (Standard) oder dunklen Bildern")
    rnd.add_argument("--tint", type=float, default=0.5,
                     help="Hoechstens so stark werden unpassende Bilder eingefaerbt (0-1, Standard 0.5)")
    rnd.add_argument("--tolerance", type=float, default=12,
                     help="Farbabweichung (Delta E), die ohne Einfaerben akzeptiert wird (Standard 12)")
    rnd.add_argument("--edge", type=float, default=0.4,
                     help="Mindest-Einfaerbung fuer Bilder auf der Motivkante (0-1, Standard 0.4)")
    rnd.add_argument("--min-contrast", type=float, default=50,
                     help="Mindest-Helligkeitsabstand Motiv/Hintergrund (L*, Standard 50, 0 = aus); "
                          "wird er unterschritten, wird zusaetzlich abgedunkelt")
    flt = ap.add_argument_group("Filter")
    flt.add_argument("--drop-blurry", type=float, default=0.15, help="Anteil unschaerfster Bilder (0-1)")
    ap.add_argument("--out", default="mosaik", help="Ausgabe-Basisname (Pfad ohne Endung)")
    return ap


def main(argv=None):
    args = build_parser().parse_args(argv)

    if not (args.text or args.shape or args.mask):
        sys.exit("Bitte --text, --shape oder --mask angeben.")

    # 1) Bilder holen
    if args.input_dir:
        files = sorted(p for p in Path(args.input_dir).rglob("*") if p.suffix.lower() in EXT)
    elif args.immich and args.album and args.api_key:
        try:
            files = fetch_album(args.immich, args.api_key, args.album, Path(args.cache))
        except RuntimeError as e:
            sys.exit(str(e))
    else:
        sys.exit("Quelle fehlt: --input-dir ODER --immich + --album + API-Key.")
    print(f"{len(files)} Bilder gefunden")

    # Raster
    tile_cm = args.width_cm / args.cols
    rows = max(1, round(args.height_cm / tile_cm))
    n_cells = args.cols * rows
    tile = max(8, round(tile_cm / 2.54 * args.dpi))
    tile += tile % 2
    W, H = tile * args.cols, tile * rows
    print(f"Raster {args.cols} x {rows} = {n_cells} Bilder, Kachel {tile_cm:.1f} cm, "
          f"Ausgabe {W} x {H} px = {W / args.dpi * 2.54:.0f} x {H / args.dpi * 2.54:.0f} cm")

    # 2) Analyse
    infos = []
    for i, p in enumerate(files, 1):
        d = analyse(p)
        if d:
            infos.append(d)
        if i % 100 == 0 or i == len(files):
            print(f"  analysiert {i}/{len(files)}", end="\r", flush=True)
    print()
    if len(infos) < 10:
        sys.exit("Zu wenige lesbare Bilder.")

    # Motiv-Maske (wird bei --render color schon fuer die Verteilung gebraucht)
    if args.text:
        mask = mask_text(W, H, args.text)
    elif args.shape:
        mask = mask_shape(W, H, args.shape)
    else:
        mask = mask_file(W, H, args.mask, args.invert_mask)
    color_mode = args.render == "color"

    # 3) Auswahl + 4) Anordnung
    if args.layout == "mixed":
        unit = tile // 2
        U, V = args.cols * 2, rows * 2
        area = {0: 4, 1: 6, 2: 6}
        avg = sum(area[d["orient"]] for d in infos) / len(infos)
        need = int(U * V / avg * 1.25) + 5
        if color_mode:  # moeglichst viele Kandidaten, damit fuer jede Farbe etwas passt
            pool = filter_and_pick(infos, len(infos), args.drop_blurry, fill=False)
        else:
            pool = filter_and_pick(infos, min(need, len(infos)), args.drop_blurry)
        placements = pack_mixed(pool, U, V, args.seed)
    else:
        unit = tile
        U, V = args.cols, rows
        if color_mode:
            pool = filter_and_pick(infos, len(infos), args.drop_blurry, fill=False)
            placements = [(r, c, 1, 1, None) for r in range(rows) for c in range(args.cols)]
        else:
            chosen = filter_and_pick(infos, n_cells, args.drop_blurry)
            grid = arrange(chosen, args.cols, rows, args.sort)
            placements = [(r, c, 1, 1, grid[r][c]) for r in range(rows) for c in range(args.cols)]

    if color_mode:
        ucov = np.asarray(mask.resize((U, V), Image.BOX), dtype=np.float64) / 255.0
        cov = np.array([ucov[r:r + h, c:c + w].mean() for r, c, w, h, _ in placements])
        frac = float(np.asarray(mask.resize((max(1, W // 8), max(1, H // 8)), Image.BOX)).mean() / 255)
        a_text, a_bg = auto_colors(pool, frac, args.text_tone)
        text_rgb = a_text if args.text_color == "auto" else parse_color(args.text_color)
        bg_rgb = a_bg if args.bg_color == "auto" else parse_color(args.bg_color)
        hexc = lambda c: "#%02x%02x%02x" % tuple(int(round(x * 255)) for x in c)
        tag = lambda c, a: hexc(c) + (" (auto, nur Helligkeit)" if a == "auto" else "")
        print(f"Farbdarstellung: Motiv {tag(text_rgb, args.text_color)}, "
              f"Hintergrund {tag(bg_rgb, args.bg_color)}, "
              f"Motivanteil {frac:.0%}, {len(pool)} Kandidaten")
        w_text = 0.15 if args.text_color == "auto" else 1.0
        w_bg = 0.15 if args.bg_color == "auto" else 1.0
        placements, targets, wabs = assign_by_color(
            placements, pool, cov, text_rgb, bg_rgb, w_text, w_bg, args.layout == "mixed", args.seed)
    if args.layout == "mixed":
        n_quer = sum(1 for p in placements if p[4]["orient"] == 1)
        n_hoch = sum(1 for p in placements if p[4]["orient"] == 2)
        print(f"Gemischtes Layout: {len(placements)} Felder "
              f"({n_quer} quer, {n_hoch} hoch, Rest quadratisch)")
    chosen = [p[4] for p in placements]
    if color_mode:
        used_ids = {id(d) for d in chosen}
        for d in pool:
            if id(d) not in used_ids:
                d["reason"] = "nicht benoetigt (Farbe passte schlechter)"

    # Kacheln zeichnen
    gap = round(args.gap_mm / 25.4 * args.dpi)
    col = Image.new("RGB", (W, H), args.gap_color)
    cache_tiles = {}
    des, n_tinted = [], 0
    for j, (r, c, w, h, d) in enumerate(placements):
        pw, ph = w * unit - gap, h * unit - gap
        key = (str(d["path"]), pw, ph)
        if key not in cache_tiles:
            im = ImageOps.exif_transpose(Image.open(d["path"])).convert("RGB")
            cache_tiles[key] = ImageOps.fit(im, (pw, ph), Image.LANCZOS)
        x0, y0 = c * unit + gap // 2, r * unit + gap // 2
        tile_im = cache_tiles[key]
        if color_mode:
            mc = np.asarray(mask.crop((x0, y0, x0 + pw, y0 + ph)))
            arr, de, strength = tint_tile(np.asarray(tile_im), mc, targets[j], wabs[j],
                                          text_rgb, bg_rgb, w_text, w_bg,
                                          args.tint, args.tolerance, args.edge)
            des.append(de)
            n_tinted += strength > 0.05
            tile_im = Image.fromarray(arr)
        col.paste(tile_im, (x0, y0))
    print("Kacheln gesetzt")
    if color_mode:
        print(f"Farbabweichung der Bilder (Delta E): Median {np.median(des):.0f}, "
              f"90 % unter {np.quantile(des, 0.9):.0f}; eingefaerbt: {n_tinted}/{len(placements)}")

    # 5) Motiv
    dim = args.dim if args.dim is not None else (0.0 if color_mode else 1.0)
    if dim > 0:
        bg = make_background(col, args.background)
        if dim < 1.0:
            bg = Image.blend(col, bg, dim)
        final = Image.composite(col, bg, mask)
    else:
        final = col
    if color_mode and args.min_contrast > 0:
        final = ensure_contrast(final, mask, args.min_contrast)

    # 6) Ausgabe
    out = Path(args.out)
    final.save(f"{out}.jpg", quality=92, dpi=(args.dpi, args.dpi))
    final.save(f"{out}.pdf", "PDF", resolution=float(args.dpi))
    prev = final.copy()
    prev.thumbnail((1800, 1800))
    prev.save(f"{out}_vorschau.jpg", quality=88)
    used = {str(d["path"]) for d in chosen}
    with open(f"{out}_auswahl.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["datei", "verwendet", "grund"])
        for d in infos:
            w.writerow([d["path"].name, "ja" if str(d["path"]) in used else "nein", d["reason"]])
    print(f"Fertig: {out}.jpg, {out}.pdf, {out}_vorschau.jpg, {out}_auswahl.csv")


if __name__ == "__main__":
    main()
