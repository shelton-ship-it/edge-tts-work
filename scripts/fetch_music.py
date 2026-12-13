#!/usr/bin/env python3
"""Procura música de fundo no Openverse (sem chave) e baixa o ficheiro.
Tenta primeiro CC0 / domínio público; se não houver, CC BY (exige atribuição).
Nunca usa licenças NC nem ND."""
import argparse
import os
import shutil
import subprocess
import sys
import time

import requests

API = "https://api.openverse.org/v1/audio/"
UA = {"User-Agent": "tts-video-pipeline"}


def search(query, lic, category):
    params = {"q": query[:200], "license": lic, "page_size": 20}  # 20 = máximo sem conta
    if category:
        params["category"] = category
    for _ in range(3):
        r = requests.get(API, params=params, timeout=30, headers=UA)
        if r.status_code == 429:
            time.sleep(30)
            continue
        r.raise_for_status()
        return r.json().get("results", [])
    sys.exit("Openverse: limite de pedidos atingido (429). Tenta mais tarde ou usa um ficheiro em bgm/.")


def download(url, dest):
    try:
        with requests.get(url, headers=UA, stream=True, timeout=120) as r:
            r.raise_for_status()
            with open(dest, "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
        if shutil.which("ffprobe"):  # confirma que é mesmo áudio
            p = subprocess.run(
                ["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries",
                 "stream=codec_type", "-of", "csv=p=0", dest],
                capture_output=True, text=True)
            if "audio" not in p.stdout:
                raise ValueError("o ficheiro não é áudio")
        return True
    except Exception as e:  # noqa: BLE001
        print(f"  falha ao baixar {url}: {e}", file=sys.stderr)
        if os.path.exists(dest):
            os.remove(dest)
        return False


def candidates(query, min_dur, max_dur):
    """Por ordem de preferência: faixas longas primeiro, depois curtas (são repetidas em loop)."""
    cache, seen = {}, set()
    for minimum in (min_dur, 30):
        for lic in ("cc0,pdm", "by"):
            for category in ("music", None):  # muitas faixas não têm categoria
                if (lic, category) not in cache:
                    cache[(lic, category)] = search(query, lic, category)
                for s in cache[(lic, category)]:
                    secs = (s.get("duration") or 0) / 1000  # a API devolve milissegundos
                    if s["id"] not in seen and s.get("url") and minimum <= secs <= max_dur:
                        seen.add(s["id"])
                        yield s, secs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--query", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--credits", required=True)
    ap.add_argument("--min-dur", type=int, default=90)
    ap.add_argument("--max-dur", type=int, default=900)
    args = ap.parse_args()

    for s, secs in candidates(args.query, args.min_dur, args.max_dur):
        if not download(s["url"], args.out):
            continue
        lic = f"{s.get('license', '?')} {s.get('license_version') or ''}".strip()
        lines = [f"Música: {s.get('title')} | {s.get('creator')} | {lic} | "
                 f"{s.get('foreign_landing_url')} | {secs:.0f}s (via Openverse)"]
        if s.get("license") == "by":
            lines.append("ATRIBUIÇÃO OBRIGATÓRIA, copiar para a descrição do vídeo: "
                         + (s.get("attribution") or lines[0]))
            print("::warning::Música CC BY: copia a atribuição de credits.txt para a descrição do vídeo.")
        with open(args.credits, "a", encoding="utf-8") as f:
            f.write("\n" + "\n".join(lines) + "\n")
        print("\n".join(lines))
        return

    sys.exit(f"Openverse: nenhuma música para '{args.query}' (usa menos palavras, ex.: 'ambient choir').")


if __name__ == "__main__":
    main()
