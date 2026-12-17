# brasil-municipal-mcp

MCP server (and CLI) for Brazilian municipal open data. First module: IBGE's
Censo 2022 "entorno dos domicílios" survey per block face. Start with
HANDOFF.md if it is still in the repo.

## Layout

- `lib/entorno.py` — WFS client, code dictionary, join of the 10 layers,
  reports (raio-x, street text), exports (GeoJSON, CSV, HTML map), CLI.
- `lib/municipios.py` — name/code -> municipality, via the IBGE localidades API.
- `lib/mcp_server.py` — the MCP tools. Coarse on purpose: one call does the
  whole job; the fiddly parts live in entorno.py where they are tested.
- `bin/brasil-municipal-mcp` — stdio launcher (uses `.venv` if present).
- `tests/` — offline tests on real responses captured from the WFS.

## Conventions

- Code, comments and docstrings of internal functions in English; everything a
  person reads (tool docstrings, outputs, README) in Brazilian Portuguese.
- Tool outputs always carry the source and the caveats (2022 snapshot; "poste"
  is not "lâmpada funcionando"). Do not drop them to save space.
- Tests must run offline. New behaviour gets a fixture captured from the real
  service, not invented data.
- `mcp>=2` (`MCPServer`), with the 1.x `FastMCP` import kept as fallback.

## The IBGE server is fragile

On launch day (2026-12-16) it timed out and returned connection-pool errors as
XML with HTTP 200. So:

- one request at a time, never in parallel;
- retries with backoff are already in `EntornoClient._pagina`; keep them;
- layers are cached on disk forever (the data is a fixed 2022 snapshot);
- do not loop over whole states or all of Brazil without asking Tiago.
