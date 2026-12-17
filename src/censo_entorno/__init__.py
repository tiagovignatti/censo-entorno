"""Pesquisa Urbanística do Entorno dos Domicílios (Censo 2022), block face by
block face.

On 2026-12-16 IBGE published this survey per "face de quadra" (one side of a
block, roughly corner to corner) in its Plataforma Geográfica Interativa (PGI),
as one public WFS layer per state and per item. This package fetches the ten
layers of one municipality, joins them by `id_face` (21 digits = setor + quadra
+ face, the same code as the Base de Faces de Logradouros) and turns the result
into reports, files and an MCP server.

    import censo_entorno as ce
    e = ce.Entorno()
    mun = e.municipio("Penha", "SC")
    faces, avisos = e.faces(mun)

Independent project; it is not maintained by IBGE. The MCP server lives in
censo_entorno.mcp_server and needs the optional `mcp` extra.
"""

from .consulta import Entorno, cache_padrao
from .exportacao import exportar, mapa_html, pasta_saida, propriedades
from .faces import Face, bonito, montar_faces, ponto_medio
from .itens import (BASE, FOCOS, FONTE, NOTA_METODOLOGICA, POR_CHAVE, POR_CODIGO,
                    RESSALVAS, VARIAVEIS, Variavel, rotulo, situacao, variavel)
from .municipios import Municipio, MunicipioNaoEncontrado, normalizar, resolver
from .relatorios import buscar_rua, destaques, resumo, ruas_prioritarias, texto_rua
from .wfs import LAYER, PAGE_SIZE, WFS_URL, EntornoClient, ErroIBGE, colunas_municipio

__version__ = "0.1.0"
