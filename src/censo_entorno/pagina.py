"""The "minha rua" web page: one static page per municipality, plus an index.

Each page is index.html and dados.json, with no server behind it, so any static
host serves it (the repository publishes to GitHub Pages from Actions). The
map is drawn from the faces' own lines, with no tile background.
"""

import datetime
import html
import json
import math
import os
from importlib import resources

from .faces import bonito
from .itens import FOCOS, FONTE, NOTA_METODOLOGICA, POR_CHAVE, RESSALVAS, VARIAVEIS
from .municipios import normalizar
from .relatorios import _fmt, _ordenar_ao_longo, _partes, _pct, ruas_prioritarias, texto_rua

REPOSITORIO = "https://github.com/tiagovignatti/censo-entorno"

# Headline pieces per item: (plural verb phrase, singular verb phrase).
TITULOS = {
    "calcada": ("não tinham calçada", "não tinha calçada"),
    "arvores": ("não tinham uma única árvore", "não tinha uma única árvore"),
    "obstaculo": ("tinham obstáculo no caminho", "tinha obstáculo no caminho"),
    "rampa": ("não tinham rampa para cadeirante", "não tinha rampa para cadeirante"),
    "iluminacao": ("não tinham poste de luz", "não tinha poste de luz"),
    "pavimentacao": ("não eram pavimentados", "não era pavimentado"),
    "bueiro": ("não tinham bueiro", "não tinha bueiro"),
    "ponto_onibus": ("não tinham ponto de ônibus", "não tinha ponto de ônibus"),
    "ciclovia": ("não tinham sinalização para bicicleta",
                 "não tinha sinalização para bicicleta"),
}
FRASES_FOCO = {
    "calcada": "não tinham calçada", "obstaculo": "tinham obstáculo na calçada",
    "rampa": "não tinham rampa para cadeirante", "arvores": "não tinham nenhuma árvore",
    "iluminacao": "não tinham poste de iluminação", "pavimentacao": "não eram pavimentados",
    "bueiro": "não tinham bueiro ou boca de lobo",
    "ponto_onibus": "não tinham ponto de ônibus ou van",
    "ciclovia": "não tinham sinalização para bicicleta",
}


def titulo(chave, pct, nome):
    """A headline that stays true to the number: '4 em cada 10 trechos...'.

    Under 10% it says '1 em cada N'; from 95% on it gives the percentage, since
    '10 em cada 10' would round away the faces that do have the item.
    """
    calcadas = POR_CHAVE[chave].so_com_calcada
    alvo = "calçadas" if calcadas else "trechos de rua"
    artigo = "das" if calcadas else "dos"
    plural, singular = TITULOS[chave]
    if pct == 0 or pct >= 95:
        return "%s%% %s %s de %s %s" % (_fmt(pct), artigo, alvo, nome, plural)
    if pct < 10:
        return "1 em cada %d %s de %s %s" % (round(100 / pct), alvo, nome, singular)
    n = round(pct / 10)
    return "%d em cada 10 %s de %s %s" % (n, alvo, nome, plural if n > 1 else singular)


def slug(municipio):
    return "%s-%s" % (normalizar(municipio.nome).lower().replace(" ", "-"),
                      municipio.uf.lower())


def dados(faces, municipio):
    """Everything the page needs, compact: faces as arrays, streets by index."""
    ruas = {}
    for f in faces:
        ruas.setdefault(f.logradouro, []).append(f)
    for lista in ruas.values():
        _ordenar_ao_longo(lista)
    nomes = sorted(ruas, key=normalizar)
    idx_rua = {n: i for i, n in enumerate(nomes)}
    locs = sorted({f.localidade for f in faces})
    idx_loc = {n: i for i, n in enumerate(locs)}

    # local projection in metres, origin at the north-west corner
    pts = [p for f in faces if f.geometria for l in f.geometria["coordinates"] for p in l]
    lon0, lat1 = min(p[0] for p in pts), max(p[1] for p in pts)
    latc = sum(p[1] for p in pts) / len(pts)
    kx, ky = 111320 * math.cos(math.radians(latc)), 110574

    def xy(p):
        return round((p[0] - lon0) * kx), round((lat1 - p[1]) * ky)

    def caminho(g):
        out = []
        for linha in g["coordinates"]:
            q = [xy(p) for p in linha]
            d = ["%d %d" % (b[0] - a[0], b[1] - a[1]) for a, b in zip(q, q[1:]) if a != b]
            out.append("M%d %dl%s" % (q[0][0], q[0][1], " ".join(d) or "0 0"))
        return "".join(out)

    ordem = [v.codigo for v in VARIAVEIS]
    linhas = []
    for nome in nomes:
        for f in ruas[nome]:
            if not f.geometria:
                continue
            lat, lon = f.ponto()
            linhas.append([idx_rua[nome], idx_loc[f.localidade], f.moradores,
                           "".join(f.codigos.get(c, "") or "_" for c in ordem),
                           "%.6f" % lat, "%.6f" % lon, caminho(f.geometria)])

    focos = {}
    for chave in FOCOS:
        v = POR_CHAVE[chave]
        n, r, m, mr = _partes(faces, chave)
        rk = ruas_prioritarias(faces, chave, 10)
        por_nome = {}
        for nome in nomes:
            por_nome.setdefault(bonito(nome), []).append(nome)
        ranking = []
        for g in rk["ruas"]:
            nome = next(x for x in por_nome[g["rua"]] if len(ruas[x]) == g["trechos_na_rua"])
            ranking.append([idx_rua[nome], g["moradores_afetados"], g["trechos_ruins"],
                            g["trechos_na_rua"]])
        focos[chave] = {
            "titulo": titulo(chave, _pct(r, n), municipio.nome) if n else
                      "Sem dados de %s em %s" % (v.nome.lower(), municipio.nome),
            "frase": "%s%% %s (%s%% dos moradores) %s." % (
                _fmt(_pct(r, n)), "dos trechos com calçada" if v.so_com_calcada else "dos trechos",
                _fmt(_pct(mr, m)), FRASES_FOCO[chave]),
            "pt": _pct(r, n), "pm": _pct(mr, m),
            "ranking": ranking, "semNome": rk["trechos_ruins_sem_nome_de_rua"],
        }

    W = max(xy(p)[0] for p in pts)
    H = max(xy(p)[1] for p in pts)
    padrao = focos["calcada"]["ranking"][0][0] if focos["calcada"]["ranking"] else None
    return {
        "mun": municipio.rotulo, "nome": municipio.nome, "codigo": municipio.codigo,
        "trechos": len(faces), "moradores": sum(f.moradores for f in faces),
        "fonte": FONTE, "nota": NOTA_METODOLOGICA, "ressalvas": RESSALVAS,
        "vars": [{"k": v.chave, "c": v.codigo, "nome": v.nome, "rot": v.rotulos,
                  "bons": sorted(v.bons), "so": v.so_com_calcada,
                  "fr": {c: list(t) for c, t in v.frases.items()}} for v in VARIAVEIS],
        "ordemFrases": ["calcada", "obstaculo", "rampa", "iluminacao", "pavimentacao",
                        "bueiro", "arvores", "ponto_onibus", "ciclovia", "circulacao"],
        "ruas": [[bonito(n), 1 if any(f.generico for f in ruas[n]) else 0] for n in nomes],
        "locs": [bonito(x) for x in locs],
        "focos": focos, "padrao": padrao, "W": W, "H": H, "f": linhas,
        # lon/lat -> map metres, for the "onde estou" button: x = (lon - p0) * p2, y = (p1 - lat) * p3
        "proj": [lon0, lat1, kx, ky],
    }, {i: texto_rua(n, ruas[n], municipio) for n, i in idx_rua.items()}


def _modelo(nome):
    return resources.files("censo_entorno").joinpath("modelos", nome).read_text(encoding="utf-8")


def _num(n):
    return "{:,}".format(n).replace(",", ".")


def _hoje():
    return datetime.date.today().strftime("%d/%m/%Y")


def escrever_pagina(faces, municipio, pasta):
    """Write index.html and dados.json for one municipality into `pasta`."""
    d, _ = dados(faces, municipio)
    os.makedirs(pasta, exist_ok=True)
    with open(os.path.join(pasta, "dados.json"), "w", encoding="utf-8") as fh:
        json.dump(d, fh, ensure_ascii=False, separators=(",", ":"))
    trocas = {
        "NOME": municipio.nome, "ROTULO": municipio.rotulo,
        "TITULO": d["focos"]["calcada"]["titulo"],
        "SUB": "O IBGE observou %s trechos de rua no município, onde moravam %s pessoas. "
               "Procure a sua rua ou toque numa linha do mapa."
               % (_num(d["trechos"]), _num(d["moradores"])),
        "CODIGO": municipio.codigo, "REPOSITORIO": REPOSITORIO, "GERADO": _hoje(),
    }
    pagina = _modelo("pagina.html")
    for k, v in trocas.items():
        pagina = pagina.replace("{{%s}}" % k, html.escape(v))
    with open(os.path.join(pasta, "index.html"), "w", encoding="utf-8") as fh:
        fh.write(pagina)
    return {"municipio": municipio.rotulo, "slug": slug(municipio), "trechos": d["trechos"],
            "moradores": d["moradores"], "titulo": d["focos"]["calcada"]["titulo"],
            "titulo_arvores": d["focos"]["arvores"]["titulo"]}


def construir_site(entorno, consultas, destino):
    """One page per municipality under destino/<slug>/, and destino/index.html."""
    feitos = []
    for consulta in consultas:
        mun = entorno.municipio(consulta)
        faces, _ = entorno.faces(mun)
        feitos.append(escrever_pagina(faces, mun, os.path.join(destino, slug(mun))))
    itens = "".join(
        '<li><a href="%s/"><b>%s</b><span>%s</span><small>%s trechos, %s moradores</small></a></li>'
        % (html.escape(x["slug"]), html.escape(x["municipio"]), html.escape(x["titulo"]),
           _num(x["trechos"]), _num(x["moradores"])) for x in feitos)
    indice = _modelo("indice.html").replace("{{ITENS}}", itens)
    for k, v in {"REPOSITORIO": REPOSITORIO, "GERADO": _hoje()}.items():
        indice = indice.replace("{{%s}}" % k, html.escape(v))
    with open(os.path.join(destino, "index.html"), "w", encoding="utf-8") as fh:
        fh.write(indice)
    return feitos
