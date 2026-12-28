#!/usr/bin/env python3
"""Gera um livro (PDF) a partir de books/<slug>.json.

- O texto bíblico vem SEMPRE do JSON da Bíblia (literal). Versículos ainda não conferidos são recusados.
- As imagens vêm do Wikimedia Commons (só domínio público / CC0). Se não houver rede, o livro sai sem elas.
- O código não muda de um livro para outro: tudo está em books/*.json.

Uso: python scripts/build_book.py books/guia-confissao.json --bible bible/biblia.json --out out
"""
import argparse
import datetime
import html
import json
import math
import os
import re
import sys

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
UA = {"User-Agent": "ave-maria-mater-dei-books/1.0 (https://github.com/%s)" % os.environ.get("GITHUB_REPOSITORY", "shelton-ship-it/edge-tts-work")}

# ---------------------------------------------------------------- Bíblia
BOOKS = {
    "Gn": "GEN", "Ex": "EXO", "Lv": "LEV", "Nm": "NUM", "Dt": "DEU", "Js": "JOS", "Jz": "JDG", "Rt": "RUT",
    "1Sm": "1SA", "2Sm": "2SA", "1Rs": "1KI", "2Rs": "2KI", "1Cr": "1CH", "2Cr": "2CH", "Esd": "EZR", "Ne": "NEH",
    "Tb": "TOB", "Jt": "JDT", "Est": "EST", "Jó": "JOB", "Jo": "JHN", "Sl": "PSA", "Pr": "PRO", "Ecl": "ECC",
    "Ct": "SNG", "Sb": "WIS", "Eclo": "SIR", "Is": "ISA", "Jr": "JER", "Lm": "LAM", "Br": "BAR", "Ez": "EZK",
    "Dn": "DAN", "Os": "HOS", "Jl": "JOL", "Am": "AMO", "Ab": "OBA", "Jn": "JON", "Mq": "MIC", "Na": "NAM",
    "Hab": "HAB", "Sf": "ZEP", "Ag": "HAG", "Zc": "ZEC", "Ml": "MAL", "1Mc": "1MA", "2Mc": "2MA",
    "Mt": "MAT", "Mc": "MRK", "Lc": "LUK", "At": "ACT", "Rm": "ROM", "1Cor": "1CO", "2Cor": "2CO", "Gl": "GAL",
    "Ef": "EPH", "Fl": "PHP", "Cl": "COL", "1Ts": "1TH", "2Ts": "2TH", "1Tm": "1TI", "2Tm": "2TI", "Tt": "TIT",
    "Fm": "PHM", "Hb": "HEB", "Tg": "JAS", "1Pd": "1PE", "2Pd": "2PE", "1Jo": "1JN", "2Jo": "2JN", "3Jo": "3JN",
    "Jd": "JUD", "Ap": "REV",
}
# "Jo" = Evangelho de João (JHN). "Jó" = Jó.


class Bible:
    def __init__(self, path):
        data = json.load(open(path, encoding="utf-8"))
        self.credit = data.get("credito", "")
        self.idx = {b["livro"]: b for b in data["livros"]}

    def verses(self, ref):
        m = re.match(r"^\s*(\d?\s?[A-Za-zÀ-ú]+)\s+(\d+),(\d+)(?:-(\d+))?\s*$", ref)
        if not m:
            raise ValueError(f"Referência inválida: {ref!r} (use o formato 'Lc 15,17-24')")
        abbr = m.group(1).replace(" ", "")
        code = BOOKS.get(abbr) or (abbr if abbr in self.idx else None)
        if not code:
            raise ValueError(f"Livro desconhecido em {ref!r}")
        cap, v1 = int(m.group(2)), int(m.group(3))
        v2 = int(m.group(4) or v1)
        chap = next((c for c in self.idx[code]["capitulos"] if c["cap"] == cap), None)
        if not chap:
            raise ValueError(f"Capítulo inexistente: {ref}")
        out = [v for v in chap["versiculos"] if v1 <= v["v"] <= v2]
        if not out:
            raise ValueError(f"Versículos inexistentes: {ref}")
        pend = [v["v"] for v in out if not v.get("conferido", True)]
        if pend:
            raise ValueError(f"{ref} contém versículos ainda não conferidos na edição ({pend}). Troque o trecho.")
        return [(v["v"], v["texto"].strip()) for v in out]


# ---------------------------------------------------------------- Imagens (Commons)
class Images:
    def __init__(self, cache, enabled=True):
        self.cache, self.enabled, self.used = cache, enabled, []
        os.makedirs(cache, exist_ok=True)

    @staticmethod
    def _clean(s):
        return html.unescape(re.sub(r"<[^>]+>", "", s or "")).strip()

    def get(self, spec):
        if not (self.enabled and spec and spec.get("q")):
            return None
        q = spec["q"]
        try:
            r = requests.get("https://commons.wikimedia.org/w/api.php", headers=UA, timeout=40, params={
                "action": "query", "format": "json", "generator": "search", "gsrnamespace": 6, "gsrlimit": 25,
                "gsrsearch": f"filetype:bitmap {q}", "prop": "imageinfo", "iiprop": "url|size|mime|extmetadata",
                "iiurlwidth": 1920})
            r.raise_for_status()
            pages = sorted(r.json().get("query", {}).get("pages", {}).values(), key=lambda p: p.get("index", 0))
        except Exception as e:  # noqa: BLE001
            print(f"::warning::Commons indisponível para '{q}': {e}", file=sys.stderr)
            return None
        for p in pages:
            info = (p.get("imageinfo") or [{}])[0]
            meta = info.get("extmetadata", {})
            lic = meta.get("LicenseShortName", {}).get("value", "")
            if not re.match(r"^(public domain|pd|cc0)", lic.strip().lower()):
                continue  # livros: só domínio público / CC0
            if info.get("mime") not in ("image/jpeg", "image/png") or min(info.get("width", 0), info.get("height", 0)) < 900:
                continue
            url = info.get("thumburl") or info.get("url")
            path = os.path.join(self.cache, f"{p['pageid']}.jpg")
            try:
                if not os.path.exists(path):
                    img = requests.get(url, headers=UA, timeout=90)
                    img.raise_for_status()
                    open(path, "wb").write(img.content)
            except Exception as e:  # noqa: BLE001
                print(f"::warning::falha ao baixar {url}: {e}", file=sys.stderr)
                continue
            credit = {"title": self._clean(p.get("title", "").replace("File:", "")), "artist": self._clean(meta.get("Artist", {}).get("value")),
                      "license": lic, "page": info.get("descriptionurl", "")}
            self.used.append(credit)
            return path, credit
        print(f"::warning::sem imagem livre para '{q}'.", file=sys.stderr)
        return None


# ---------------------------------------------------------------- HTML
def esc(s):
    return html.escape(s, quote=False)


def md(s):
    s = esc(s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"\*(.+?)\*", r"<em>\1</em>", s)
    return s.replace("\n", "<br>")


ORNAMENT = ('<svg class="orn" viewBox="0 0 120 12" xmlns="http://www.w3.org/2000/svg"><line x1="0" y1="6" x2="48" y2="6" stroke="#c9a227" stroke-width="0.8"/>'
            '<path d="M60 0 L66 6 L60 12 L54 6 Z" fill="#c9a227"/><line x1="72" y1="6" x2="120" y2="6" stroke="#c9a227" stroke-width="0.8"/></svg>')


def star_path(cx, cy, r):
    pts = []
    for i in range(10):
        rad = r if i % 2 == 0 else r * 0.42
        a = i * math.pi / 5
        pts.append(f"{cx + rad * math.sin(a):.1f},{cy - rad * math.cos(a):.1f}")
    return "M" + " L".join(pts) + " Z"


def star_ring(size=300, radius=128, r=7):
    c = size / 2
    stars = "".join(f'<path d="{star_path(c + radius * math.sin(math.radians(k * 30)), c - radius * math.cos(math.radians(k * 30)), r)}" fill="#e3b341"/>' for k in range(12))
    return f'<svg viewBox="0 0 {size} {size}" xmlns="http://www.w3.org/2000/svg">{stars}</svg>'


class Builder:
    def __init__(self, book, bible, images, logo):
        self.b, self.bible, self.images, self.logo = book, bible, images, logo
        self.toc = []  # (id, rótulo)
        self.n = 0

    def nid(self, p="s"):
        self.n += 1
        return f"{p}{self.n}"

    # ---- blocos
    def verse(self, ref, plain=False):
        vs = self.bible.verses(ref)
        multi = len(vs) > 1
        text = " ".join((f'<sup>{n}</sup>' if multi else "") + esc(t) for n, t in vs)
        cls = "verse" + (" epig" if plain else "")
        return f'<blockquote class="{cls}"><p>{text}</p><div class="ref">{esc(ref.replace(",", ", ", 1))}</div></blockquote>'

    def block(self, bl):
        t = bl["t"]
        if t == "p":
            return f"<p>{md(bl['x'])}</p>"
        if t == "h":
            return f"<h3>{esc(bl['x'])}</h3>"
        if t == "ul":
            return "<ul>" + "".join(f"<li>{md(i)}</li>" for i in bl["items"]) + "</ul>"
        if t == "ol":
            return "<ol>" + "".join(f"<li>{md(i)}</li>" for i in bl["items"]) + "</ol>"
        if t == "q":
            return '<ul class="q">' + "".join(f"<li><span class='cb'></span><span>{md(i)}</span></li>" for i in bl["items"]) + "</ul>"
        if t == "box":
            return f'<div class="box {bl.get("kind", "saiba")}"><div class="bt">{esc(bl["title"])}</div><p>{md(bl["x"])}</p></div>'
        if t == "verse":
            return self.verse(bl["ref"])
        if t == "prayer":
            return f'<div class="prayer"><div class="pt">{esc(bl["title"])}</div><p>{md(bl["x"])}</p></div>'
        if t == "dialog":
            rows = "".join(f'<tr><td class="who">{esc(w)}</td><td>{md(x)}</td></tr>' for w, x in bl["items"])
            return f'<table class="dialog">{rows}</table>'
        if t == "lines":
            return f'<div class="wl"><div class="wlt">{esc(bl["label"])}</div>' + '<div class="ln"></div>' * bl["n"] + "</div>"
        if t == "table":
            head = "".join(f"<th>{esc(h)}</th>" for h in bl["head"])
            rows = "".join("<tr>" + "".join(f"<td>{md(c)}</td>" for c in r) + "</tr>" for r in bl["rows"])
            return f'<table class="tbl{" tall" if bl.get("tall") else ""}"><tr>{head}</tr>{rows}</table>'
        if t == "steps":
            return '<div class="steps">' + "".join(f'<div class="step"><span class="sn">{esc(n)}</span><div><strong>{esc(a)}</strong><br>{esc(b)}</div></div>' for n, a, b in bl["items"]) + "</div>"
        if t == "faq":
            return "".join(f'<div class="faq"><div class="fq">{esc(q)}</div><div class="fa">{md(a)}</div></div>' for q, a in bl["items"])
        raise ValueError(f"Tipo de bloco desconhecido: {t}")

    def section(self, s, level="h2"):
        brk = " pb" if s.get("break") else ""
        inner = "".join(self.block(b) for b in s["blocks"])
        return f'<div class="sec{brk}"><{level}>{esc(s["title"])}</{level}>{inner}</div>'

    # ---- partes do livro
    def cover(self):
        b = self.b
        img = self.images.get(b.get("cover_image"))
        art = ""
        if img:
            art = f'<div class="arch"><img src="file://{img[0]}"></div>'
        else:
            art = f'<div class="ring">{star_ring()}<img class="clogo" src="file://{self.logo}"></div>'
        title = "".join(f"<div>{esc(l)}</div>" for l in b["cover_title"])
        logo_small = f'<img class="cl2" src="file://{self.logo}">' if img else ""
        return f'''<section class="cover"><div class="frame">
          <div class="brandtop">{logo_small}<span>{esc(b["brand"].upper())}</span></div>
          {art}
          <h1 class="ct">{title}</h1>{ORNAMENT}
          <div class="cs">{esc(b["subtitle"])}</div>
          <div class="ctag">{esc(b["tagline"])}</div>
          </div></section>'''

    def titlepage(self):
        b = self.b
        return f'''<section class="tp"><img class="tlogo" src="file://{self.logo}">
          <h1>{esc(b["title"])}</h1>{ORNAMENT}<div class="tsub">{esc(b["subtitle"])}</div>
          <div class="tbrand">{esc(b["brand"])}</div><div class="ted">{esc(b["edition"])} · {b["year"]}</div></section>'''

    def credits(self, image_credits):
        b = self.b
        imgs = ""
        if image_credits:
            lis = "".join(f"<li>{esc(c['title'])}; {esc(c['artist'] or 'autor desconhecido')}; {esc(c['license'])}. {esc(c['page'])}</li>" for c in image_credits)
            imgs = f'<h4>Imagens</h4><p>Obras de domínio público (Wikimedia Commons):</p><ul>{lis}</ul>'
        return f'''<section class="cr"><h4>{esc(b["title"])}</h4>
          <p><strong>© {b["year"]} {esc(b["brand"])}. Todos os direitos reservados.</strong></p>
          <p>Esta obra, incluindo a seleção e organização dos textos, as orações, a diagramação, a capa e a marca, é protegida pela Lei nº 9.610/1998 (Lei de Direitos Autorais). É proibida a reprodução, a distribuição, a revenda ou o compartilhamento, total ou parcial, em qualquer meio, sem autorização prévia e por escrito de {esc(b["brand"])}.</p>
          <h4>Texto bíblico</h4><p>{esc(self.bible.credit)} O texto bíblico mantém a sua licença própria (CC BY 4.0) e não está coberto pela reserva de direitos acima.</p>
          {imgs}
          <h4>Aviso</h4><p>{esc(b["disclaimer"])}</p>
          <p class="fine">{esc(b["edition"])} · {b["year"]}</p></section>'''

    def toc_page(self):
        items = "".join(f'<li><span class="tl">{esc(l)}</span><a class="pn" href="#{i}"></a></li>' for i, l in self.toc)
        return f'<section class="toc pb"><h2 class="tocT">Sumário</h2><ul>{items}</ul></section>'

    def chapter(self, ch):
        cid = self.nid("c")
        self.toc.append((cid, f'{ch["num"]} · {ch["title"]}'))
        img = self.images.get(ch.get("image"))
        art = f'<figure><img src="file://{img[0]}"><figcaption>{esc(ch["image"]["caption"])}</figcaption></figure>' if img else ORNAMENT
        epi = ""
        if ch.get("epigraph"):
            epi = self.verse(ch["epigraph"]["ref"], plain=True)
        opener = f'''<section class="open" id="{cid}"><div class="pnum">PARTE {ch["num"]}</div>
          <h1 class="chap">{esc(ch["title"])}</h1>{art}<div class="epi">{epi}</div></section>'''
        body = "".join(self.section(s) for s in ch["sections"])
        return opener + f'<section class="body">{body}</section>'

    def plain_group(self, title, sections, tid=None):
        if title:
            cid = tid or self.nid("c")
            self.toc.append((cid, title))
        out = ""
        for k, s in enumerate(sections):
            idat = ""
            if k == 0 and title:
                idat = f' id="{cid}"'
            out += f'<section class="plain pb"{idat}>{self.section(s, "h1")}</section>'
        return out

    def render(self):
        b = self.b
        front = self.plain_group("Antes de começar", b["front"][:1]) + self.plain_group("Como usar este guia", b["front"][1:])
        chapters = "".join(self.chapter(c) for c in b["chapters"])
        bonus_ids = ""
        bonus = ""
        for k, s in enumerate(b["bonus"]):
            bid = self.nid("c")
            self.toc.append((bid, ("Bônus: " if k == 0 else "") + s["title"]))
            bonus += f'<section class="plain pb" id="{bid}">{self.section(s, "h1")}</section>'
        ab = b["about"]
        about_id = self.nid("c")
        self.toc.append((about_id, ab["title"]))
        about = f'<section class="about pb" id="{about_id}"><img class="alogo" src="file://{self.logo}"><h1>{esc(ab["title"])}</h1>{ORNAMENT}<p>{md(ab["x"])}</p></section>'
        back = f'''<section class="back"><div class="frame"><img class="blogo" src="file://{self.logo}">
          <div class="bb">{esc(b["brand"].upper())}</div>{ORNAMENT}<div class="bt2">{esc(b["tagline"])}</div>
          <div class="br">© {b["year"]} {esc(b["brand"])}<br>Todos os direitos reservados</div></div></section>'''
        # a capa precisa ser gerada antes dos créditos (para listar a imagem dela)
        return front, chapters, bonus, about, back

    def build(self):
        cover = self.cover()
        front, chapters, bonus, about, back = self.render()
        credits = self.credits(self.images.used)
        toc = self.toc_page()
        title = self.titlepage()
        css = open(os.path.join(HERE, "book.css"), encoding="utf-8").read().replace("__FONTS__", os.path.join(ROOT, "fonts"))
        return f'<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><title>{esc(self.b["title"])}</title><style>{css}</style></head><body>{cover}{title}{credits}{toc}{front}{chapters}{bonus}{about}{back}</body></html>'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("book")
    ap.add_argument("--bible", default=os.path.join(ROOT, "bible", "biblia.json"))
    ap.add_argument("--out", default=os.path.join(ROOT, "out"))
    ap.add_argument("--logo", default=os.path.join(HERE, "logo.png"))
    ap.add_argument("--no-images", action="store_true")
    ap.add_argument("--html-only", action="store_true")
    a = ap.parse_args()

    book = json.load(open(a.book, encoding="utf-8"))
    os.makedirs(a.out, exist_ok=True)
    bible = Bible(a.bible)
    images = Images(os.path.abspath(os.path.join(a.out, "cache")), enabled=not a.no_images)
    bld = Builder(book, bible, images, os.path.abspath(a.logo))
    doc = bld.build()
    slug = book["slug"]
    open(os.path.join(a.out, f"{slug}.html"), "w", encoding="utf-8").write(doc)
    if a.html_only:
        return
    from weasyprint import HTML
    pdf = os.path.join(a.out, f"{slug}.pdf")
    rendered = HTML(string=doc, base_url=ROOT).render()
    rendered.write_pdf(pdf)
    pages = len(rendered.pages)
    credits = [f"{c['title']} | {c['artist']} | {c['license']} | {c['page']}" for c in images.used]
    open(os.path.join(a.out, f"{slug}-creditos.txt"), "w", encoding="utf-8").write(
        f"{book['title']} · {book['brand']} · {datetime.date.today()}\n{bible.credit}\n\nImagens:\n" + "\n".join(credits) + "\n")
    print(f"OK: {pdf} ({pages} páginas, {len(images.used)} imagens)")


if __name__ == "__main__":
    main()
