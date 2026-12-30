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
import time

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


# ---------------------------------------------------------------- Imagens (locais e Commons)
def baixar(url, **kw):
    """GET com novas tentativas quando o Commons limita os pedidos (429/5xx)."""
    for n in range(5):
        r = requests.get(url, headers=UA, **kw)
        if r.status_code != 429 and r.status_code < 500:
            break
        ra = r.headers.get("Retry-After", "")
        time.sleep(min(int(ra) if ra.isdigit() else 5 * (n + 1), 60))
    r.raise_for_status()
    return r


class Images:
    """Busca pinturas livres (domínio público / CC0) no Commons.
    Cada espaço aceita várias buscas ("q": [..]), palavras que o título deve ter ("any") e que não pode ter ("none").
    Uma mesma obra nunca é usada duas vezes no livro."""

    def __init__(self, cache, enabled=True):
        self.cache, self.enabled = cache, enabled
        self.used, self.taken, self.report = [], set(), []
        os.makedirs(cache, exist_ok=True)

    @staticmethod
    def _clean(s):
        return html.unescape(re.sub(r"<[^>]+>", " ", s or "")).replace("\n", " ").strip()

    @staticmethod
    def _short_artist(a):
        a = re.split(r"\s*[\(\[]|\s{2,}|;| - ", a)[0].strip()
        if re.search(r"unknown|anonym|desconhec", a, re.I):
            return ""
        return a[:60]

    @staticmethod
    def _short_title(name, obj):
        t = re.sub(r"\s+", " ", obj or "").strip()
        if not t:
            t = re.sub(r"\.(jpe?g|png)$", "", name, flags=re.I).replace("_", " ")
            parts = [x.strip() for x in t.split(" - ")]
            parts = [x for x in parts if not re.search(r"google art project|wga\d|walters|\bid\b|^y\d{4}", x, re.I)]
            t = parts[1] if len(parts) >= 3 else (parts[-1] if parts else t)
        t = re.sub(r"\s*\(.*?\)\s*$", "", t).strip()
        return t[:90]

    def _search(self, q):
        try:
            r = baixar("https://commons.wikimedia.org/w/api.php", timeout=40, params={
                "action": "query", "format": "json", "generator": "search", "gsrnamespace": 6, "gsrlimit": 40,
                "gsrsearch": f"filetype:bitmap {q}", "prop": "imageinfo", "iiprop": "url|size|mime|extmetadata",
                "iiurlwidth": 1920})
            return sorted(r.json().get("query", {}).get("pages", {}).values(), key=lambda p: p.get("index", 0))
        except Exception as e:  # noqa: BLE001
            print(f"::warning::Commons indisponível para '{q}': {e}", file=sys.stderr)
            return []

    def _local(self, key, slot):
        cap = json.load(open(os.path.join(ROOT, "images", "legendas.json"), encoding="utf-8"))[key]
        credit = {"title": cap, "artist": "", "license": "Public domain", "page": "", "caption": cap}
        if cap not in [c["caption"] for c in self.used]:
            self.used.append(credit)
        self.report.append(f"OK   {slot or '-'} | ficheiro local {key}.jpg | {cap}")
        return os.path.join(ROOT, "images", f"{key}.jpg"), credit

    def get(self, spec, slot=""):
        if not (self.enabled and spec):
            return None
        if spec.get("img"):
            return self._local(spec["img"], slot)
        opts = [spec] + [dict(a, q=a["q"]) for a in spec.get("alt", [])]
        for opt in opts:
            found = self._commons(opt, slot)
            if found:
                return found
        if spec.get("reserva"):
            return self._local(spec["reserva"], slot)
        return None

    def _commons(self, spec, slot):
        if not (self.enabled and spec and spec.get("q")):
            return None
        qs = spec["q"] if isinstance(spec["q"], list) else [spec["q"]]
        want = [w.lower() for w in spec.get("any", [])]
        ban = [w.lower() for w in spec.get("none", [])]
        for q in qs:
            for p in self._search(q):
                if p["pageid"] in self.taken:
                    continue
                info = (p.get("imageinfo") or [{}])[0]
                meta = info.get("extmetadata", {})
                lic = meta.get("LicenseShortName", {}).get("value", "")
                if not re.match(r"^(public domain|pd|cc0)", lic.strip().lower()):
                    continue  # livros: só domínio público / CC0
                if info.get("mime") not in ("image/jpeg", "image/png") or min(info.get("width", 0), info.get("height", 0)) < 700:
                    continue
                obj = self._clean(meta.get("ObjectName", {}).get("value"))
                desc = self._clean(meta.get("ImageDescription", {}).get("value"))
                hay = (p.get("title", "") + " " + obj + " " + desc).lower()
                must = spec.get("must", "").lower()
                artista = self._clean(meta.get("Artist", {}).get("value")).lower()
                if must and must not in hay and must not in artista:
                    continue
                if want and not any(w in hay for w in want):
                    continue
                if any(w in hay for w in ban):
                    continue
                url = info.get("thumburl") or info.get("url")
                path = os.path.join(self.cache, f"{p['pageid']}.jpg")
                try:
                    if not os.path.exists(path):
                        img = baixar(url, timeout=90)
                        time.sleep(1)
                        open(path, "wb").write(img.content)
                except Exception as e:  # noqa: BLE001
                    print(f"::warning::falha ao baixar {url}: {e}", file=sys.stderr)
                    continue
                self.taken.add(p["pageid"])
                name = p.get("title", "").replace("File:", "")
                title = self._short_title(name, obj)
                artist = self._short_artist(self._clean(meta.get("Artist", {}).get("value")))
                credit = {"title": title, "artist": artist, "license": lic, "page": info.get("descriptionurl", ""),
                          "caption": spec.get("caption") or title + (f" — {artist}" if artist else "")}
                self.used.append(credit)
                self.report.append(f"OK   {slot or '-'} | busca: {q} | {credit['caption']}")
                return path, credit
        self.report.append(f"SEM IMAGEM  {slot or '-'} | buscas: {' / '.join(qs)}")
        print(f"::warning::sem imagem livre para {slot}: {qs}", file=sys.stderr)
        return None


# ---------------------------------------------------------------- HTML
def esc(s):
    return html.escape(s, quote=False)


def nw(s):
    """Une as duas últimas palavras, para nenhuma ficar sozinha na última linha."""
    head, sep, last = s.rpartition(" ")
    if sep and len(last) <= 14 and len(head.split()) > 3:
        return head + "\u00a0" + last
    return s


def md(s):
    s = esc(nw(s))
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
        text = nw(" ".join((f'<sup>{n}</sup>' if multi else "") + esc(t) for n, t in vs))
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
        if t == "image":
            im = self.images.get(bl, "bloco")
            if not im:
                return ""
            return f'<figure class="inl"><img src="file://{im[0]}"><figcaption>{esc(im[1]["caption"])}</figcaption></figure>'
        if t == "box":
            k = bl.get("kind", "saiba")
            seal = '<div class="seal">!</div>' if k == "atencao" else ""
            return f'<div class="box {k}">{seal}<div class="bd"><div class="bt">{esc(bl["title"])}</div><p>{md(bl["x"])}</p></div></div>'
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
        if t == "obj":
            return f'<div class="obj"><span class="lb">O que dizem</span><p>“{md(bl["x"])}”</p></div>'
        if t == "curta":
            return f'<div class="curta"><span class="lb">Resposta curta</span><p>{md(bl["x"])}</p></div>'
        if t == "insist":
            return f'<div class="insist"><div class="lb">Se insistirem</div><p class="iq">“{md(bl["q"])}”</p><p class="ia">{md(bl["a"])}</p></div>'
        if t == "selo":
            seal = ('<svg class="seal" viewBox="0 0 60 60" xmlns="http://www.w3.org/2000/svg"><circle cx="30" cy="30" r="28" fill="#8c2f22"/>'
                    '<circle cx="30" cy="30" r="22" fill="none" stroke="#e8c9a0" stroke-width="1" stroke-dasharray="2 2.6"/>'
                    '<path d="M27 14h6v10h9v6h-9v17h-6V30h-9v-6h9z" fill="#f3dfc0"/></svg>')
            return f'<div class="selo">{seal}<div><span class="lb">Para guardar</span><p>{md(bl["x"])}</p></div></div><div class="cic">Catecismo da Igreja Católica · {esc(bl["cic"])}</div>'
        raise ValueError(f"Tipo de bloco desconhecido: {t}")

    def section(self, s, level="h2"):
        brk = " pb" if s.get("break") else ""
        inner = "".join(self.block(b) for b in s["blocks"])
        if s.get("cls"):
            brk += " " + s["cls"]
        return f'<div class="sec{brk}"><{level}>{esc(s["title"])}</{level}>{inner}</div>'

    def full(self, spec):
        img = self.images.get(spec, "página inteira")
        if not img:
            return ""
        return f'<section class="full"><div class="pw"><img src="file://{img[0]}"></div><div class="pc">{esc(img[1]["caption"])}</div></section>'

    def month_head(self, ch):
        if "intent" not in ch:
            return ""
        return f'<div class="mh"><div class="ms">{esc(ch["sub"])}</div><div class="mi"><span>Intenção do mês</span>{esc(ch["intent"])}</div></div>'

    def dev(self, s):
        tab = f'<div class="tab" style="top:{(s["m"]-1)*13}mm;background:{s["cor"]}">{esc(s["mes"][:3])}</div>'
        pct = s["yd"] / 365 * 100
        return (f'<div class="dv">{tab}<div class="dh"><div class="num" style="color:{s["cor"]}">{s["dev"]}</div>'
                f'<div class="dw"><b>{esc(s["wd"])}</b><br>{esc(s["mes"])} de 2027</div>'
                f'<div class="tp2" style="border-color:{s["cor"]};color:{s["cor"]}">{esc(s["tempo"])}</div></div>'
                f'<div class="bar"><div style="width:{pct:.1f}%;background:{s["cor"]}"></div></div><div class="cnt">dia {s["yd"]} de 365</div>'
                f'<h2 class="dvt">{esc(s["title"])}</h2><div class="vx" style="border-color:{s["cor"]}">{self.verse(s["ref"], plain=True)}</div>'
                f'<p class="refl">{esc(nw(s["x"]))}</p>'
                f'<div class="or"><span class="lb">Oração</span><p>{esc(nw(s["prayer"]))}</p></div>'
                f'<div class="gs"><span class="bx" style="border-color:{s["cor"]}"></span><div><span class="lb">Gesto de hoje</span><p>{esc(nw(s["gesture"]))}</p></div></div>'
                '<div class="nt">Hoje Deus me falou:<div class="ln"></div><div class="ln"></div><div class="ln"></div><div class="ln"></div><div class="ln"></div><div class="ln"></div></div></div>')

    def answer(self, s):
        sid = self.nid("a")
        self.toc.append((sid, f'{s["num"]}. {s["title"]}', "sub"))
        inner = "".join(self.block(b) for b in s["blocks"])
        arch = ('<svg class="arco" viewBox="0 0 80 90" xmlns="http://www.w3.org/2000/svg"><path d="M4 88V42C4 22 22 8 40 2c18 6 36 20 36 40v46z" fill="#0b1d5c"/>'
                '<path d="M10 82V43c0-16 15-28 30-33 15 5 30 17 30 33v39z" fill="none" stroke="#e3b341" stroke-width="1.2"/></svg>')
        head = f'<div class="qh" id="{sid}"><div class="qa">{arch}<span>{s["num"]}</span></div><h2 class="qt">{esc(s["title"])}</h2></div>'
        return f'<div class="ans">{head}{inner}</div>' + self.full(s.get("plate"))

    def intro(self, ch):
        return (f'<div class="hist"><div class="hs">{esc(ch["sub"])}</div><p>{esc(nw(ch["history"]))}</p></div>'
                f'<div class="exv"><span class="lb">Oração inicial · todos os dias</span><p>{esc(nw(ch["ini"]))}</p></div>'
                f'<div class="exv"><span class="lb">Oração final · todos os dias</span><p>{esc(nw(ch["fim"]))}</p></div>')

    def day(self, s):
        candles = ""
        for k in range(9):
            x = 6 + k * 14
            lit = k < s["day"]
            candles += f'<rect x="{x}" y="12" width="6" height="16" fill="{"#7a1f2b" if lit else "#e4d9cc"}"/>'
            if lit:
                candles += f'<path d="M{x+3} 1 C{x+8} 7 {x+6} 11 {x+3} 11 C{x} 11 {x-2} 7 {x+3} 1Z" fill="#d8961f"/>'
        svg = f'<svg class="velas" viewBox="0 0 130 30" xmlns="http://www.w3.org/2000/svg">{candles}</svg>'
        return (f'<div class="day">{svg}<div class="dn">{s["day"]}º dia</div><h2 class="dt">{esc(s["title"])}</h2>'
                f'{self.verse(s["ref"])}<p class="med"><span class="ini">{esc(s["x"][0])}</span>{esc(nw(s["x"][1:]))}</p>'
                f'<div class="exv"><span class="lb">O meu pedido</span><p>{esc(nw(s["prayer"]))}</p></div>'
                f'<div class="fita"><span class="lb">Gesto de hoje</span><p>{esc(nw(s["gesture"]))}</p></div>'
                '<div class="hoje">Hoje coloco diante de Deus:<div class="ln"></div><div class="ln"></div><div class="ln"></div></div>'
                '<div class="fecho">Pai Nosso · Ave Maria · Glória · Oração final</div></div>') + self.full(s.get("plate"))

    # ---- partes do livro
    def cover(self):
        b = self.b
        img = self.images.get(b.get("cover_image"), "capa")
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
            lis = "".join(f"<li>{esc(c['caption'])}</li>" for c in image_credits)
            imgs = f'<h4>Imagens</h4>{b.get("credits_images_note", "<p>Obras em domínio público (Wikimedia Commons):</p>")}<ul class="imgs">{lis}</ul>'
        return f'''<section class="cr"><h4>{esc(b["title"])}</h4>
          <p><strong>© {b["year"]} {esc(b["brand"])}. Todos os direitos reservados.</strong></p>
          <p>Esta obra, incluindo a seleção e organização dos textos, as orações, a diagramação, a capa e a marca, é protegida pela Lei nº 9.610/1998 (Lei de Direitos Autorais). É proibida a reprodução, a distribuição, a revenda ou o compartilhamento, total ou parcial, em qualquer meio, sem autorização prévia e por escrito de {esc(b["brand"])}.</p>
          <h4>Texto bíblico</h4><p>{esc(self.bible.credit)} O texto bíblico mantém a sua licença própria (CC BY 4.0) e não está coberto pela reserva de direitos acima.</p>
          {imgs}
          <h4>Aviso</h4><p>{esc(b["disclaimer"])}</p>
          <p class="fine">{esc(b["edition"])} · {b["year"]}</p></section>'''

    def toc_page(self):
        items = "".join(f'<li class="{x[2] if len(x) > 2 else "top"}"><span class="tl">{esc(x[1])}</span><a class="pn" href="#{x[0]}"></a></li>' for x in self.toc)
        return f'<section class="toc pb"><h2 class="tocT">Sumário</h2><ul>{items}</ul></section>'

    def plate(self, pl):
        im = self.images.get(pl["image"], "estampa")
        if not im:
            return ""
        verse = self.verse(pl["ref"]) if pl.get("ref") else ""
        note = f'<p class="pnote">{md(pl["note"])}</p>' if pl.get("note") else ""
        return f'''<section class="plate"><figure><img src="file://{im[0]}"><figcaption>{esc(im[1]["caption"])}</figcaption></figure>
          {ORNAMENT}<div class="pv">{verse}</div>{note}</section>'''

    def chapter(self, ch):
        cid = self.nid("c")
        self.toc.append((cid, f'{ch["num"]} · {ch["title"]}', "top"))
        img = self.images.get(ch.get("image"), f"abertura {ch['num']}")
        art = f'<figure><img src="file://{img[0]}"><figcaption>{esc(img[1]["caption"])}</figcaption></figure>' if img else ORNAMENT
        epi = ""
        if ch.get("epigraph"):
            epi = self.verse(ch["epigraph"]["ref"], plain=True)
        opener = f'''<section class="open" id="{cid}"><div class="roman">{ch["num"]}</div><div class="pnum">{self.b.get("chapter_label", "PARTE")}</div>
          <h1 class="chap">{esc(ch["title"])}</h1>{art}<div class="epi">{epi}</div>{self.month_head(ch)}</section>'''
        out, opened = [], False
        for sec in ch["sections"]:
            if "num" in sec or "day" in sec or "dev" in sec:
                if opened:
                    out.append("</section>")
                    opened = False
                out.append(self.dev(sec) if "dev" in sec else self.day(sec) if "day" in sec else self.answer(sec))
            elif "plate" in sec:
                if opened:
                    out.append("</section>")
                    opened = False
                out.append(self.plate(sec["plate"]))
            else:
                if not opened:
                    out.append('<section class="body">')
                    opened = True
                out.append(self.section(sec))
        if opened:
            out.append("</section>")
        body = (f'<section class="body">{self.intro(ch)}</section>' if "history" in ch else "") + "".join(out)
        return opener + body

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
        front = self.plain_group("Antes de começar", b["front"][:1]) + self.plain_group(b.get("howto_title", "Como usar este guia"), b["front"][1:])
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
        if self.b.get("theme"):
            css += open(os.path.join(HERE, self.b["theme"] + ".css"), encoding="utf-8").read()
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
    credits = [f"{c['caption']} | {c['license']} | {c['page']}" for c in images.used]
    open(os.path.join(a.out, f"{slug}-imagens.txt"), "w", encoding="utf-8").write("\n".join(images.report) + "\n")
    open(os.path.join(a.out, f"{slug}-creditos.txt"), "w", encoding="utf-8").write(
        f"{book['title']} · {book['brand']} · {datetime.date.today()}\n{bible.credit}\n\nImagens:\n" + "\n".join(credits) + "\n")
    print(f"OK: {pdf} ({pages} páginas, {len(images.used)} imagens)")


if __name__ == "__main__":
    main()
