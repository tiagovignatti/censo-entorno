# brasil-municipal-mcp

Dados abertos dos municípios brasileiros, prontos para conversar com um
assistente de IA (via [MCP](https://modelcontextprotocol.io)) ou para usar na
linha de comando.

O primeiro módulo usa a **Pesquisa Urbanística do Entorno dos Domicílios** do
Censo 2022, que o IBGE passou a divulgar **trecho por trecho de rua** (face de
quadra) em 16/12/2026: calçada, obstáculo na calçada, rampa para cadeirante,
iluminação, pavimentação, bueiro, ponto de ônibus, ciclovia, circulação e
árvores.

## O que dá pra fazer

| Ferramenta | Pra quê |
|---|---|
| `entorno_minha_rua` | Como estava a minha rua no Censo 2022, trecho por trecho, numa mensagem pronta pro WhatsApp, com link de mapa. |
| `entorno_raio_x` | Os 10 itens no município inteiro e as ruas com mais moradores em trechos sem calçada (ou sem rampa, sem árvores...). |
| `entorno_exportar` | Um arquivo só com os 10 itens de todos os trechos: GeoJSON (QGIS), CSV (planilha) ou um mapa HTML pronto pra mostrar em reunião. |
| `entorno_dicionario` | O que cada item e cada código quer dizer, e de onde vêm os dados. |

Exemplo real (Rua Araranguá, Penha/SC):

```
*Rua Ararangua* — Penha/SC
4 trechos observados pelo IBGE no Censo 2022 · 43 moradores

Trecho 1 · Praia de Armacao · 8 moradores
✅ calçada · ⚠️ obstáculo na calçada · ❌ sem rampa · ✅ poste de luz · ✅ rua pavimentada · ✅ bueiro · 🌳 5 ou mais árvores
📍 https://www.openstreetmap.org/?mlat=-26.795786&mlon=-48.613349#map=19/-26.795786/-48.613349
...
Em resumo: 2 de 4 trechos sem calçada; 1 de 2 trechos com calçada têm rampa; 1 de 4 trechos sem árvores.
```

## Instalar

```sh
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/pytest            # roda offline, com dados reais gravados
```

Linha de comando:

```sh
.venv/bin/python lib/entorno.py raio-x Penha --uf SC
.venv/bin/python lib/entorno.py rua Penha "Rua Araranguá" --uf SC
.venv/bin/python lib/entorno.py exportar Penha --uf SC --formato html --foco calcada
```

No Claude Code:

```sh
claude mcp add brasil-municipal -- /caminho/para/brasil-municipal-mcp/bin/brasil-municipal-mcp
```

Em outro cliente MCP: `{"command": "/caminho/para/brasil-municipal-mcp/bin/brasil-municipal-mcp"}`.

A primeira consulta de um município baixa os dados do IBGE (10 camadas) e pode
demorar: Penha (3.221 trechos) levou 17 s e Florianópolis (19.334 trechos)
80 s, com 2 MB de cache. Depois fica em `~/.cache/brasil-municipal-mcp`
(`BRASIL_MUNICIPAL_MCP_CACHE` muda isso). Exportações vão para `~/Downloads`
(`BRASIL_MUNICIPAL_MCP_SAIDA` muda isso).

## De onde vêm os dados

O botão "Baixar shapefiles do mapa" da [Plataforma Geográfica Interativa do
IBGE](https://www.ibge.gov.br/apps/PUED/2022/) usa um serviço WFS público:

```
https://geoservicos.ibge.gov.br/geoserver/CGEO/ows
camada: CGEO:entorno_face_cd22_<uf>_<item>     ex.: CGEO:entorno_face_cd22_sc_3001
```

São 10 camadas por estado, uma por item, todas com o código `id_face` (21
dígitos: setor + quadra + face), o mesmo da Base de Faces de Logradouros. Este
projeto baixa as 10 de um município e junta tudo numa linha por trecho.

A coluna do município não tem o mesmo nome em todo lugar: GO, MG, PE, PR, RJ,
RS e SC usam `cod_mun`; os outros 20 estados usam `cod_munici`. O cliente lê o
esquema de cada estado (`DescribeFeatureType`) antes de filtrar.

Os códigos seguem o questionário da pesquisa e foram conferidos contra os
números que o IBGE publicou em 2025. Definições de cada item estão na [nota
metodológica do IBGE](https://www.ibge.gov.br/apps/PUED/2022/pdf/Notas_metodologicas_pesquisa_do_entorno_divulgacao_por_face_de_quadra_2026_rev02.pdf).

Nas exportações, `moradores` é o `total_pess` do IBGE, `enderecos` é o
`tot_endere` (CNEFE) e `domicilios` é o `tot_dpp`. A nota do IBGE descreve o
`tot_dpp` como moradores em domicílios particulares permanentes, mas os valores
são número de domicílios: em Penha/SC somam 11.452, contra 32.301 pessoas, e
nunca passam do número de endereços.

## Ressalvas

- É um retrato da coleta do Censo 2022 (ago/2022 a mai/2023), não da rua hoje.
- Iluminação pública quer dizer que existe ao menos um poste; pela metodologia
  do IBGE, poste com lâmpada quebrada conta como existente.
- Só entram trechos dos setores selecionados para a pesquisa (áreas urbanas,
  favelas e partes urbanizadas de setores rurais), onde moravam 86% dos
  brasileiros.
- Obstáculo e rampa só são observados onde há calçada.
- O IBGE classifica a divulgação por face de quadra como experimental.

Fonte: IBGE, Censo Demográfico 2022, Pesquisa Urbanística do Entorno dos
Domicílios.

## Licença

MIT. Veja [LICENSE](LICENSE). Os dados são do IBGE.
