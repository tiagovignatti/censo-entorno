"""Municipality in, joined faces out: the entry point for code using the package."""

import os

from . import municipios as _m
from .faces import montar_faces
from .itens import BASE, VARIAVEIS
from .wfs import EntornoClient


def cache_padrao():
    return os.path.expanduser(os.environ.get("CENSO_ENTORNO_CACHE",
                                             "~/.cache/censo-entorno"))


class Entorno:
    """Municipality in, joined faces out. Keeps results for the process."""

    def __init__(self, client=None, municipios=None):
        self.client = client or EntornoClient(cache_dir=cache_padrao())
        self._municipios = municipios
        self._faces = {}

    def municipios(self):
        if self._municipios is None:
            self._municipios = _m.carregar(cache_dir=self.client.cache_dir)
        return self._municipios

    def municipio(self, nome, uf=None):
        return _m.resolver(nome, uf, self.municipios())

    def faces(self, municipio):
        """(faces, avisos) for one municipality: the ten layers joined by id_face."""
        if municipio.codigo not in self._faces:
            camadas = {}
            for v in VARIAVEIS:
                camadas[v.codigo] = self.client.camada(
                    municipio.uf, v.codigo, municipio.codigo, geometria=(v.codigo == BASE))
            self._faces[municipio.codigo] = montar_faces(camadas)
        return self._faces[municipio.codigo]
