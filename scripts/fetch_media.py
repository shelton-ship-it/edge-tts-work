#!/usr/bin/env python3
"""Baixa imagens e vídeos reais do Pixabay (imagens só quando faltam vídeos), na ordem dos termos."""
import argparse
import itertools
import math
import os
import re
import subprocess
import sys
import time

import requests

import sources

DEFAULT_TERMS = [
    "angel light sky", "star night desert", "shepherd sheep sunset",
    "old manuscript parchment", "judean desert", "torah scroll",
    "starry sky desert", "desert caravan dunes", "jerusalem old city walls",
    "open bible candle", "bethlehem", "roman ruins", "praying hands",
    "western wall jerusalem", "lonely desert sunset", "woman praying candle",
    "light rays clouds", "elderly couple holding hands", "newborn baby hands",
    "sunrise golden light", "stained glass virgin mary",
    "st peters basilica vatican", "church candles", "nazareth",
    "old stone village", "child silhouette field", "virgin mary statue",
    "angel statue",
]
UA = {"User-Agent": "tts-video-pipeline"}
MAX_VIDEO_BYTES = 120_000_000


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:30] or "clip"


def read_lines(path):
    if not path or not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [ln.strip() for ln in f if ln.strip()]


def api_get(url, params):
    for _ in range(3):
        r = requests.get(url, params=params, timeout=30, headers=UA)
        if r.status_code == 429:
            time.sleep(20)
            continue
        r.raise_for_status()
        return r.json().get("hits", [])
    return []


def search_images(key, term, orientation, per_page):
    p = {"key": key, "q": term[:100], "image_type": "photo", "orientation": orientation,
         "safesearch": "true", "order": "popular", "per_page": per_page}
    p["min_height" if orientation == "vertical" else "min_width"] = 1000
    return api_get("https://pixabay.com/api/", p)


def search_videos(key, term, per_page):
    p = {"key": key, "q": term[:100], "video_type": "film", "safesearch": "true",
         "per_page": per_page}
    return api_get("https://pixabay.com/api/videos/", p)


def is_ai(hit):
    tags = [t.strip() for t in hit.get("tags", "").lower().split(",")]
    return bool(hit.get("isAiGenerated")) or any(
        t == "ai" or "ai generated" in t or "ai-generated" in t for t in tags)


def pick_video(hit, vertical):
    """Escolhe a melhor resolução disponível (até ~1080p) sem ficheiros enormes."""
    if hit.get("duration", 0) < 4:
        return None
    for q in ("medium", "large", "small"):  # medium = ~1080p
        v = (hit.get("videos") or {}).get(q) or {}
        if not v.get("url"):
            continue
        w, h = v.get("width", 0), v.get("height", 0)
        if v.get("size", 0) > MAX_VIDEO_BYTES:
            continue
        if (vertical and h < w) or (not vertical and w < h):
            return ("wrongorient", v["url"])  # usável com corte, mas menos preferido
        return ("ok", v["url"])
    return None


def download(url, dest):
    for attempt in range(3):
        try:
            with requests.get(url, timeout=120, headers=UA, stream=True) as r:
                r.raise_for_status()
                with open(dest, "wb") as f:
                    for chunk in r.iter_content(1 << 20):
                        f.write(chunk)
            return True
        except Exception as e:  # noqa: BLE001
            print(f"  falha ao baixar ({e}), tentativa {attempt + 1}", file=sys.stderr)
            time.sleep(2)
    return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--text", required=True)
    ap.add_argument("--terms", default="")
    ap.add_argument("--aspect", default="16:9")
    ap.add_argument("--clip", type=float, default=10)
    ap.add_argument("--rate", type=float, default=0.95)
    ap.add_argument("--video-pct", type=int, default=100, help="% de clipes que são vídeo (0-100)")
    ap.add_argument("--source", default="pixabay", choices=["pixabay", "commons", "openverse"])
    ap.add_argument("--out", required=True)
    ap.add_argument("--materials", required=True)
    ap.add_argument("--credits", required=True)
    args = ap.parse_args()

    key = os.environ.get("PIXABAY_API_KEY", "").strip()
    if not key and args.source == "pixabay":
        sys.exit("PIXABAY_API_KEY em falta (Settings > Secrets > Actions).")

    with open(args.text, encoding="utf-8") as f:
        n_chars = len(f.read())

    est_seconds = n_chars / (14.5 * args.rate)
    # vídeos curtos podem durar menos que o clip: margem de 15 %
    needed = min(400, math.ceil(est_seconds / args.clip * 1.15) + 6)
    terms = read_lines(args.terms) or DEFAULT_TERMS
    # reparte a narração por TODOS os termos, na ordem; a margem fica no último
    slots = max(1, math.ceil(est_seconds / args.clip))
    if len(terms) > slots:
        print(f"::warning::{len(terms)} termos para ~{slots} clipes: alguns ficam de fora.")
        step = len(terms) / slots
        terms = [terms[int((i + 0.5) * step)] for i in range(slots)]
    base, extra = divmod(slots, len(terms))
    shares = [base + (1 if i < extra else 0) for i in range(len(terms))]
    shares[-1] += max(0, needed - slots)
    pct = max(0, min(100, args.video_pct))
    vertical = args.aspect == "9:16"
    orientation = "vertical" if vertical else "horizontal"
    os.makedirs(args.out, exist_ok=True)
    print(f"~{est_seconds:.0f}s -> {slots} clipes na narração (+{needed - slots} de reserva), {len(terms)} termos")

    seen, files, credits = set(), [], []

    def add(kind, term, url, hit, ext):
        dest = os.path.abspath(os.path.join(args.out, f"{len(files) + 1:03d}_{slug(term)}.{ext}"))
        if download(url, dest):
            seen.add((kind, hit["id"]))
            files.append(dest)
            credits.append(f"{os.path.basename(dest)}\t{kind}\t{hit.get('user', '?')}\t{hit.get('pageURL', '')}")
            return True
        return False

    def add_free(kind, term, item):
        """Commons/Openverse: baixa; os vídeos são convertidos para mp4."""
        dest = os.path.abspath(os.path.join(args.out, f"{len(files) + 1:03d}_{slug(term)}.{item['ext']}"))
        raw = dest + ".src" if kind == "vid" else dest
        time.sleep(1)
        if not download(item["url"], raw):
            return False
        if kind == "vid":
            ok = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", raw, "-t", "20", "-an",
                                 "-vf", "scale='min(1920,iw)':-2,fps=30", "-c:v", "libx264",
                                 "-preset", "veryfast", "-pix_fmt", "yuv420p", dest]).returncode == 0
            os.remove(raw)
            if not ok:
                return False
        seen.add((kind, item["id"]))
        files.append(dest)
        credits.append(f"{os.path.basename(dest)}\t{kind}\t{item['user']}\t{item['lic']}\t{item['page']}")
        return True

    for term, share in zip(terms, shares):
        source, query, vids_ok = args.source, term, False
        prefix, sep, rest = term.partition(":")  # ex.: "commons: Nossa Senhora Aparecida"
        if sep and prefix.strip().lower() in ("pixabay", "commons", "commonsvideo", "openverse"):
            source, query = prefix.strip().lower(), rest.strip()
            if source == "commonsvideo":  # vídeos do Commons só quando pedidos assim
                source, vids_ok = "commons", True
        if source != "pixabay":
            got = {"vid": 0, "img": 0}
            try:
                for kind, want in (("vid", round(share * pct / 100)), ("img", share)):
                    if kind == "vid" and (not vids_ok or not want):
                        continue
                    want = want if kind == "vid" else share - got["vid"]
                    found = sources.commons(query, kind == "vid") if source == "commons" else sources.openverse(query)
                    for item in found:
                        if got[kind] >= want:
                            break
                        if (kind, item["id"]) not in seen and add_free(kind, query, item):
                            got[kind] += 1
            except Exception as e:  # noqa: BLE001
                print(f"[{query}] erro em {source}: {e}", file=sys.stderr)
            print(f"[{source}: {query}] {got['img']} imagens + {got['vid']} vídeos")
            if not sum(got.values()):
                print(f"::warning::Sem resultados em {source} para '{query}'.")
            continue
        if not key:
            print(f"::warning::'{query}' precisa de PIXABAY_API_KEY.")
            continue
        term = query
        n_vid = round(share * pct / 100)
        n_img = share - n_vid
        imgs, vids = [], []
        try:
            if n_vid:
                good, fallback = [], []
                for h in search_videos(key, term, min(100, max(20, n_vid * 4))):
                    if ("vid", h["id"]) in seen or is_ai(h):
                        continue
                    pv = pick_video(h, vertical)
                    if pv:
                        (good if pv[0] == "ok" else fallback).append((h, pv[1]))
                pool = good + fallback
                pool.sort(key=lambda x: x[0].get("duration", 0) < args.clip)  # primeiro os que cobrem o clipe
                vids = pool[:n_vid]
                time.sleep(0.8)
            want_img = n_img + (n_vid - len(vids))  # imagens cobrem a falta de vídeos
            if want_img:
                for h in search_images(key, term, orientation, min(200, max(10, want_img * 3))):
                    if len(imgs) >= want_img:
                        break
                    if ("img", h["id"]) not in seen and not is_ai(h):
                        imgs.append(h)
                time.sleep(0.8)
        except Exception as e:  # noqa: BLE001
            print(f"[{term}] erro na pesquisa: {e}", file=sys.stderr)
            continue

        got_i = got_v = 0
        # intercala vídeo e imagem para dar ritmo
        for v, i in itertools.zip_longest(vids, imgs):
            if v is not None and add("vid", term, v[1], v[0], "mp4"):
                got_v += 1
            if i is not None and add("img", term, i["largeImageURL"], i, "jpg"):
                got_i += 1
        print(f"[{term}] {got_i} imagens + {got_v} vídeos")

    if not files:
        sys.exit("Nenhum material baixado.")

    seq = list(files)
    i = 0
    while len(seq) < needed:  # faltou material: repete a sequência
        seq.append(files[i % len(files)])
        i += 1

    with open(args.materials, "w", encoding="utf-8") as f:
        f.write(",".join(seq))
    with open(args.credits, "w", encoding="utf-8") as f:
        f.write("Imagens e vídeos (CC BY / BY-SA exigem crédito na descrição do vídeo):\n\n" + "\n".join(credits) + "\n")
    print(f"{len(files)} ficheiros únicos, {len(seq)} na sequência final")


if __name__ == "__main__":
    main()
