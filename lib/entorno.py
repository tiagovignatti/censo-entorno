"""Pesquisa Urbanística do Entorno dos Domicílios (Censo 2022), block face by
block face.

On 2026-12-16 IBGE published this survey per "face de quadra" (one side of a
block, roughly corner to corner) in its Plataforma Geográfica Interativa (PGI).
The PGI's "Baixar shapefiles do mapa" button is a plain WFS GetFeature against
a public GeoServer, so the same data can be read as GeoJSON and filtered by
municipality:

    https://geoservicos.ibge.gov.br/geoserver/CGEO/ows
    typeName = CGEO:entorno_face_cd22_<uf>_<var>     e.g. ..._sc_3001

There is one layer per state *per variable*, ten variables. Each layer repeats
the face's address attributes and carries one variable (v2001 ... v4001), keyed
by `id_face` (21 digits = setor + quadra + face, the same code as the Base de
Faces de Logradouros). This module fetches the ten layers for one municipality,
joins them by id_face and turns the result into something people can read.

The codes below come from the 2022 questionnaire (Pesquisa Urbanística do
Entorno dos Domicílios) and were checked against the data: state-level shares
match what IBGE published in 2025 for Santa Catarina. Code 0 is not in the
questionnaire; for obstacle and ramp it marks faces without a sidewalk (the
form skips those questions), elsewhere it is a handful of faces with no data.
"""

import csv
import gzip
import html
import json
import math
import os
import re
import sys
import time
from dataclasses import dataclass, field

import httpx

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from municipios import Municipio, normalizar  # noqa: E402

WFS_URL = "https://geoservicos.ibge.gov.br/geoserver/CGEO/ows"
LAYER = "CGEO:entorno_face_cd22_{uf}_{var}"
PAGE_SIZE = 5000

FONTE = ("IBGE, Censo Demográfico 2022, Pesquisa Urbanística do Entorno dos "
         "Domicílios, divulgação por face de quadra (16/12/2026)")
NOTA_METODOLOGICA = ("https://www.ibge.gov.br/apps/PUED/2022/pdf/Notas_metodologicas_"
                     "pesquisa_do_entorno_divulgacao_por_face_de_quadra_2026_rev02.pdf")
RESSALVAS = [
    "É um retrato da coleta do Censo 2022 (ago/2022 a mai/2023), não da rua hoje.",
    "Iluminação pública quer dizer que existe ao menos um poste; pela "
    "metodologia do IBGE, poste com lâmpada quebrada conta como existente.",
    "Só entram trechos dos setores selecionados para a pesquisa (áreas urbanas, "
    "favelas e partes urbanizadas de setores rurais), onde moravam 86% dos "
    "brasileiros.",
    "Obstáculo e rampa só são observados onde há calçada.",
    "O IBGE classifica a divulgação por face de quadra como experimental.",
]

SIM_NAO = {"1": "sim", "2": "não"}


@dataclass(frozen=True)
class Variavel:
    codigo: str            # "3001"
    chave: str             # "calcada"
    nome: str              # shown to people
    rotulos: dict          # code -> label
    bons: frozenset        # codes that count as fine; empty = neutral item
    so_com_calcada: bool = False
    frases: dict = field(default_factory=dict)   # code -> (icon, short text)

    @property
    def campo(self):
        return "v" + self.codigo


VARIAVEIS = [
    Variavel("2001", "circulacao", "Capacidade de circulação da via",
             {"1": "caminhão, ônibus e carga", "2": "carros de passeio ou van",
              "3": "pedestres, bicicletas e motos", "4": "aquavia"},
             frozenset(),
             frases={"3": ("🚶", "só pedestres, bicicletas e motos"),
                     "4": ("🛶", "aquavia")}),
    Variavel("2002", "pavimentacao", "Via pavimentada", SIM_NAO,
             frozenset({"1"}),
             frases={"1": ("✅", "rua pavimentada"), "2": ("❌", "rua sem pavimento")}),
    Variavel("2003", "bueiro", "Bueiro ou boca de lobo", SIM_NAO,
             frozenset({"1"}),
             frases={"1": ("✅", "bueiro"), "2": ("❌", "sem bueiro")}),
    Variavel("2004", "iluminacao", "Iluminação pública (poste)", SIM_NAO,
             frozenset({"1"}),
             frases={"1": ("✅", "poste de luz"), "2": ("❌", "sem poste de luz")}),
    Variavel("2005", "ponto_onibus", "Ponto de ônibus ou van", SIM_NAO,
             frozenset({"1"}),
             frases={"1": ("🚌", "ponto de ônibus")}),
    Variavel("2006", "ciclovia", "Via sinalizada para bicicletas", SIM_NAO,
             frozenset({"1"}),
             frases={"1": ("🚲", "sinalização para bicicleta")}),
    Variavel("3001", "calcada", "Calçada ou passeio", SIM_NAO,
             frozenset({"1"}),
             frases={"1": ("✅", "calçada"), "2": ("❌", "sem calçada")}),
    Variavel("3002", "obstaculo", "Obstáculo na calçada", SIM_NAO,
             frozenset({"2"}), so_com_calcada=True,
             frases={"1": ("⚠️", "obstáculo na calçada"),
                     "2": ("✅", "calçada livre")}),
    Variavel("3003", "rampa", "Rampa para cadeirante", SIM_NAO,
             frozenset({"1"}), so_com_calcada=True,
             frases={"1": ("♿", "rampa"), "2": ("❌", "sem rampa")}),
    Variavel("4001", "arvores", "Árvores no trecho",
             {"1": "nenhuma", "2": "1 a 2", "3": "3 a 4", "4": "5 ou mais"},
             frozenset({"2", "3", "4"}),
             frases={"1": ("❌", "sem árvores"), "2": ("🌱", "1 a 2 árvores"),
                     "3": ("🌳", "3 a 4 árvores"), "4": ("🌳", "5 ou mais árvores")}),
]
POR_CHAVE = {v.chave: v for v in VARIAVEIS}
POR_CODIGO = {v.codigo: v for v in VARIAVEIS}
BASE = "3001"        # the layer we keep geometry and address attributes from

# Items that can drive a ranking or a map: those with a "fine" value.
FOCOS = [v.chave for v in VARIAVEIS if v.bons]


def variavel(chave_ou_codigo):
    v = POR_CHAVE.get(chave_ou_codigo) or POR_CODIGO.get(chave_ou_codigo)
    if not v:
        raise ValueError("variável desconhecida: %s (use uma de: %s)"
                         % (chave_ou_codigo, ", ".join(POR_CHAVE)))
    return v


def rotulo(var, codigo):
    if codigo in var.rotulos:
        return var.rotulos[codigo]
    if var.so_com_calcada:
        return "não se aplica (sem calçada)"
    return "sem informação"


def situacao(var, codigo):
    """'bom', 'ruim', 'neutro' or 'na' (not applicable / no data)."""
    if codigo not in var.rotulos:
        return "na"
    if not var.bons:
        return "neutro"
    return "bom" if codigo in var.bons else "ruim"


# --------------------------------------------------------------------------
# Fetching

class ErroIBGE(RuntimeError):
    pass


class EntornoClient:
    """Reads the WFS layers for one municipality, with retries and a disk cache.

    The data is a fixed 2022 snapshot, so a layer is downloaded once and kept.
    The server struggled on launch day (connection-pool timeouts returned as
    XML with HTTP 200), so every page is retried with backoff and requests go
    one at a time.
    """

    def __init__(self, cache_dir=None, http=None, page_size=PAGE_SIZE,
                 retries=5, pausa=2.0, sleep=time.sleep):
        self.cache_dir = cache_dir
        self.http = http or httpx.Client(timeout=httpx.Timeout(120, connect=30))
        self.page_size = page_size
        self.retries = retries
        self.pausa = pausa
        self.sleep = sleep
        self._colunas = {}

    def coluna_municipio(self, uf, var):
        """Name of the municipality code column in one layer.

        IBGE did not name it the same everywhere: GO, MG, PE, PR, RJ, RS and SC
        use cod_mun, the other 20 states cod_munici (DescribeFeatureType,
        2026-12-16). One request per state reads the ten layers' schemas;
        the answer is kept on disk like the data.
        """
        uf = uf.lower()
        if uf not in self._colunas:
            self._colunas[uf] = self._ler_colunas(uf)
        col = self._colunas[uf].get(var)
        if not col:
            raise ErroIBGE("a camada %s não tem coluna de município (cod_mun ou "
                           "cod_munici)" % LAYER.format(uf=uf, var=var))
        return col

    def _ler_colunas(self, uf):
        cache = (os.path.join(self.cache_dir, "entorno", "colunas_%s.json" % uf)
                 if self.cache_dir else None)
        if cache and os.path.exists(cache):
            with open(cache, encoding="utf-8") as f:
                return json.load(f)
        xsd = self._pagina({
            "service": "WFS", "version": "2.0.0", "request": "DescribeFeatureType",
            "typeNames": ",".join(LAYER.format(uf=uf, var=v.codigo) for v in VARIAVEIS),
        }, xml=True)
        colunas = colunas_municipio(xsd)
        if cache:
            os.makedirs(os.path.dirname(cache), exist_ok=True)
            with open(cache, "w", encoding="utf-8") as f:
                json.dump(colunas, f)
        return colunas

    def camada(self, uf, var, cod_mun, geometria=False):
        """All features of one variable for one municipality."""
        cache = None
        if self.cache_dir:
            pasta = os.path.join(self.cache_dir, "entorno", cod_mun)
            cache = os.path.join(pasta, "%s%s.json.gz" % (var, ".geo" if geometria else ""))
            if os.path.exists(cache):
                with gzip.open(cache, "rt", encoding="utf-8") as f:
                    return json.load(f)

        params = {
            "service": "WFS", "version": "2.0.0", "request": "GetFeature",
            "typeNames": LAYER.format(uf=uf.lower(), var=var),
            "outputFormat": "application/json",
            "CQL_FILTER": "%s='%s'" % (self.coluna_municipio(uf, var), cod_mun),
            "sortBy": "id_face",           # paging needs a stable order
            "count": str(self.page_size),
        }
        if not geometria:
            params["propertyName"] = "id_face,v%s" % var

        features, inicio = [], 0
        while True:
            params["startIndex"] = str(inicio)
            pagina = self._pagina(params)
            lote = pagina.get("features", [])
            features += lote
            inicio += len(lote)
            total = pagina.get("numberMatched")
            if len(lote) < self.page_size or (isinstance(total, int) and inicio >= total):
                break

        if geometria:
            _corrigir_eixos(features)
        if cache:
            os.makedirs(os.path.dirname(cache), exist_ok=True)
            with gzip.open(cache, "wt", encoding="utf-8") as f:
                json.dump(features, f, ensure_ascii=False)
        return features

    def _pagina(self, params, xml=False):
        """One GET with retries. Returns parsed JSON, or the text when `xml`."""
        ultimo = None
        for tentativa in range(self.retries + 1):
            if tentativa:
                self.sleep(min(self.pausa * 2 ** (tentativa - 1), 60))
            try:
                r = self.http.get(WFS_URL, params=params)
            except httpx.TransportError as exc:          # timeouts, resets
                ultimo = "%s: %s" % (type(exc).__name__, exc)
                continue
            corpo = r.text.lstrip()
            if any(x in corpo[:2000] for x in ("Could not locate", "InvalidParameterValue",
                                                "Unknown namespace", "Illegal property name")):
                raise ErroIBGE("pedido recusado pelo IBGE: %s" % corpo[:300])
            # launch-day failures: an XML exception report with HTTP 200
            engasgo = ("ExceptionReport" in corpo[:2000] if xml
                       else corpo.startswith("<"))
            if r.status_code >= 500 or (r.status_code == 200 and engasgo):
                ultimo = "HTTP %d: %s" % (r.status_code, corpo[:300])
                continue
            if r.status_code != 200:
                raise ErroIBGE("HTTP %d do IBGE: %s" % (r.status_code, corpo[:300]))
            return corpo if xml else r.json()
        raise ErroIBGE("o servidor do IBGE não respondeu depois de %d tentativas "
                       "(último erro: %s)" % (self.retries + 1, ultimo))


def colunas_municipio(xsd):
    """{var: municipality column} from a DescribeFeatureType response."""
    import xml.etree.ElementTree as ET
    ns = {"xsd": "http://www.w3.org/2001/XMLSchema"}
    out = {}
    for tipo in ET.fromstring(xsd).iterfind("xsd:complexType", ns):
        var = tipo.get("name", "").removesuffix("Type").rsplit("_", 1)[-1]
        nomes = {e.get("name") for e in tipo.iterfind(".//xsd:element", ns)}
        col = next((c for c in ("cod_mun", "cod_munici") if c in nomes), None)
        if col:
            out[var] = col
    return out


def _corrigir_eixos(features):
    """Make sure coordinates are lon/lat.

    WFS 2.0 may hand back lat/lon for a geographic CRS. Anywhere in Brazil the
    longitude (-74 to -29) is smaller than the latitude (-34 to +6), so one
    point is enough to tell.
    """
    for f in features:
        g = f.get("geometry")
        if g and g.get("coordinates"):
            x, y = _primeiro_ponto(g["coordinates"])
            if x <= y:
                return
            break
    else:
        return
    for f in features:
        g = f.get("geometry")
        if g and g.get("coordinates"):
            g["coordinates"] = _trocar(g["coordinates"])


def _primeiro_ponto(c):
    while isinstance(c[0], list):
        c = c[0]
    return c[0], c[1]


def _trocar(c):
    if c and isinstance(c[0], (int, float)):
        return [c[1], c[0]] + list(c[2:])
    return [_trocar(x) for x in c]


# --------------------------------------------------------------------------
# Faces

PALAVRAS_MINUSCULAS = {"DA", "DE", "DO", "DAS", "DOS", "E"}
# Names that lump unrelated streets together. IBGE numbers unnamed streets
# within each census sector, so in Penha "SEM DENOMINACAO 1" is 43 faces in 15
# sectors up to 7 km apart; the suffix also comes as "UM", "II" or a typo
# ("SEM DENIMINACAO 8"). Hence a prefix match for those two. "RUA PROJETADA 3"
# is a real, distinct name in many cities, so only the bare word counts.
# In Borá/SP the split went wrong: type "SEM", name "DENOMINACAO".
_GENERICO = re.compile(r"SEM (DEN|NOME\b).*|S ?N|NAO IDENTIFICADO|PROJETADA|")
_SEM_NOME = re.compile(r"(^| )SEM (DEN|NOME\b)")


def bonito(texto):
    """'RUA JOAO MANOEL DE SOUZA' -> 'Rua Joao Manoel de Souza'.

    IBGE drops accents, so this cannot restore them; it only makes the name
    easier to read in a message.
    """
    palavras = (texto or "").split()
    return " ".join(p.lower() if i and p in PALAVRAS_MINUSCULAS else p.capitalize()
                    for i, p in enumerate(palavras))


@dataclass
class Face:
    id_face: str
    logradouro: str          # as IBGE writes it: "RUA GOIAS"
    nome_lo: str             # just the name part: "GOIAS"
    localidade: str
    cep: str
    moradores: int           # total_pess: everyone counted on the face
    # tot_dpp. IBGE's methodological note calls it "total de moradores residindo
    # em DPP", but it behaves as a count of occupied permanent private
    # households: in Penha it sums to 11,452 against 32,301 people, it never
    # exceeds tot_endere, and total_pess / tot_dpp has a median of 2.73.
    domicilios: int
    enderecos: int           # tot_endere: addresses on the face (CNEFE)
    geometria: dict
    codigos: dict            # "3001" -> "1"

    @property
    def nome(self):
        return bonito(self.logradouro)

    @property
    def generico(self):
        return bool(_GENERICO.fullmatch(normalizar(self.nome_lo))
                    or _SEM_NOME.search(normalizar(self.logradouro)))

    def codigo(self, chave):
        return self.codigos.get(variavel(chave).codigo, "")

    def rotulo(self, chave):
        v = variavel(chave)
        return rotulo(v, self.codigos.get(v.codigo, ""))

    def situacao(self, chave):
        v = variavel(chave)
        return situacao(v, self.codigos.get(v.codigo, ""))

    def ponto(self):
        """(lat, lon) halfway along the face."""
        return ponto_medio(self.geometria)

    def link_mapa(self):
        p = self.ponto()
        if not p:
            return None
        lat, lon = p
        return ("https://www.openstreetmap.org/?mlat=%.6f&mlon=%.6f#map=19/%.6f/%.6f"
                % (lat, lon, lat, lon))

    def frases(self):
        """Short icon + text items for a message, in a fixed order."""
        ordem = ["calcada", "obstaculo", "rampa", "iluminacao", "pavimentacao",
                 "bueiro", "arvores", "ponto_onibus", "ciclovia", "circulacao"]
        out = []
        for chave in ordem:
            v = POR_CHAVE[chave]
            f = v.frases.get(self.codigos.get(v.codigo, ""))
            if f:
                out.append("%s %s" % f)
        return out


def montar_faces(camadas):
    """Join the ten layers (var -> list of GeoJSON features) by id_face.

    The face list comes from the base layer (sidewalk), which also carries
    the geometry and the address. Returns (faces, avisos).
    """
    base = camadas[BASE]
    valores = {}
    for var, feats in camadas.items():
        campo = "v" + var
        for f in feats:
            p = f["properties"]
            valores.setdefault(p["id_face"], {})[var] = p.get(campo) or ""

    faces, avisos = [], []
    for f in base:
        p = f["properties"]
        partes = [p.get("nm_tipo_lo"), p.get("nm_titulo_"), p.get("nm_nome_lo")]
        faces.append(Face(
            id_face=p["id_face"],
            logradouro=" ".join(x for x in partes if x),
            nome_lo=p.get("nm_nome_lo") or "",
            localidade=p.get("dsc_locali") or "",
            cep=p.get("cd_cep") or "",
            moradores=_int(p.get("total_pess")),
            domicilios=_int(p.get("tot_dpp")),
            enderecos=_int(p.get("tot_endere")),
            geometria=f.get("geometry"),
            codigos=valores.get(p["id_face"], {}),
        ))

    for var in camadas:
        faltando = sum(1 for x in faces if var not in x.codigos)
        if faltando:
            avisos.append("%d trecho(s) sem a variável %s (%s)"
                          % (faltando, var, POR_CODIGO[var].nome))
    sobrando = set(valores) - {x.id_face for x in faces}
    if sobrando:
        avisos.append("%d trecho(s) aparecem em outras camadas mas não na de calçada"
                      % len(sobrando))
    return faces, avisos


def _int(x):
    try:
        return int(x)
    except (TypeError, ValueError):
        return 0


def ponto_medio(geometria):
    if not geometria or not geometria.get("coordinates"):
        return None
    linhas = geometria["coordinates"]
    if geometria.get("type") == "LineString":
        linhas = [linhas]
    pontos = [pt for linha in linhas for pt in linha]
    if len(pontos) == 1:
        return pontos[0][1], pontos[0][0]
    # equirectangular is plenty at the scale of one block
    k = math.cos(math.radians(pontos[0][1]))
    trechos = [math.hypot((b[0] - a[0]) * k, b[1] - a[1]) for a, b in zip(pontos, pontos[1:])]
    meta, andado = sum(trechos) / 2, 0.0
    for (a, b), d in zip(zip(pontos, pontos[1:]), trechos):
        if andado + d >= meta and d > 0:
            t = (meta - andado) / d
            return a[1] + t * (b[1] - a[1]), a[0] + t * (b[0] - a[0])
        andado += d
    return pontos[-1][1], pontos[-1][0]


# --------------------------------------------------------------------------
# Reports

def _pct(parte, todo):
    return round(100.0 * parte / todo, 1) if todo else 0.0


def resumo(faces):
    """Per item: how many faces and residents fall in each category."""
    total_f = len(faces)
    total_m = sum(f.moradores for f in faces)
    indicadores = {}
    for v in VARIAVEIS:
        cont = {}
        for f in faces:
            c = f.codigos.get(v.codigo, "")
            n, m = cont.get(c, (0, 0))
            cont[c] = (n + 1, m + f.moradores)
        categorias = []
        for c in sorted(cont, key=lambda c: (c not in v.rotulos, c)):
            n, m = cont[c]
            categorias.append({
                "codigo": c, "rotulo": rotulo(v, c), "situacao": situacao(v, c),
                "trechos": n, "pct_trechos": _pct(n, total_f),
                "moradores": m, "pct_moradores": _pct(m, total_m),
            })
        indicadores[v.chave] = {"nome": v.nome, "categorias": categorias}
    return {"trechos": total_f, "moradores": total_m, "indicadores": indicadores}


def _partes(faces, chave):
    """(faces judged, faces 'ruim', residents judged, residents 'ruim')."""
    julgadas = [f for f in faces if f.situacao(chave) in ("bom", "ruim")]
    ruins = [f for f in julgadas if f.situacao(chave) == "ruim"]
    return (len(julgadas), len(ruins), sum(f.moradores for f in julgadas),
            sum(f.moradores for f in ruins))


def destaques(faces):
    """A few plain sentences, the kind you would say at a neighborhood meeting."""
    out = []

    def frase(chave, texto, base="dos trechos"):
        n, r, m, mr = _partes(faces, chave)
        if n:
            out.append("%s%% %s (%s%% dos moradores) %s."
                       % (_fmt(_pct(r, n)), base, _fmt(_pct(mr, m)), texto))

    frase("calcada", "não tinham calçada")
    frase("obstaculo", "tinham obstáculo na calçada", "dos trechos com calçada")
    frase("rampa", "não tinham rampa para cadeirante", "dos trechos com calçada")
    frase("arvores", "não tinham nenhuma árvore")
    frase("iluminacao", "não tinham poste de iluminação")
    frase("pavimentacao", "não eram pavimentados")
    frase("bueiro", "não tinham bueiro ou boca de lobo")
    return out


def _fmt(x):
    return ("%.1f" % x).replace(".", ",").replace(",0", "")


def ruas_prioritarias(faces, foco="calcada", top=10):
    """Streets ranked by residents living on faces that fail `foco`.

    Unnamed streets ("RUA SEM DENOMINACAO") are left out of the ranking, since
    the same name lumps unrelated streets together; their count is returned.
    """
    variavel(foco)
    grupos, sem_nome = {}, 0
    for f in faces:
        if f.situacao(foco) != "ruim":
            continue
        if f.generico:
            sem_nome += 1
            continue
        g = grupos.setdefault(f.logradouro, {"rua": f.nome, "localidades": set(),
                                             "trechos_ruins": 0, "moradores_afetados": 0,
                                             "exemplo_mapa": f.link_mapa()})
        g["trechos_ruins"] += 1
        g["moradores_afetados"] += f.moradores
        if f.localidade:
            g["localidades"].add(bonito(f.localidade))
    totais = {}
    for f in faces:
        if f.logradouro in grupos:
            totais[f.logradouro] = totais.get(f.logradouro, 0) + 1
    ranking = sorted(grupos.items(), key=lambda kv: (-kv[1]["moradores_afetados"],
                                                    -kv[1]["trechos_ruins"], kv[0]))
    out = []
    for nome, g in ranking[:top]:
        g = dict(g)
        g["localidades"] = sorted(g["localidades"])
        g["trechos_na_rua"] = totais[nome]
        out.append(g)
    return {"foco": foco, "nome": POR_CHAVE[foco].nome, "ruas": out,
            "trechos_ruins_sem_nome_de_rua": sem_nome}


def buscar_rua(faces, consulta):
    """Faces whose street name contains every word of the query.

    "Rua Goiás", "goias" and "R. Goiás" all find RUA GOIAS. Returns
    {street name as IBGE writes it: [faces]}.
    """
    tipos = {"RUA", "R", "AVENIDA", "AV", "TRAVESSA", "TV", "SERVIDAO", "ESTRADA",
             "RODOVIA", "ROD", "ALAMEDA", "AL", "PRACA", "LARGO", "BECO", "VIA"}
    palavras = normalizar(consulta).split()
    while len(palavras) > 1 and palavras[0] in tipos:
        palavras = palavras[1:]
    if not palavras:
        return {}
    achadas = {}
    for f in faces:
        nome = normalizar(f.logradouro).split()
        if all(p in nome for p in palavras):
            achadas.setdefault(f.logradouro, []).append(f)
    for lista in achadas.values():
        _ordenar_ao_longo(lista)
    return achadas


def _ordenar_ao_longo(faces):
    """Sort a street's faces along its main direction, so 'trecho 1, 2, 3'
    follows the street instead of IBGE's codes."""
    pts = [(f, f.ponto()) for f in faces]
    com = [p for _, p in pts if p]
    if len(com) < 2:
        return
    lats, lons = [p[0] for p in com], [p[1] for p in com]
    eixo = 0 if (max(lats) - min(lats)) >= (max(lons) - min(lons)) else 1
    faces.sort(key=lambda f: (f.ponto() or (0, 0))[eixo], reverse=(eixo == 0))


def texto_rua(nome_ibge, faces, municipio):
    """A message ready to paste in WhatsApp (bold with *...*)."""
    moradores = sum(f.moradores for f in faces)
    linhas = ["*%s* — %s" % (bonito(nome_ibge), municipio.rotulo),
              "%d trecho%s observado%s pelo IBGE no Censo 2022 · %d morador%s"
              % (len(faces), "s" if len(faces) != 1 else "", "s" if len(faces) != 1 else "",
                 moradores, "es" if moradores != 1 else ""), ""]
    for i, f in enumerate(faces, 1):
        cab = "Trecho %d" % i
        if f.localidade:
            cab += " · %s" % bonito(f.localidade)
        cab += " · %d morador%s" % (f.moradores, "es" if f.moradores != 1 else "")
        linhas.append(cab)
        linhas.append(" · ".join(f.frases()))
        if f.link_mapa():
            linhas.append("📍 " + f.link_mapa())
        linhas.append("")

    resumo_rua = []
    n, r, _, _ = _partes(faces, "calcada")
    if n:
        resumo_rua.append("%d de %d trechos sem calçada" % (r, n))
    n, r, _, _ = _partes(faces, "rampa")
    if n:
        resumo_rua.append("%d de %d trechos com calçada têm rampa" % (n - r, n))
    n, r, _, _ = _partes(faces, "arvores")
    if n:
        resumo_rua.append("%d de %d trechos sem árvores" % (r, n))
    if resumo_rua:
        linhas.append("Em resumo: " + "; ".join(resumo_rua) + ".")
    linhas.append("_Fonte: IBGE, Censo 2022 (dados de 2022, não de hoje). "
                  "Poste de luz não quer dizer lâmpada funcionando._")
    return "\n".join(linhas)


# --------------------------------------------------------------------------
# Exports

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
    pasta = os.environ.get("BRASIL_MUNICIPAL_MCP_SAIDA")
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


# --------------------------------------------------------------------------
# Glue

def cache_padrao():
    return os.path.expanduser(os.environ.get("BRASIL_MUNICIPAL_MCP_CACHE",
                                             "~/.cache/brasil-municipal-mcp"))


class Entorno:
    """Municipality in, joined faces out. Keeps results for the process."""

    def __init__(self, client=None, municipios=None):
        self.client = client or EntornoClient(cache_dir=cache_padrao())
        self._municipios = municipios
        self._faces = {}

    def municipios(self):
        if self._municipios is None:
            import municipios as _m
            self._municipios = _m.carregar(cache_dir=self.client.cache_dir)
        return self._municipios

    def municipio(self, nome, uf=None):
        import municipios as _m
        return _m.resolver(nome, uf, self.municipios())

    def faces(self, municipio):
        if municipio.codigo not in self._faces:
            camadas = {}
            for v in VARIAVEIS:
                camadas[v.codigo] = self.client.camada(
                    municipio.uf, v.codigo, municipio.codigo, geometria=(v.codigo == BASE))
            self._faces[municipio.codigo] = montar_faces(camadas)
        return self._faces[municipio.codigo]


def _main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Entorno dos domicílios (Censo 2022) por trecho de rua")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("raio-x"); a.add_argument("municipio"); a.add_argument("--uf")
    a.add_argument("--foco", default="calcada", choices=FOCOS); a.add_argument("--top", type=int, default=10)
    b = sub.add_parser("rua"); b.add_argument("municipio"); b.add_argument("rua"); b.add_argument("--uf")
    c = sub.add_parser("exportar"); c.add_argument("municipio"); c.add_argument("--uf")
    c.add_argument("--formato", default="geojson", choices=["geojson", "csv", "html"])
    c.add_argument("--foco", default="calcada", choices=FOCOS); c.add_argument("--destino")
    args = ap.parse_args(argv)

    e = Entorno()
    mun = e.municipio(args.municipio, args.uf)
    faces, avisos = e.faces(mun)
    for x in avisos:
        print("aviso:", x, file=sys.stderr)
    if args.cmd == "raio-x":
        print("%s: %d trechos, %d moradores" % (mun.rotulo, len(faces), sum(f.moradores for f in faces)))
        for linha in destaques(faces):
            print("•", linha)
        r = ruas_prioritarias(faces, args.foco, args.top)
        print("\nRuas com mais moradores em trechos ruins para: %s" % r["nome"])
        for i, g in enumerate(r["ruas"], 1):
            print("%2d. %s — %d moradores em %d de %d trechos"
                  % (i, g["rua"], g["moradores_afetados"], g["trechos_ruins"], g["trechos_na_rua"]))
    elif args.cmd == "rua":
        achadas = buscar_rua(faces, args.rua)
        if not achadas:
            print("nenhuma rua encontrada para %r" % args.rua)
            return 1
        for nome, lista in achadas.items():
            print(texto_rua(nome, lista, mun))
            print("\n" + "-" * 40 + "\n")
    else:
        print(json.dumps(exportar(faces, mun, args.formato, args.destino, args.foco),
                         ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(_main())
