"""Resolve a municipality name ("Penha", "São José/SC", "4212502") to its IBGE
code and state.

The list comes from the IBGE localidades API and is cached on disk: it changes
only when a municipality is created, which is rare enough to ignore.
"""

import json
import os
import re
import unicodedata
from dataclasses import dataclass

import httpx

LOCALIDADES_URL = ("https://servicodados.ibge.gov.br/api/v1/localidades/"
                   "municipios?view=nivelado")

UFS = {
    "AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO", "MA", "MT", "MS", "MG",
    "PA", "PB", "PR", "PE", "PI", "RJ", "RN", "RS", "RO", "RR", "SC", "SP", "SE",
    "TO",
}


@dataclass(frozen=True)
class Municipio:
    codigo: str      # 7 digits, e.g. "4212502"
    nome: str        # with accents, as IBGE spells it
    uf: str          # "SC"

    @property
    def rotulo(self):
        return "%s/%s" % (self.nome, self.uf)


class MunicipioNaoEncontrado(ValueError):
    pass


def normalizar(texto):
    """Upper case, no accents, no punctuation, single spaces.

    IBGE's street names come like this already ("RUA GOIAS"), so both sides of
    every comparison go through here.
    """
    t = unicodedata.normalize("NFKD", texto or "")
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = re.sub(r"[^0-9A-Za-z]+", " ", t).upper()
    return " ".join(t.split())


def carregar(http=None, cache_dir=None):
    """All 5,571 municipalities as Municipio objects."""
    cache = os.path.join(cache_dir, "municipios.json") if cache_dir else None
    if cache and os.path.exists(cache):
        with open(cache, encoding="utf-8") as f:
            return [Municipio(**m) for m in json.load(f)]

    client = http or httpx.Client(timeout=60)
    r = client.get(LOCALIDADES_URL)
    r.raise_for_status()
    lista = [Municipio(codigo=str(m["municipio-id"]), nome=m["municipio-nome"],
                       uf=m["UF-sigla"]) for m in r.json()]
    if cache:
        os.makedirs(cache_dir, exist_ok=True)
        with open(cache, "w", encoding="utf-8") as f:
            json.dump([m.__dict__ for m in lista], f, ensure_ascii=False)
    return lista


def resolver(consulta, uf=None, lista=None):
    """Find one municipality.

    Accepts a 7-digit code, "Nome", "Nome/UF", "Nome - UF" or "Nome UF".
    Names repeat across states (there are three Cruzeiro do Sul), so an
    ambiguous name without a state raises with the options listed.
    """
    if lista is None:
        raise ValueError("lista de municípios não carregada")
    consulta = (consulta or "").strip()

    if re.fullmatch(r"\d{7}", consulta):
        for m in lista:
            if m.codigo == consulta:
                return m
        raise MunicipioNaoEncontrado("nenhum município com código %s" % consulta)

    m = re.fullmatch(r"(.+?)\s*(?:/|-|,|\s)\s*([A-Za-z]{2})", consulta)
    if m and m.group(2).upper() in UFS and not uf:
        consulta, uf = m.group(1), m.group(2)
    uf = uf.upper() if uf else None

    alvo = normalizar(consulta)
    achados = [x for x in lista if normalizar(x.nome) == alvo
               and (uf is None or x.uf == uf)]
    if len(achados) == 1:
        return achados[0]
    if len(achados) > 1:
        raise MunicipioNaoEncontrado(
            "há %d municípios chamados %s: %s. Informe a UF."
            % (len(achados), consulta, ", ".join(x.rotulo for x in achados)))

    parecidos = [x.rotulo for x in lista
                 if alvo and alvo in normalizar(x.nome)
                 and (uf is None or x.uf == uf)][:8]
    dica = (" Talvez: %s." % ", ".join(parecidos)) if parecidos else ""
    raise MunicipioNaoEncontrado("município não encontrado: %s%s%s"
                                 % (consulta, "/" + uf if uf else "", dica))
