"""Fontes sem chave: Wikimedia Commons (imagens e vídeos) e Openverse (imagens)."""
import html
import os
import re
import time

import requests

UA = {"User-Agent": "tts-video-pipeline/1.0 (https://github.com/%s)"
      % os.environ.get("GITHUB_REPOSITORY", "shelton-ship-it/edge-tts-work")}
FREE = ("cc0", "public domain", "cc by ", "cc by-sa")  # nunca NC nem ND


def _get(url, params):
    for _ in range(3):
        r = requests.get(url, params=params, headers=UA, timeout=30)
        if r.status_code == 429:
            time.sleep(30)
            continue
        r.raise_for_status()
        return r.json()
    return {}


def _clean(s):
    return html.unescape(re.sub(r"<[^>]+>", "", s or "")).strip()[:80] or "?"


def commons(term, video):
    prop = "videoinfo" if video else "imageinfo"
    pre = "viprop" if video else "iiprop"
    p = {"action": "query", "format": "json", "generator": "search", "gsrnamespace": 6,
         "gsrlimit": 30, "gsrsearch": f"filetype:{'video' if video else 'bitmap'} {term}",
         "prop": prop, pre: "url|size|mime|extmetadata" + ("|derivatives" if video else "")}
    if not video:
        p["iiurlwidth"] = 1920
    pages = _get("https://commons.wikimedia.org/w/api.php", p).get("query", {}).get("pages", {})
    for page in sorted(pages.values(), key=lambda x: x.get("index", 0)):
        info = (page.get(prop) or [{}])[0]
        meta = info.get("extmetadata", {})
        lic = meta.get("LicenseShortName", {}).get("value", "")
        if not (lic.lower() + " ").startswith(FREE):
            continue
        if video:
            der = [d for d in info.get("derivatives", []) if 360 <= d.get("height", 0) <= 1080]
            url = max(der, key=lambda d: d["height"])["src"] if der else info.get("url")
            if info.get("duration", 0) < 4 or (not der and info.get("size", 0) > 120_000_000):
                continue
            ext = "mp4"
        else:
            mime = info.get("mime")
            if mime not in ("image/jpeg", "image/png") or min(info.get("width", 0), info.get("height", 0)) < 600:
                continue
            url, ext = info.get("thumburl") or info.get("url"), "jpg" if mime == "image/jpeg" else "png"
        yield {"id": f"c{page['pageid']}", "url": url, "ext": ext,
               "user": _clean(meta.get("Artist", {}).get("value")), "lic": lic,
               "page": info.get("descriptionurl", "")}


def openverse(term):
    p = {"q": term[:200], "license": "cc0,pdm,by,by-sa", "page_size": 20}
    for s in _get("https://api.openverse.org/v1/images/", p).get("results", []):
        if min(s.get("width") or 0, s.get("height") or 0) < 600 or not s.get("url"):
            continue
        ext = "png" if (s.get("filetype") == "png" or s["url"].lower().endswith(".png")) else "jpg"
        yield {"id": f"o{s['id']}", "url": s["url"], "ext": ext, "user": s.get("creator") or "?",
               "lic": f"CC {s.get('license', '').upper()} {s.get('license_version') or ''}".strip(),
               "page": s.get("foreign_landing_url", "")}
