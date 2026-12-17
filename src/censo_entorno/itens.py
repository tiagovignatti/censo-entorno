"""The ten items IBGE observed on each block face, their codes, source and caveats.

The codes come from the 2022 questionnaire (Pesquisa Urbanística do Entorno dos
Domicílios) and were checked against the data: state-level shares match what
IBGE published in 2025 for Santa Catarina. Code 0 is not in the questionnaire;
for obstacle and ramp it marks faces without a sidewalk (the form skips those
questions), elsewhere it is a handful of faces with no data.
"""

from dataclasses import dataclass, field


FONTE = ("IBGE, Censo Demográfico 2022, Pesquisa Urbanística do Entorno dos "
         "Domicílios, divulgação por face de quadra (16/12/2026)")
NOTA_METODOLOGICA = ("https://www.ibge.gov.br/apps/PUED/2022/pdf/Notas_metodologicas_"
                     "pesquisa_do_entorno_divulgacao_por_face_de_quadra_2026_rev02.pdf")
RESSALVAS = [
    "É um retrato da coleta do Censo 2022 (ago/2022 a mai/2023), não da rua hoje.",
    "Iluminação pública quer dizer que existe ao menos um poste; pela "
    "metodologia do IBGE, poste com lâmpada quebrada conta como existente.",
    "Só entram trechos dos setores selecionados para a pesquisa (áreas urbanas, "
    "favelas e partes urbanizadas de setores rurais), onde moravam 86% dos "
    "brasileiros.",
    "Obstáculo e rampa só são observados onde há calçada.",
    "O IBGE classifica a divulgação por face de quadra como experimental.",
]

SIM_NAO = {"1": "sim", "2": "não"}


@dataclass(frozen=True)
class Variavel:
    codigo: str            # "3001"
    chave: str             # "calcada"
    nome: str              # shown to people
    rotulos: dict          # code -> label
    bons: frozenset        # codes that count as fine; empty = neutral item
    so_com_calcada: bool = False
    frases: dict = field(default_factory=dict)   # code -> (icon, short text)

    @property
    def campo(self):
        return "v" + self.codigo


VARIAVEIS = [
    Variavel("2001", "circulacao", "Capacidade de circulação da via",
             {"1": "caminhão, ônibus e carga", "2": "carros de passeio ou van",
              "3": "pedestres, bicicletas e motos", "4": "aquavia"},
             frozenset(),
             frases={"3": ("🚶", "só pedestres, bicicletas e motos"),
                     "4": ("🛶", "aquavia")}),
    Variavel("2002", "pavimentacao", "Via pavimentada", SIM_NAO,
             frozenset({"1"}),
             frases={"1": ("✅", "rua pavimentada"), "2": ("❌", "rua sem pavimento")}),
    Variavel("2003", "bueiro", "Bueiro ou boca de lobo", SIM_NAO,
             frozenset({"1"}),
             frases={"1": ("✅", "bueiro"), "2": ("❌", "sem bueiro")}),
    Variavel("2004", "iluminacao", "Iluminação pública (poste)", SIM_NAO,
             frozenset({"1"}),
             frases={"1": ("✅", "poste de luz"), "2": ("❌", "sem poste de luz")}),
    Variavel("2005", "ponto_onibus", "Ponto de ônibus ou van", SIM_NAO,
             frozenset({"1"}),
             frases={"1": ("🚌", "ponto de ônibus")}),
    Variavel("2006", "ciclovia", "Via sinalizada para bicicletas", SIM_NAO,
             frozenset({"1"}),
             frases={"1": ("🚲", "sinalização para bicicleta")}),
    Variavel("3001", "calcada", "Calçada ou passeio", SIM_NAO,
             frozenset({"1"}),
             frases={"1": ("✅", "calçada"), "2": ("❌", "sem calçada")}),
    Variavel("3002", "obstaculo", "Obstáculo na calçada", SIM_NAO,
             frozenset({"2"}), so_com_calcada=True,
             frases={"1": ("⚠️", "obstáculo na calçada"),
                     "2": ("✅", "calçada livre")}),
    Variavel("3003", "rampa", "Rampa para cadeirante", SIM_NAO,
             frozenset({"1"}), so_com_calcada=True,
             frases={"1": ("♿", "rampa"), "2": ("❌", "sem rampa")}),
    Variavel("4001", "arvores", "Árvores no trecho",
             {"1": "nenhuma", "2": "1 a 2", "3": "3 a 4", "4": "5 ou mais"},
             frozenset({"2", "3", "4"}),
             frases={"1": ("❌", "sem árvores"), "2": ("🌱", "1 a 2 árvores"),
                     "3": ("🌳", "3 a 4 árvores"), "4": ("🌳", "5 ou mais árvores")}),
]
POR_CHAVE = {v.chave: v for v in VARIAVEIS}
POR_CODIGO = {v.codigo: v for v in VARIAVEIS}
BASE = "3001"        # the layer we keep geometry and address attributes from

# Items that can drive a ranking or a map: those with a "fine" value.
FOCOS = [v.chave for v in VARIAVEIS if v.bons]


def variavel(chave_ou_codigo):
    v = POR_CHAVE.get(chave_ou_codigo) or POR_CODIGO.get(chave_ou_codigo)
    if not v:
        raise ValueError("variável desconhecida: %s (use uma de: %s)"
                         % (chave_ou_codigo, ", ".join(POR_CHAVE)))
    return v


def rotulo(var, codigo):
    if codigo in var.rotulos:
        return var.rotulos[codigo]
    if var.so_com_calcada:
        return "não se aplica (sem calçada)"
    return "sem informação"


def situacao(var, codigo):
    """'bom', 'ruim', 'neutro' or 'na' (not applicable / no data)."""
    if codigo not in var.rotulos:
        return "na"
    if not var.bons:
        return "neutro"
    return "bom" if codigo in var.bons else "ruim"
