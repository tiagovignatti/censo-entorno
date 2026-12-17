"""One file per municipality with the ten items: GeoJSON, CSV or an HTML map."""

import csv
import html
import json
import os

from .faces import bonito
from .itens import FONTE, RESSALVAS, VARIAVEIS, rotulo, variavel
from .municipios import normalizar
from .relatorios import _fmt, _partes, _pct


def propriedades(f):
    p = {"id_face": f.id_face, "logradouro": f.nome, "logradouro_ibge": f.logradouro,
         "localidade": f.localidade, "cep": f.cep, "moradores": f.moradores,
         "domicilios": f.domicilios, "enderecos": f.enderecos}
    for v in VARIAVEIS:
        c = f.codigos.get(v.codigo, "")
        p[v.chave] = rotulo(v, c)
        p[v.campo] = c
    return p


def exportar(faces, municipio, formato="geojson", destino=None, foco="calcada"):
    """Write every face with all ten items in one file.

    geojson: lines with decoded labels and raw codes (v2001...).
    csv:     same columns plus lat/lon of the face's midpoint, no geometry.
    html:    a single-file map coloured by `foco`, to open in any browser.
    """
    formato = formato.lower()
    if formato not in ("geojson", "csv", "html"):
        raise ValueError("formato deve ser geojson, csv ou html")
    variavel(foco)
    if destino:
        destino = os.path.expanduser(destino)
    # a folder (existing, or a new path without an extension) gets a default name
    if not destino or os.path.isdir(destino) or not os.path.splitext(destino)[1]:
        pasta = destino or pasta_saida()
        nome = "entorno_%s_%s%s.%s" % (normalizar(municipio.nome).lower().replace(" ", "_"),
                                       municipio.uf.lower(),
                                       "_" + foco if formato == "html" else "", formato)
        destino = os.path.join(pasta, nome)
    os.makedirs(os.path.dirname(os.path.abspath(destino)), exist_ok=True)

    if formato == "geojson":
        doc = {"type": "FeatureCollection",
               "municipio": municipio.rotulo, "codigo_ibge": municipio.codigo,
               "fonte": FONTE, "ressalvas": RESSALVAS,
               "features": [{"type": "Feature", "geometry": f.geometria,
                             "properties": propriedades(f)} for f in faces]}
        with open(destino, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, ensure_ascii=False)
    elif formato == "csv":
        colunas = list(propriedades(faces[0]).keys()) + ["lat", "lon"] if faces else []
        with open(destino, "w", encoding="utf-8-sig", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=colunas)
            w.writeheader()
            for f in faces:
                linha = propriedades(f)
                p = f.ponto()
                linha["lat"], linha["lon"] = (round(p[0], 6), round(p[1], 6)) if p else ("", "")
                w.writerow(linha)
    else:
        with open(destino, "w", encoding="utf-8") as fh:
            fh.write(mapa_html(faces, municipio, foco))

    return {"arquivo": os.path.abspath(destino), "formato": formato,
            "trechos": len(faces), "bytes": os.path.getsize(destino)}


def pasta_saida():
    pasta = os.environ.get("CENSO_ENTORNO_SAIDA")
    if pasta:
        return os.path.expanduser(pasta)
    downloads = os.path.expanduser("~/Downloads")
    return downloads if os.path.isdir(downloads) else os.getcwd()


CORES = {"bom": "#1a9850", "ruim": "#d73027", "neutro": "#4575b4", "na": "#9e9e9e"}


def mapa_html(faces, municipio, foco="calcada"):
    v = variavel(foco)
    feats = []
    for f in faces:
        if not f.geometria:
            continue
        s = f.situacao(foco)
        popup = "<b>%s</b><br>%s<br>%d moradores<br>%s" % (
            html.escape(f.nome), html.escape(bonito(f.localidade)), f.moradores,
            "<br>".join(html.escape(x) for x in f.frases()))
        feats.append({"type": "Feature", "geometry": f.geometria,
                      "properties": {"c": CORES[s], "p": popup}})
    n, r, m, mr = _partes(faces, foco)
    bom = [v.rotulos[c] for c in sorted(v.bons)]
    legenda = [(CORES["bom"], "%s: %s" % (v.nome, ", ".join(bom))),
               (CORES["ruim"], "%s: %s" % (v.nome, ", ".join(
                   v.rotulos[c] for c in sorted(v.rotulos) if c not in v.bons))),
               (CORES["na"], "não se aplica / sem informação")]
    dados = json.dumps({"type": "FeatureCollection", "features": feats},
                       ensure_ascii=False, separators=(",", ":"))
    itens = "".join('<div><span style="background:%s"></span>%s</div>'
                    % (c, html.escape(t)) for c, t in legenda)
    ressalvas = "".join("<li>%s</li>" % html.escape(x) for x in RESSALVAS)
    titulo = "%s — %s" % (v.nome, municipio.rotulo)
    numero = ("%s%% dos trechos avaliados (%s%% dos moradores) estão em vermelho."
              % (_fmt(_pct(r, n)), _fmt(_pct(mr, m)))) if n else ""
    return MAPA_HTML % {"titulo": html.escape(titulo), "numero": html.escape(numero),
                        "itens": itens, "ressalvas": ressalvas,
                        "fonte": html.escape(FONTE), "dados": dados}


MAPA_HTML = """<!DOCTYPE html>
<html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>%(titulo)s</title>
<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.css">
<script src="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.js"></script>
<style>
 html,body{margin:0;height:100%%;font:15px/1.4 system-ui,sans-serif}
 #mapa{position:absolute;inset:0}
 .painel{position:absolute;z-index:1000;top:10px;left:50px;max-width:360px;background:#fff;
   padding:12px 14px;border-radius:8px;box-shadow:0 1px 6px rgba(0,0,0,.25)}
 .painel h1{font-size:17px;margin:0 0 6px}
 .painel p{margin:4px 0}
 .painel span{display:inline-block;width:22px;height:4px;margin-right:8px;vertical-align:middle}
 .painel details{margin-top:6px;font-size:13px;color:#444}
 .painel small{color:#666}
</style></head><body>
<div id="mapa"></div>
<div class="painel"><h1>%(titulo)s</h1><p>%(numero)s</p>%(itens)s
<details><summary>Ressalvas</summary><ul>%(ressalvas)s</ul></details>
<p><small>Fonte: %(fonte)s</small></p></div>
<script>
const dados = %(dados)s;
const mapa = L.map('mapa');
L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',
  {maxZoom: 19, attribution: '&copy; OpenStreetMap'}).addTo(mapa);
const camada = L.geoJSON(dados, {
  style: f => ({color: f.properties.c, weight: 5, opacity: .85}),
  onEachFeature: (f, l) => l.bindPopup(f.properties.p)
}).addTo(mapa);
mapa.fitBounds(camada.getBounds(), {padding: [20, 20]});
</script></body></html>
"""
