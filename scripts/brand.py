#!/usr/bin/env python3
"""Cria a marca de água e a faixa 'produção original' à medida do vídeo.
Uso: brand.py logo.png largura altura pasta_saida"""
import datetime
import os
import sys

from PIL import Image, ImageDraw, ImageFont

NOME = "Ave Maria Mater Dei"
TOPO = "PRODUÇÃO ORIGINAL"
RODAPE = f"© {datetime.date.today().year} · Todos os direitos reservados"
GOLD, WHITE, BLUE = (224, 172, 40, 255), (255, 255, 255, 255), (8, 24, 82, 225)

logo_path, W, H, out = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
base = min(W, H)
vertical = H > W
logo = Image.open(logo_path).convert("RGBA")


def font(size):
    here = os.path.dirname(os.path.abspath(__file__))
    for p in (os.path.join(here, "..", "mpt", "resource", "fonts", "Lora-Italic.ttf"),
              "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default(size)


# marca de água (80 % de opacidade)
s = round(base * 0.11)
wm = logo.resize((s, s), Image.LANCZOS)
wm.putalpha(wm.getchannel("A").point(lambda a: int(a * 0.8)))
wm.save(os.path.join(out, "wm.png"))

# faixa: logótipo à esquerda, três linhas de texto à direita
lines = [(TOPO, font(round(base * 0.024)), GOLD),
         (NOME, font(round(base * 0.048)), WHITE),
         (RODAPE, font(round(base * 0.022)), (215, 220, 235, 255))]
logo_s = round(base * 0.13)
pad = round(base * 0.022)
text_w = int(max(f.getlength(t) for t, f, _ in lines))
bw, bh = pad * 4 + logo_s + text_w, logo_s + pad * 2
banner = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
d = ImageDraw.Draw(banner)
d.rounded_rectangle([0, 0, bw - 1, bh - 1], radius=bh // 2, fill=BLUE,
                    outline=GOLD, width=max(2, base // 360))
small = logo.resize((logo_s, logo_s), Image.LANCZOS)
banner.alpha_composite(small, (pad, pad))
x = pad * 2 + logo_s
for (t, f, color), frac in zip(lines, (0.22, 0.51, 0.80)):
    d.text((x, bh * frac), t, font=f, fill=color, anchor="lm")
if bw > W * 0.94:
    bw, bh = int(W * 0.94), int(bh * W * 0.94 / bw)
    banner = banner.resize((bw, bh), Image.LANCZOS)
banner.save(os.path.join(out, "banner.png"))

# posições: longe das legendas (em baixo) e dos botões dos Reels
margin = round(base * 0.04)
wm_y = round(H * 0.09) if vertical else margin
bn_y = round(H * (0.15 if vertical else 0.07))
with open(os.path.join(out, "pos.txt"), "w") as f:
    f.write(f"{W - s - margin} {wm_y} {bn_y} {round(base * 0.04)}\n")
