"""Reading IBGE's public WFS: paging, retries, disk cache and schema lookup.

The PGI's "Baixar shapefiles do mapa" button is a plain WFS GetFeature against
this GeoServer, one layer per state and per item, e.g.
CGEO:entorno_face_cd22_sc_3001.
"""

import gzip
import json
import os
import time

import httpx

from .itens import VARIAVEIS


WFS_URL = "https://geoservicos.ibge.gov.br/geoserver/CGEO/ows"
LAYER = "CGEO:entorno_face_cd22_{uf}_{var}"
PAGE_SIZE = 5000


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
            # 2026-12-17: every data request waited 20 s and came back as HTTP
            # 400 NoApplicableCode "(details omitted)", Penha included, while
            # DescribeFeatureType answered at once: the database behind
            # GeoServer timing out, not a bad request
            banco = r.status_code == 400 and 'exceptionCode="NoApplicableCode"' in corpo[:2000]
            if r.status_code >= 500 or banco or (r.status_code == 200 and engasgo):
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
