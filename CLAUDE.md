# censo-entorno

Python library, CLI and MCP server for IBGE's Censo 2022 "entorno dos
domicílios" survey per block face. Independent project, not IBGE's. Start with
HANDOFF.md if it is still in the repo.

## Layout

The package is `src/censo_entorno/`; the README has a table of its modules.

- Library first: `Entorno` (consulta.py) takes a municipality and returns the
  joined faces; reports and exports work on those faces.
- `cli.py` and `mcp_server.py` are thin layers on top. The MCP tools are coarse
  on purpose: one call does the whole job; the fiddly parts live in the library
  where they are tested.
- `pagina.py` + `modelos/` — the static "minha rua" page; `censo-entorno site`
  builds it. `.github/workflows/pages.yml` publishes the municipalities in
  `site/municipios.txt` to GitHub Pages on every push to main. Each new line
  there makes CI download that municipality from IBGE: ask Tiago before adding
  big cities. The map paints the faces on a canvas, by grid cell and colour:
  one SVG element per face was already slow in Florianópolis (19 thousand
  faces) and Rio has 152 thousand. The SVG on top only holds the chosen
  street and the markers.
- `bin/censo-entorno-mcp` — stdio launcher (uses `.venv` if present).
- `tests/` — offline tests on real responses captured from the WFS.

## Conventions

- Code, comments and docstrings of internal functions in English; everything a
  person reads (tool docstrings, outputs, README) in Brazilian Portuguese.
- Tool outputs always carry the source and the caveats (2022 snapshot; "poste"
  is not "lâmpada funcionando"). Do not drop them to save space.
- Tests must run offline. New behaviour gets a fixture captured from the real
  service, not invented data.
- `mcp>=2` (`MCPServer`), with the 1.x `FastMCP` import kept as fallback.
- `mcp` is an optional extra: the library and the CLI must import without it
  (a test checks this).

## The IBGE server is fragile

On launch day (2026-12-16) it timed out and returned connection-pool errors as
XML with HTTP 200. So:

- one request at a time, never in parallel;
- retries with backoff are already in `EntornoClient._pagina`; keep them;
- layers are cached on disk forever (the data is a fixed 2022 snapshot);
- do not loop over whole states or all of Brazil without asking Tiago.
