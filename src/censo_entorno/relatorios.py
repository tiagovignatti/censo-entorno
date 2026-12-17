"""Reports: municipality summary, plain sentences, street ranking and street text."""

from .faces import bonito
from .itens import POR_CHAVE, VARIAVEIS, rotulo, situacao, variavel
from .municipios import normalizar


def _pct(parte, todo):
    return round(100.0 * parte / todo, 1) if todo else 0.0


def resumo(faces):
    """Per item: how many faces and residents fall in each category."""
    total_f = len(faces)
    total_m = sum(f.moradores for f in faces)
    indicadores = {}
    for v in VARIAVEIS:
        cont = {}
        for f in faces:
            c = f.codigos.get(v.codigo, "")
            n, m = cont.get(c, (0, 0))
            cont[c] = (n + 1, m + f.moradores)
        categorias = []
        for c in sorted(cont, key=lambda c: (c not in v.rotulos, c)):
            n, m = cont[c]
            categorias.append({
                "codigo": c, "rotulo": rotulo(v, c), "situacao": situacao(v, c),
                "trechos": n, "pct_trechos": _pct(n, total_f),
                "moradores": m, "pct_moradores": _pct(m, total_m),
            })
        indicadores[v.chave] = {"nome": v.nome, "categorias": categorias}
    return {"trechos": total_f, "moradores": total_m, "indicadores": indicadores}


def _partes(faces, chave):
    """(faces judged, faces 'ruim', residents judged, residents 'ruim')."""
    julgadas = [f for f in faces if f.situacao(chave) in ("bom", "ruim")]
    ruins = [f for f in julgadas if f.situacao(chave) == "ruim"]
    return (len(julgadas), len(ruins), sum(f.moradores for f in julgadas),
            sum(f.moradores for f in ruins))


def destaques(faces):
    """A few plain sentences, the kind you would say at a neighborhood meeting."""
    out = []

    def frase(chave, texto, base="dos trechos"):
        n, r, m, mr = _partes(faces, chave)
        if n:
            out.append("%s%% %s (%s%% dos moradores) %s."
                       % (_fmt(_pct(r, n)), base, _fmt(_pct(mr, m)), texto))

    frase("calcada", "não tinham calçada")
    frase("obstaculo", "tinham obstáculo na calçada", "dos trechos com calçada")
    frase("rampa", "não tinham rampa para cadeirante", "dos trechos com calçada")
    frase("arvores", "não tinham nenhuma árvore")
    frase("iluminacao", "não tinham poste de iluminação")
    frase("pavimentacao", "não eram pavimentados")
    frase("bueiro", "não tinham bueiro ou boca de lobo")
    return out


def _fmt(x):
    return ("%.1f" % x).replace(".", ",").replace(",0", "")


def ruas_prioritarias(faces, foco="calcada", top=10):
    """Streets ranked by residents living on faces that fail `foco`.

    Unnamed streets ("RUA SEM DENOMINACAO") are left out of the ranking, since
    the same name lumps unrelated streets together; their count is returned.
    """
    variavel(foco)
    grupos, sem_nome = {}, 0
    for f in faces:
        if f.situacao(foco) != "ruim":
            continue
        if f.generico:
            sem_nome += 1
            continue
        g = grupos.setdefault(f.logradouro, {"rua": f.nome, "localidades": set(),
                                             "trechos_ruins": 0, "moradores_afetados": 0,
                                             "exemplo_mapa": f.link_mapa()})
        g["trechos_ruins"] += 1
        g["moradores_afetados"] += f.moradores
        if f.localidade:
            g["localidades"].add(bonito(f.localidade))
    totais = {}
    for f in faces:
        if f.logradouro in grupos:
            totais[f.logradouro] = totais.get(f.logradouro, 0) + 1
    ranking = sorted(grupos.items(), key=lambda kv: (-kv[1]["moradores_afetados"],
                                                    -kv[1]["trechos_ruins"], kv[0]))
    out = []
    for nome, g in ranking[:top]:
        g = dict(g)
        g["localidades"] = sorted(g["localidades"])
        g["trechos_na_rua"] = totais[nome]
        out.append(g)
    return {"foco": foco, "nome": POR_CHAVE[foco].nome, "ruas": out,
            "trechos_ruins_sem_nome_de_rua": sem_nome}


def buscar_rua(faces, consulta):
    """Faces whose street name contains every word of the query.

    "Rua Goiás", "goias" and "R. Goiás" all find RUA GOIAS. Returns
    {street name as IBGE writes it: [faces]}.
    """
    tipos = {"RUA", "R", "AVENIDA", "AV", "TRAVESSA", "TV", "SERVIDAO", "ESTRADA",
             "RODOVIA", "ROD", "ALAMEDA", "AL", "PRACA", "LARGO", "BECO", "VIA"}
    palavras = normalizar(consulta).split()
    while len(palavras) > 1 and palavras[0] in tipos:
        palavras = palavras[1:]
    if not palavras:
        return {}
    achadas = {}
    for f in faces:
        nome = normalizar(f.logradouro).split()
        if all(p in nome for p in palavras):
            achadas.setdefault(f.logradouro, []).append(f)
    for lista in achadas.values():
        _ordenar_ao_longo(lista)
    return achadas


def _ordenar_ao_longo(faces):
    """Sort a street's faces along its main direction, so 'trecho 1, 2, 3'
    follows the street instead of IBGE's codes."""
    pts = [(f, f.ponto()) for f in faces]
    com = [p for _, p in pts if p]
    if len(com) < 2:
        return
    lats, lons = [p[0] for p in com], [p[1] for p in com]
    eixo = 0 if (max(lats) - min(lats)) >= (max(lons) - min(lons)) else 1
    faces.sort(key=lambda f: (f.ponto() or (0, 0))[eixo], reverse=(eixo == 0))


def texto_rua(nome_ibge, faces, municipio):
    """A message ready to paste in WhatsApp (bold with *...*)."""
    moradores = sum(f.moradores for f in faces)
    linhas = ["*%s* — %s" % (bonito(nome_ibge), municipio.rotulo),
              "%d trecho%s observado%s pelo IBGE no Censo 2022 · %d morador%s"
              % (len(faces), "s" if len(faces) != 1 else "", "s" if len(faces) != 1 else "",
                 moradores, "es" if moradores != 1 else ""), ""]
    for i, f in enumerate(faces, 1):
        cab = "Trecho %d" % i
        if f.localidade:
            cab += " · %s" % bonito(f.localidade)
        cab += " · %d morador%s" % (f.moradores, "es" if f.moradores != 1 else "")
        linhas.append(cab)
        linhas.append(" · ".join(f.frases()))
        if f.link_mapa():
            linhas.append("📍 " + f.link_mapa())
        linhas.append("")

    resumo_rua = []
    n, r, _, _ = _partes(faces, "calcada")
    if n:
        resumo_rua.append("%d de %d trechos sem calçada" % (r, n))
    n, r, _, _ = _partes(faces, "rampa")
    if n:
        resumo_rua.append("%d de %d trechos com calçada têm rampa" % (n - r, n))
    n, r, _, _ = _partes(faces, "arvores")
    if n:
        resumo_rua.append("%d de %d trechos sem árvores" % (r, n))
    if resumo_rua:
        linhas.append("Em resumo: " + "; ".join(resumo_rua) + ".")
    linhas.append("_Fonte: IBGE, Censo 2022 (dados de 2022, não de hoje). "
                  "Poste de luz não quer dizer lâmpada funcionando._")
    return "\n".join(linhas)
