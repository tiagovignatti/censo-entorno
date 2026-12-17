"""The censo-entorno command: raio-x, rua and exportar."""

import argparse
import json
import sys

from .consulta import Entorno
from .exportacao import exportar
from .itens import FOCOS
from .relatorios import buscar_rua, destaques, ruas_prioritarias, texto_rua


def main(argv=None):
    ap = argparse.ArgumentParser(prog="censo-entorno", description="Entorno dos domicílios (Censo 2022) por trecho de rua")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("raio-x"); a.add_argument("municipio"); a.add_argument("--uf")
    a.add_argument("--foco", default="calcada", choices=FOCOS); a.add_argument("--top", type=int, default=10)
    b = sub.add_parser("rua"); b.add_argument("municipio"); b.add_argument("rua"); b.add_argument("--uf")
    c = sub.add_parser("exportar"); c.add_argument("municipio"); c.add_argument("--uf")
    c.add_argument("--formato", default="geojson", choices=["geojson", "csv", "html"])
    c.add_argument("--foco", default="calcada", choices=FOCOS); c.add_argument("--destino")
    d = sub.add_parser("site", help="página 'minha rua' de cada município, para hospedar")
    d.add_argument("municipios", nargs="*", help='ex.: "Penha/SC"')
    d.add_argument("--lista", help="arquivo com um município por linha (# comenta)")
    d.add_argument("--destino", default="_site")
    args = ap.parse_args(argv)

    e = Entorno()
    if args.cmd == "site":
        from .pagina import construir_site
        consultas = list(args.municipios)
        if args.lista:
            with open(args.lista, encoding="utf-8") as fh:
                consultas += [x.split("#")[0].strip() for x in fh if x.split("#")[0].strip()]
        if not consultas:
            ap.error("informe ao menos um município, ou --lista")
        for x in construir_site(e, consultas, args.destino):
            print("%s: %s/%s/ (%d trechos)" % (x["municipio"], args.destino, x["slug"], x["trechos"]))
        return 0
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
    sys.exit(main())
