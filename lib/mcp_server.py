"""MCP server for Brazilian municipal open data.

First module: the Censo 2022 street-level survey (entorno dos domicílios) that
IBGE opened face by face on 2026-12-16. See entorno.py for where the data
comes from and what the codes mean.

Run it with `bin/brasil-municipal-mcp`, or point a client at:

    {"command": "/path/to/brasil-municipal-mcp/bin/brasil-municipal-mcp"}

Design note: the tools take a municipality and do the whole job (fetch ten
layers, join them, summarise) rather than exposing the WFS. An agent paging
through a GeoServer one call at a time would be slow and would get the joins
wrong; the coarse tools keep that in entorno.py, where it is tested.
"""

import logging
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:                                             # mcp >= 2
    from mcp.server.mcpserver import MCPServer as _Server
except ImportError:                              # mcp 1.x called it FastMCP
    from mcp.server.fastmcp import FastMCP as _Server

import entorno as E                     # noqa: E402
from municipios import MunicipioNaoEncontrado  # noqa: E402

logging.getLogger("httpx").setLevel(logging.WARNING)   # one line per WFS page is noise

mcp = _Server("brasil-municipal")
_entorno = None


def _e():
    global _entorno
    if _entorno is None:
        _entorno = E.Entorno()
    return _entorno


def _carregar(municipio, uf):
    e = _e()
    mun = e.municipio(municipio, uf)
    faces, avisos = e.faces(mun)
    return mun, faces, avisos


def _erro(exc):
    return {"ok": False, "erro": str(exc)}


@mcp.tool()
def entorno_raio_x(municipio: str, uf: str | None = None, foco: str = "calcada",
                   top: int = 10) -> dict:
    """Raio-X da infraestrutura das ruas de um município (Censo 2022, IBGE).

    Para cada um dos 10 itens observados pelo IBGE em cada trecho de rua
    (calçada, obstáculo, rampa, iluminação, pavimentação, bueiro, ponto de
    ônibus, ciclovia, circulação, árvores) diz quantos trechos e quantos
    moradores estão em cada situação, e lista as ruas com mais moradores em
    trechos ruins para o item `foco`.

    `municipio` aceita nome ("Penha"), "Nome/UF" ou o código IBGE de 7 dígitos.
    `foco`: calcada, obstaculo, rampa, iluminacao, pavimentacao, bueiro,
    ponto_onibus, ciclovia ou arvores.

    A primeira consulta de um município baixa os dados do IBGE e pode levar
    alguns minutos; depois fica em cache. Ao responder, cite a fonte e as
    ressalvas (dados de 2022; poste não quer dizer luz funcionando).
    """
    if foco not in E.FOCOS:
        return _erro("foco deve ser um de: %s" % ", ".join(E.FOCOS))
    try:
        mun, faces, avisos = _carregar(municipio, uf)
    except (MunicipioNaoEncontrado, E.ErroIBGE) as exc:
        return _erro(exc)
    return {
        "ok": True, "municipio": mun.rotulo, "codigo_ibge": mun.codigo,
        "destaques": E.destaques(faces),
        "ruas_prioritarias": E.ruas_prioritarias(faces, foco, top),
        "resumo": E.resumo(faces),
        "fonte": E.FONTE, "ressalvas": E.RESSALVAS, "avisos": avisos,
    }


@mcp.tool()
def entorno_minha_rua(rua: str, municipio: str, uf: str | None = None) -> dict:
    """Como estava a minha rua no Censo 2022: trecho por trecho.

    Procura a rua pelo nome, sem ligar para acentos ou para "Rua"/"Av." na
    frente, e devolve `texto`, uma mensagem pronta para colar no WhatsApp
    (calçada, rampa, poste de luz, árvores... com link de mapa para cada
    trecho). Se várias ruas casarem com o nome, todas vêm em `ruas`.

    Mostre o `texto` como está. Ele já traz a fonte e a ressalva de que são
    dados de 2022.
    """
    try:
        mun, faces, _ = _carregar(municipio, uf)
    except (MunicipioNaoEncontrado, E.ErroIBGE) as exc:
        return _erro(exc)
    achadas = E.buscar_rua(faces, rua)
    if not achadas:
        return _erro("nenhuma rua de %s casa com %r nos trechos pesquisados pelo "
                     "IBGE. A rua pode estar fora dos setores da pesquisa, ou com "
                     "outro nome no cadastro do IBGE." % (mun.rotulo, rua))
    ruas = []
    for nome, lista in sorted(achadas.items(), key=lambda kv: -len(kv[1]))[:5]:
        ruas.append({
            "rua": E.bonito(nome), "trechos": len(lista),
            "moradores": sum(f.moradores for f in lista),
            "texto": E.texto_rua(nome, lista, mun),
            "detalhe": [dict(E.propriedades(f), mapa=f.link_mapa()) for f in lista],
        })
    return {"ok": True, "municipio": mun.rotulo, "texto": ruas[0]["texto"],
            "ruas": ruas, "mais_ruas_casaram": max(0, len(achadas) - 5)}


@mcp.tool()
def entorno_exportar(municipio: str, uf: str | None = None, formato: str = "geojson",
                     foco: str = "calcada", destino: str | None = None) -> dict:
    """Um arquivo com os 10 itens de todos os trechos do município.

    O IBGE publica uma camada por item; aqui elas vêm juntas, uma linha por
    trecho, com o código `id_face` (21 dígitos), que casa com a Base de Faces
    de Logradouros.

    formato: geojson (linhas, para QGIS), csv (planilha, com lat/lon do meio
    do trecho) ou html (mapa pronto, colorido pelo item `foco`, para abrir no
    navegador e mostrar em reunião).
    `destino`: arquivo ou pasta; o padrão é ~/Downloads (ou a pasta da
    variável BRASIL_MUNICIPAL_MCP_SAIDA).
    """
    if foco not in E.FOCOS:
        return _erro("foco deve ser um de: %s" % ", ".join(E.FOCOS))
    try:
        mun, faces, avisos = _carregar(municipio, uf)
        info = E.exportar(faces, mun, formato, destino, foco)
    except (MunicipioNaoEncontrado, E.ErroIBGE, ValueError) as exc:
        return _erro(exc)
    return dict(ok=True, municipio=mun.rotulo, avisos=avisos, **info)


@mcp.tool()
def entorno_dicionario() -> dict:
    """O que cada item quer dizer, os códigos do IBGE e de onde vêm os dados."""
    return {
        "fonte": E.FONTE,
        "nota_metodologica": E.NOTA_METODOLOGICA,
        "servico": {"wfs": E.WFS_URL, "camada": E.LAYER,
                    "nota": "uma camada por UF e por item; filtrar por cod_mun"},
        "colunas": {
            "id_face": "id_face: setor (15) + quadra (3) + face (3), o mesmo "
                       "código da Base de Faces de Logradouros",
            "moradores": "total_pess: pessoas recenseadas no trecho (domicílios "
                         "particulares e coletivos)",
            "domicilios": "tot_dpp: a nota do IBGE diz 'moradores em domicílios "
                          "particulares permanentes', mas os valores são número de "
                          "domicílios (em Penha/SC somam 11.452, contra 32.301 "
                          "pessoas, e nunca passam de tot_endere)",
            "enderecos": "tot_endere: endereços do trecho no CNEFE",
        },
        "definicoes": {
            "iluminacao": "ao menos um poste no trecho, na rua em frente ou no "
                          "canteiro; poste com lâmpada quebrada conta como existente",
            "obstaculo": "obstáculo permanente: desnível entre lotes, poste ou "
                         "árvore no caminho, largura livre abaixo de 80 cm, "
                         "buraco grave; carro estacionado, obra, lixo ou "
                         "ambulante não contam",
            "rampa": "rebaixamento da calçada para cadeirante, ou faixa elevada; "
                     "na esquina conta para os dois trechos; rebaixo para "
                     "garagem não conta",
        },
        "itens": [{"chave": v.chave, "codigo": v.codigo, "campo": v.campo,
                   "nome": v.nome, "valores": v.rotulos,
                   "bom_quando": sorted(v.bons),
                   "so_onde_ha_calcada": v.so_com_calcada} for v in E.VARIAVEIS],
        "codigo_0": "não se aplica (sem calçada) para obstáculo e rampa; "
                    "sem informação nos demais",
        "ressalvas": E.RESSALVAS,
    }


def main():
    mcp.run()


if __name__ == "__main__":
    main()
