"""One block face ("trecho") with its ten items, and the join of the ten layers."""

import math
import re
from dataclasses import dataclass

from .itens import BASE, POR_CHAVE, POR_CODIGO, rotulo, situacao, variavel
from .municipios import normalizar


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
