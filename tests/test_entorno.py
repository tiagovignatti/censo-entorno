"""Tests run offline against real responses captured from the IBGE WFS
(tests/fixtures/penha_goias_ararangua.json: 8 faces on two streets of Penha/SC).
"""

import csv
import json
import os

import httpx
import pytest

import censo_entorno as E
from censo_entorno import wfs
from censo_entorno.municipios import Municipio, MunicipioNaoEncontrado, normalizar, resolver

AQUI = os.path.dirname(__file__)
FIX = json.load(open(os.path.join(AQUI, "fixtures", "penha_goias_ararangua.json"),
                     encoding="utf-8"))["layers"]
PENHA = Municipio("4212502", "Penha", "SC")


def esquema(uf):
    """Real DescribeFeatureType answer for the ten layers of one state."""
    return open(os.path.join(AQUI, "fixtures", "describe_%s.xsd" % uf), encoding="utf-8").read()


ERRO_BANCO = open(os.path.join(AQUI, "fixtures", "erro_banco_400.xml"), encoding="utf-8").read()


def servidor(falhas_antes=0, registro=None, erro_banco=False):
    """A fake GeoServer: serves the fixture layer named in typeNames, honouring
    count/startIndex, after `falhas_antes` failures: launch-day style XML with
    HTTP 200, or with `erro_banco` the real HTTP 400 of a database timeout."""
    estado = {"falhas": falhas_antes}

    def handler(request):
        q = dict(request.url.params)
        if registro is not None:
            registro.append(q)
        if estado["falhas"]:
            estado["falhas"] -= 1
            if erro_banco:
                return httpx.Response(400, text=ERRO_BANCO)
            return httpx.Response(200, text='<?xml version="1.0" ?><ServiceExceptionReport>'
                                  "Cannot get a connection, pool error Timeout waiting for "
                                  "idle object</ServiceExceptionReport>")
        if q["request"] == "DescribeFeatureType":
            return httpx.Response(200, text=esquema("sc"))
        var = q["typeNames"].rsplit("_", 1)[1]
        assert q["CQL_FILTER"] == "cod_mun='4212502'"
        feats = FIX[var]["features"]
        ini, n = int(q.get("startIndex", 0)), int(q.get("count", 10 ** 6))
        pagina = feats[ini:ini + n]
        return httpx.Response(200, json={"type": "FeatureCollection", "features": pagina,
                                         "numberMatched": len(feats),
                                         "numberReturned": len(pagina)})
    return httpx.Client(transport=httpx.MockTransport(handler))


def faces_penha(**kw):
    cli = E.EntornoClient(http=servidor(), sleep=lambda s: None, **kw)
    camadas = {v.codigo: cli.camada("SC", v.codigo, "4212502", geometria=v.codigo == E.BASE)
               for v in E.VARIAVEIS}
    return E.montar_faces(camadas)


def test_juntar_as_dez_camadas():
    faces, avisos = faces_penha()
    assert len(faces) == 8 and avisos == []
    assert all(len(f.codigos) == 10 for f in faces)
    f = next(x for x in faces if x.id_face == "421250205000010003002")
    assert f.logradouro == "RUA GOIAS" and f.moradores == 12
    assert f.rotulo("calcada") == "não"
    assert f.rotulo("obstaculo") == "não se aplica (sem calçada)"
    assert f.situacao("rampa") == "na"


def test_paginacao_e_cache(tmp_path):
    pedidos = []
    cli = E.EntornoClient(http=servidor(registro=pedidos), page_size=3,
                          cache_dir=str(tmp_path), sleep=lambda s: None)
    feats = cli.camada("SC", "3002", "4212502")
    assert len(feats) == 8
    assert [p["request"] for p in pedidos[:1]] == ["DescribeFeatureType"]
    paginas = pedidos[1:]
    assert [p["startIndex"] for p in paginas] == ["0", "3", "6"]
    assert paginas[0]["sortBy"] == "id_face" and paginas[0]["propertyName"] == "id_face,v3002"
    again = cli.camada("SC", "3002", "4212502")      # from cache, no new request
    assert again == feats and len(pedidos) == 4
    # a new client reads the column names from disk too
    E.EntornoClient(http=servidor(registro=pedidos), cache_dir=str(tmp_path),
                    sleep=lambda s: None).camada("SC", "3003", "4212502")
    assert [p["request"] for p in pedidos[4:]] == ["GetFeature"]


def test_coluna_do_municipio_muda_de_estado_para_estado():
    """20 states call it cod_munici; asking for cod_mun there is refused."""
    assert set(E.colunas_municipio(esquema("sc")).values()) == {"cod_mun"}
    sp = E.colunas_municipio(esquema("sp"))
    assert len(sp) == 10 and set(sp.values()) == {"cod_munici"}

    pedidos = []

    def handler(request):
        q = dict(request.url.params)
        pedidos.append(q)
        if q["request"] == "DescribeFeatureType":
            return httpx.Response(200, text=esquema("sp"))
        return httpx.Response(200, json={"type": "FeatureCollection", "features": [],
                                         "numberMatched": 0, "numberReturned": 0})

    cli = E.EntornoClient(http=httpx.Client(transport=httpx.MockTransport(handler)),
                          sleep=lambda s: None)
    cli.camada("SP", "3001", "3550308")
    cli.camada("SP", "3002", "3550308")
    assert [p["request"] for p in pedidos] == ["DescribeFeatureType", "GetFeature", "GetFeature"]
    assert pedidos[0]["typeNames"].count("entorno_face_cd22_sp_") == 10
    assert pedidos[1]["CQL_FILTER"] == "cod_munici='3550308'"


def test_tenta_de_novo_quando_o_ibge_engasga():
    esperas = []
    cli = E.EntornoClient(http=servidor(falhas_antes=2), sleep=esperas.append, pausa=1)
    assert len(cli.camada("SC", "2004", "4212502")) == 8
    assert esperas == [1, 2]


def test_tenta_de_novo_quando_o_banco_do_ibge_nao_responde():
    """The HTTP 400 NoApplicableCode of 2026-12-17 is a timeout, not a refusal."""
    esperas = []
    cli = E.EntornoClient(http=servidor(falhas_antes=3, erro_banco=True),
                          sleep=esperas.append, pausa=1)
    assert len(cli.camada("SC", "2004", "4212502")) == 8
    assert esperas == [1, 2, 4]


def test_desiste_com_mensagem_clara():
    cli = E.EntornoClient(http=servidor(falhas_antes=99), retries=2, sleep=lambda s: None)
    with pytest.raises(E.ErroIBGE, match="3 tentativas"):
        cli.camada("SC", "2004", "4212502")


def test_eixos_lat_lon_sao_corrigidos():
    feats = [{"geometry": {"type": "MultiLineString",
                           "coordinates": [[[-26.79, -48.61], [-26.80, -48.62]]]}}]
    wfs._corrigir_eixos(feats)
    assert feats[0]["geometry"]["coordinates"][0][0] == [-48.61, -26.79]
    wfs._corrigir_eixos(feats)                          # already lon/lat: unchanged
    assert feats[0]["geometry"]["coordinates"][0][0] == [-48.61, -26.79]


def test_resumo_e_destaques():
    faces, _ = faces_penha()
    r = E.resumo(faces)
    assert r["trechos"] == 8 and r["moradores"] == 115
    cal = {c["rotulo"]: c for c in r["indicadores"]["calcada"]["categorias"]}
    assert cal["sim"]["trechos"] == 5 and cal["sim"]["moradores"] == 88
    assert cal["não"]["trechos"] == 3 and cal["não"]["moradores"] == 27
    d = E.destaques(faces)
    assert d[0] == "37,5% dos trechos (23,5% dos moradores) não tinham calçada."
    # obstacle and ramp are over faces WITH a sidewalk (5 of them)
    assert d[1].startswith("100% dos trechos com calçada")
    assert d[2].startswith("80% dos trechos com calçada")


def test_ruas_prioritarias():
    faces, _ = faces_penha()
    r = E.ruas_prioritarias(faces, "calcada")
    assert [(g["rua"], g["moradores_afetados"], g["trechos_ruins"], g["trechos_na_rua"])
            for g in r["ruas"]] == [("Rua Ararangua", 15, 2, 4), ("Rua Goias", 12, 1, 4)]
    assert r["ruas"][0]["exemplo_mapa"].startswith("https://www.openstreetmap.org/")


def test_rua_generica_fica_fora_do_ranking():
    faces, _ = faces_penha()
    faces[1].nome_lo = "SEM DENOMINACAO"
    r = E.ruas_prioritarias(faces, "calcada")
    assert r["trechos_ruins_sem_nome_de_rua"] == 1
    assert "Rua Goias" not in [g["rua"] for g in r["ruas"]]


def test_sem_denominacao_numerada_tambem_e_generica():
    """IBGE numbers unnamed streets per census sector, so 'SEM DENOMINACAO 1'
    is many unrelated streets (real faces from Penha, sectors 7 km apart)."""
    fix = json.load(open(os.path.join(AQUI, "fixtures", "sem_denominacao.json"),
                         encoding="utf-8"))
    faces, _ = E.montar_faces({"3001": fix["3001"]["features"]})
    genericas = {f.nome_lo: f.generico for f in faces}
    assert genericas == {"SEM DENOMINACAO 1": True, "SEM DENIMINACAO 8": True,
                         "SEM DENOMINACAO UM": True, "SEM DENOMINAÇÃO 1": True,
                         "SEM NOME II": True, "PROJETADA T": False}
    r = E.ruas_prioritarias(faces, "calcada")
    assert r["ruas"] == [] and r["trechos_ruins_sem_nome_de_rua"] == 6
    # Borá/SP: IBGE split it as type "SEM", name "DENOMINACAO"
    bora, _ = E.montar_faces({"3001": fix["bora_3001"]["features"]})
    assert bora[0].logradouro == "SEM DENOMINACAO" and bora[0].generico


@pytest.mark.parametrize("consulta", ["goiás", "Rua Goiás", "R. GOIAS", "goias"])
def test_buscar_rua(consulta):
    faces, _ = faces_penha()
    achadas = E.buscar_rua(faces, consulta)
    assert list(achadas) == ["RUA GOIAS"] and len(achadas["RUA GOIAS"]) == 4


def test_texto_para_whatsapp():
    faces, _ = faces_penha()
    nome, lista = next(iter(E.buscar_rua(faces, "goias").items()))
    t = E.texto_rua(nome, lista, PENHA)
    assert t.startswith("*Rua Goias* — Penha/SC\n4 trechos observados pelo IBGE no Censo 2022 · 72 moradores")
    assert "❌ sem calçada" in t and "♿ rampa" not in t
    assert t.count("📍 https://www.openstreetmap.org/") == 4
    assert "Em resumo: 1 de 4 trechos sem calçada; 0 de 3 trechos com calçada têm rampa" in t
    # north to south: the first face is the northern one
    lats = [f.ponto()[0] for f in lista]
    assert lats == sorted(lats, reverse=True)


def test_ponto_medio():
    g = {"type": "MultiLineString", "coordinates": [[[0, 0], [0, 2]]]}
    assert E.ponto_medio(g) == (1.0, 0.0)


def test_exportar_os_tres_formatos(tmp_path):
    faces, _ = faces_penha()
    gj = E.exportar(faces, PENHA, "geojson", str(tmp_path))
    doc = json.load(open(gj["arquivo"], encoding="utf-8"))
    assert len(doc["features"]) == 8 and doc["codigo_ibge"] == "4212502"
    p = doc["features"][0]["properties"]
    assert {"calcada", "v3001", "arvores", "v4001", "id_face"} <= set(p)

    c = E.exportar(faces, PENHA, "csv", str(tmp_path))
    linhas = list(csv.DictReader(open(c["arquivo"], encoding="utf-8-sig")))
    assert len(linhas) == 8 and linhas[0]["lat"].startswith("-26.")

    h = E.exportar(faces, PENHA, "html", str(tmp_path), foco="rampa")
    pagina = open(h["arquivo"], encoding="utf-8").read()
    assert "leaflet" in pagina and "Rampa para cadeirante — Penha/SC" in pagina
    assert h["arquivo"].endswith("entorno_penha_sc_rampa.html")


def test_municipios():
    lista = [Municipio("4212502", "Penha", "SC"),
             Municipio("1200203", "Cruzeiro do Sul", "AC"),
             Municipio("4106001", "Cruzeiro do Sul", "PR"),
             Municipio("4211900", "São José", "SC")]
    assert resolver("penha", lista=lista).codigo == "4212502"
    assert resolver("4212502", lista=lista).nome == "Penha"
    assert resolver("Sao Jose/SC", lista=lista).codigo == "4211900"
    assert resolver("Cruzeiro do Sul", "pr", lista=lista).uf == "PR"
    with pytest.raises(MunicipioNaoEncontrado, match="Informe a UF"):
        resolver("Cruzeiro do Sul", lista=lista)
    with pytest.raises(MunicipioNaoEncontrado, match="Talvez: São José/SC"):
        resolver("José", lista=lista)
    assert normalizar("Rua São João, 12") == "RUA SAO JOAO 12"


def test_ferramentas_mcp_ponta_a_ponta():
    """The four tools are registered and one runs through the MCP layer."""
    import asyncio
    from censo_entorno import mcp_server

    async def rodar():
        nomes = {t.name for t in await mcp_server.mcp.list_tools()}
        assert {"entorno_raio_x", "entorno_minha_rua", "entorno_exportar",
                "entorno_dicionario"} <= nomes
        mcp_server._entorno = E.Entorno(
            client=E.EntornoClient(http=servidor(), sleep=lambda s: None),
            municipios=[PENHA])
        r = await mcp_server.mcp.call_tool("entorno_raio_x", {"municipio": "Penha"})
        return json.loads(r.content[0].text)

    try:
        out = asyncio.run(rodar())
    finally:
        mcp_server._entorno = None
    assert out["ok"] and out["municipio"] == "Penha/SC"
    assert out["ruas_prioritarias"]["ruas"][0]["rua"] == "Rua Ararangua"


def test_biblioteca_nao_precisa_do_mcp():
    """Importing the library must not pull in the optional mcp package."""
    import subprocess
    import sys
    raiz = os.path.dirname(AQUI)
    r = subprocess.run([sys.executable, "-I", "-c",
                        "import sys; sys.path.insert(0, sys.argv[1]); import censo_entorno, "
                        "censo_entorno.cli; print('mcp' in sys.modules)",
                        os.path.join(raiz, "src")], capture_output=True, text=True, check=True)
    assert r.stdout.strip() == "False"


@pytest.mark.parametrize("chave,pct,esperado", [
    # Penha/SC's real shares, live on 2026-12-16
    ("calcada", 41.3, "4 em cada 10 trechos de rua de Penha não tinham calçada"),
    ("arvores", 79.1, "8 em cada 10 trechos de rua de Penha não tinham uma única árvore"),
    ("obstaculo", 53.2, "5 em cada 10 calçadas de Penha tinham obstáculo no caminho"),
    ("rampa", 96.0, "96% das calçadas de Penha não tinham rampa para cadeirante"),
    ("iluminacao", 8.3, "1 em cada 12 trechos de rua de Penha não tinha poste de luz"),
    # edges: one in ten takes the singular, 0% and 100% stay as percentages
    ("bueiro", 12.0, "1 em cada 10 trechos de rua de Penha não tinha bueiro"),
    ("calcada", 0.0, "0% dos trechos de rua de Penha não tinham calçada"),
    ("calcada", 100.0, "100% dos trechos de rua de Penha não tinham calçada"),
])
def test_titulo_fica_fiel_ao_numero(chave, pct, esperado):
    from censo_entorno.pagina import titulo
    assert titulo(chave, pct, "de Penha") == esperado


def test_rio_de_janeiro_leva_artigo():
    from censo_entorno.pagina import de, em, titulo
    rio = Municipio("3304557", "Rio de Janeiro", "RJ")
    assert (de(rio), em(rio, True)) == ("do Rio de Janeiro", "no Rio de Janeiro/RJ")
    assert (de(PENHA), em(PENHA, True)) == ("de Penha", "em Penha/SC")
    assert titulo("calcada", 20.0, de(rio)) == \
        "2 em cada 10 trechos de rua do Rio de Janeiro não tinham calçada"


def test_site_estatico(tmp_path):
    from censo_entorno.pagina import construir_site
    e = E.Entorno(client=E.EntornoClient(http=servidor(), sleep=lambda s: None),
                  municipios=[PENHA])
    feitos = construir_site(e, ["Penha/SC"], str(tmp_path))
    assert [x["slug"] for x in feitos] == ["penha-sc"]

    d = json.load(open(tmp_path / "penha-sc" / "dados.json", encoding="utf-8"))
    assert d["mun"] == "Penha/SC" and d["trechos"] == 8 and len(d["f"]) == 8
    assert all(len(f[3]) == 10 for f in d["f"])                 # ten codes per face
    assert d["focos"]["calcada"]["titulo"] == \
        "4 em cada 10 trechos de rua de Penha não tinham calçada"   # 3 of 8 faces
    assert d["ruas"][d["padrao"]][0] == "Rua Ararangua"         # most residents without sidewalk

    pagina = (tmp_path / "penha-sc" / "index.html").read_text(encoding="utf-8")
    indice = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert "{{" not in pagina and "{{" not in indice
    assert "<title>Minha rua em Penha</title>" in pagina and "fetch('dados.json')" in pagina
    assert 'data-bytes="%d"' % os.path.getsize(tmp_path / "penha-sc" / "dados.json") in pagina
    assert 'href="penha-sc/"' in indice
    # comparison table: one row per item, the page's own share of residents
    assert indice.count('<tr><th scope="row">') == 9 and indice.count("<h3>") == 9
    assert feitos[0]["focos"]["calcada"]["pm"] == d["focos"]["calcada"]["pm"] == 23.5
    assert '<h3>Sem calçada</h3><ul><li><span>Penha/SC</span><i><b style="width:23.5%"></b></i><span>23,5%</span>' in indice
    assert '<th scope="row">Sem calçada</th><td>23,5%</td>' in indice


def test_projecao_da_pagina_cai_no_trecho():
    """The page turns a GPS fix into map metres with D.proj; a fix at a face's
    midpoint must land on that face's drawn line."""
    import math
    from censo_entorno.pagina import dados
    faces, _ = faces_penha()
    d, _ = dados(faces, PENHA)
    lon0, lat1, kx, ky = d["proj"]
    for f in d["f"]:
        x, y = (float(f[5]) - lon0) * kx, (lat1 - float(f[4])) * ky
        pts = []
        for seg in f[6].split("M")[1:]:
            ini, _, resto = seg.partition("l")
            px, py = map(int, ini.split())
            linha = [(px, py)]
            nums = list(map(int, resto.split()))
            for dx, dy in zip(nums[::2], nums[1::2]):
                px, py = px + dx, py + dy
                linha.append((px, py))
            pts.append(linha)

        def dist(a, b):
            vx, vy = b[0] - a[0], b[1] - a[1]
            L = vx * vx + vy * vy
            t = max(0, min(1, ((x - a[0]) * vx + (y - a[1]) * vy) / L)) if L else 0
            return math.hypot(a[0] + t * vx - x, a[1] + t * vy - y)
        menor = min(dist(a, b) for l in pts for a, b in zip(l, l[1:] or l))
        assert menor < 1.5, (f[4], f[5], menor)
