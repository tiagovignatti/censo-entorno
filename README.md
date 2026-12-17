# censo-entorno

A **Pesquisa Urbanística do Entorno dos Domicílios** do Censo 2022, que o IBGE
passou a divulgar **trecho por trecho de rua** (face de quadra) em 16/12/2026:
calçada, obstáculo na calçada, rampa para cadeirante, iluminação, pavimentação,
bueiro, ponto de ônibus, ciclovia, circulação e árvores.

Este projeto junta as 10 camadas que o IBGE publica separadas e entrega tudo
numa linha por trecho, de três jeitos: como biblioteca Python, na linha de
comando e como servidor [MCP](https://modelcontextprotocol.io), para conversar
com um assistente de IA.

Projeto independente, não é mantido pelo IBGE.

**Veja funcionando:** https://tiagovignatti.github.io/censo-entorno/ — procure a
sua rua ou use a localização do celular, veja o mapa colorido por item e mande
o resultado no WhatsApp. A localização fica no aparelho: a página não tem
servidor e não envia nada.

## Ferramentas do servidor MCP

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
.venv/bin/pip install -e '.[dev]'   # biblioteca, CLI, servidor MCP e testes
.venv/bin/pytest                    # roda offline, com dados reais gravados
```

Só a biblioteca e a CLI dependem apenas do `httpx`; o servidor MCP é opcional
(`pip install -e '.[mcp]'`).

Linha de comando:

```sh
.venv/bin/censo-entorno raio-x Penha --uf SC
.venv/bin/censo-entorno rua Penha "Rua Araranguá" --uf SC
.venv/bin/censo-entorno exportar Penha --uf SC --formato html --foco calcada
```

Como biblioteca:

```python
import censo_entorno as ce

e = ce.Entorno()
mun = e.municipio("Penha", "SC")
faces, avisos = e.faces(mun)          # uma Face por trecho, com os 10 itens
print(ce.destaques(faces)[0])         # 41,3% dos trechos (35,9% dos moradores) não tinham calçada.
ce.exportar(faces, mun, "geojson", "penha.geojson")
```

Página "minha rua" de um ou mais municípios, pronta para hospedar em qualquer
servidor de arquivos estáticos (uma pasta por município e uma página inicial):

```sh
.venv/bin/censo-entorno site "Penha/SC" --destino _site
```

No Claude Code:

```sh
claude mcp add censo-entorno -- /caminho/para/censo-entorno/bin/censo-entorno-mcp
```

Em outro cliente MCP: `{"command": "/caminho/para/censo-entorno/bin/censo-entorno-mcp"}`.

A primeira consulta de um município baixa os dados do IBGE (10 camadas) e pode
demorar: Penha (3.221 trechos) levou 17 s e Florianópolis (19.334 trechos)
80 s, com 2 MB de cache. Depois fica em `~/.cache/censo-entorno`
(`CENSO_ENTORNO_CACHE` muda isso). Exportações vão para `~/Downloads`
(`CENSO_ENTORNO_SAIDA` muda isso).

## Organização do código

| Módulo | O que faz |
|---|---|
| `censo_entorno/itens.py` | Os 10 itens, seus códigos, a fonte e as ressalvas. |
| `censo_entorno/wfs.py` | Cliente do WFS: paginação, novas tentativas, cache em disco, nome da coluna do município em cada estado. |
| `censo_entorno/faces.py` | Um trecho (face de quadra) e a junção das 10 camadas por `id_face`. |
| `censo_entorno/relatorios.py` | Raio-x do município, ruas prioritárias, busca de rua e texto pro WhatsApp. |
| `censo_entorno/exportacao.py` | GeoJSON, CSV e mapa HTML. |
| `censo_entorno/municipios.py` | Nome ou código → município, pela API de localidades do IBGE. |
| `censo_entorno/consulta.py` | `Entorno`: entra um município, saem os trechos já juntados. |
| `censo_entorno/pagina.py` | A página "minha rua" (modelos em `censo_entorno/modelos/`). |
| `censo_entorno/cli.py` | O comando `censo-entorno`. |
| `censo_entorno/mcp_server.py` | As 4 ferramentas MCP (extra opcional `[mcp]`). |

## Página pública (GitHub Pages)

A cada push na `main`, o GitHub Actions (`.github/workflows/pages.yml`) roda os
testes, gera as páginas dos municípios listados em `site/municipios.txt` e
publica em https://tiagovignatti.github.io/censo-entorno/. Para incluir um
município, acrescente uma linha nesse arquivo. Os dados do IBGE ficam em cache
entre as execuções, então só o município novo é baixado.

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
