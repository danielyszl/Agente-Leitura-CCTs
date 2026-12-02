"""
Monta o relatório da consulta (saida/consulta.html) a partir das respostas em saida/resultado.json.

    python .agents/skills/consulta/relatorio.py
    python .agents/skills/consulta/relatorio.py saida/resultado.json saida/outro.html

Não usa IA: só organiza o que o agente já leu. O formato do JSON está em modelo.json (mesma pasta).
Documento (registro no MTE), vigência, sindicatos, arquivos e lojas vêm do ferramentas.py,
por isso o relatório nunca mostra o código interno (id) das CCTs.
Ordem (pedido do setor de Cargos e Salários): o foco da consulta no topo (pedido de 26/11/2026), depois o
resultado por CCT, em fichas com todos os pisos, agrupados por data (pedido de 02/12/2026); aditivos, pontos de
atenção e explicações no fim.
Sem gráficos: a ficha já mostra os números (pedido de 19/11/2026).
As CCTs complementares aparecem como aditivos da CCT principal das mesmas lojas (pedido de 26/11/2026).
Quem lê é o setor de Cargos e Salários: não explicar termos da área, como aditivo ou data-base (pedido de 26/11/2026).
Visual: tema claro com a identidade do Robô Mediador (verde, cantos retos, rótulos em maiúsculas).
"""
import json
import re
import sys
import unicodedata
from datetime import date, datetime
from html import escape
from pathlib import Path

PROJETO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PROJETO))
sys.dont_write_bytecode = True  # não cria a pasta __pycache__ no projeto
import ferramentas as f  # noqa: E402  (índice, textos, registro no MTE e sindicatos)

ROTULO = {"sim": "Encontrado", "parcial": "Parcial", "nao": "Não consta"}
SIGNIFICADO = {"sim": "informação completa",
               "parcial": "informação incompleta",
               "nao": "a CCT não dispõe sobre o assunto"}
NIVEL = {"alto": ("Alto", "requer solução antes do uso da informação"),
         "medio": ("Médio", "requer conferência no PDF antes do uso"),
         "baixo": ("Baixo", "informativo, sem impacto no resultado")}
# Cores validadas para daltonismo sobre fundo branco (script validate_palette da skill de gráficos).
# A ordem importa: cores parecidas nunca ficam lado a lado. As 9 cobrem as informações padrão (pedido de 30/11/2026);
# as 4 últimas (marrom, verde-musgo, magenta, lilás) ficam longe também das cores de status e de alerta
# (ΔE >= 15), para uma informação nunca parecer "Encontrado", "Parcial" ou alerta. Feriados era ciano, mas ficava
# a ΔE 8 do azul dos pisos (30/11/2026). Toda cor vai ao lado do nome da informação.
COR = {"sim": "#2E9B45", "parcial": "#E0A100", "nao": "#7D8A80", "outra": "#7D8A80",
       "infos": ["#2a78d6", "#e87ba4", "#6250d6", "#eb6834", "#1baf7a",
                 "#a0662c", "#39621c", "#b5419a", "#af7afe"]}  # uma por informação, na ordem
COR_INFO = {}  # nome da informação -> cor (preenchido em montar)
# Números do resumo: (cor do número, fundo do cartão)
KPI_COR = [("#1c5cab", "#EAF2FC"), ("#4a3aa7", "#EFEDFB"), ("#B8461C", "#FDEEE7"), ("#1C6D27", "#E9F6EC")]
SITUACAO = {"vigente": "Vigente", "vencida": "Vencida", "futura": "Futura", "sem_vigencia": "Sem vigência"}
DIAS_AVISO_VENCIMENTO = 60  # CCT vigente que vence em até tantos dias: etiqueta amarela e aviso no e-mail
SIGLAS = {"MTE", "TST", "CLT", "REPIS", "DSR", "ME", "EPP", "PN", "CCT", "SINDECSAP", "INPC", "SC", "RS",
          "PR", "MS", "ATS"}


# ------------------------------------------------------------------ textos

def esc(t) -> str:
    return escape(str(t), quote=True)


def br(iso: str) -> str:
    return f"{iso[8:10]}/{iso[5:7]}/{iso[:4]}" if iso else "?"


def data_br(t):
    """'01/03/2026' -> date(2026, 3, 1); None se não for uma data real em dd/mm/aaaa."""
    if not re.fullmatch(r"\d{2}/\d{2}/\d{4}", str(t or "")):
        return None
    try:
        return datetime.strptime(t, "%d/%m/%Y").date()
    except ValueError:
        return None


def numero(v: float, unidade: str) -> str:
    if unidade == "R$":
        return "R$ " + f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{v:.2f}".rstrip("0").rstrip(".").replace(".", ",") + unidade


def frase(t: str) -> str:
    """'CLÁUSULA TERCEIRA - PISO SALARIAL' -> 'Cláusula terceira – Piso salarial' (siglas ficam)."""
    palavras = []
    for p in t.split(" "):
        letras = "".join(c for c in p if c.isalpha())
        if letras and letras.isupper() and letras not in SIGLAS:
            p = p.lower()
        palavras.append(p)
    t = " ".join(palavras).replace(" - ", " – ")
    return "; ".join(" – ".join(s[:1].upper() + s[1:] for s in parte.split(" – "))
                     for parte in t.split("; "))


def slug(t: str) -> str:
    t = unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")


def icone(st: str) -> str:
    """Quadrado cheio, meio cheio ou vazio: a forma diz o status mesmo sem cor."""
    c = COR[st]
    borda = f'<rect x="1.5" y="1.5" width="9" height="9" fill="none" stroke="{c}" stroke-width="1.5"/>'
    corpo = {"sim": f'<rect x="1" y="1" width="10" height="10" fill="{c}"/>',
             "parcial": borda + f'<rect x="1" y="1" width="5.5" height="10" fill="{c}"/>',
             "nao": borda}[st]
    return f'<svg class="ic" width="12" height="12" viewBox="0 0 12 12" aria-hidden="true">{corpo}</svg>'


def link_pdf(c, pag=None, texto=None) -> str:
    """Link que abre o PDF da CCT (todos os arquivos têm o mesmo texto) já na página indicada."""
    if not c["_pdfs"]:
        return esc(texto or "")
    nome, uri = c["_pdfs"][0]
    primeira = re.search(r"\d+", str(pag or ""))
    alvo = f"{uri}#page={primeira.group(0)}" if primeira else uri
    rotulo = texto or nome
    return (f'<a href="{esc(alvo)}" target="_blank" rel="noopener" title="Abrir o PDF {esc(nome)}'
            f'{f" na página {primeira.group(0)}" if primeira else ""}">{esc(rotulo)} ↗</a>')


# ------------------------------------------------------------------ dados

def carregar(caminho: Path):
    dados = json.loads(caminho.read_text(encoding="utf-8"))
    indice = f._carregar_indice()
    hoje = date.fromisoformat(dados.get("data") or date.today().isoformat())
    arquivos_por_id, pdfs_por_id = {}, {}
    # consulta das atrasadas: só as lojas da pasta ATRASADOS, mesmo que a CCT também valha para outras
    so_atrasadas = bool(dados.get("atrasadas"))
    for caminho, a in indice["arquivos"].items():
        if a["id"] and (not so_atrasadas or f._em_atrasados(caminho)):
            arquivos_por_id.setdefault(a["id"], []).append(a["arquivo"])
            # link para abrir o PDF (só funciona para quem tem acesso à mesma pasta)
            pdfs_por_id.setdefault(a["id"], []).append((a["arquivo"], Path(caminho).as_uri()))
    ancoras = set()
    for c in dados["ccts"]:
        m = indice["ccts"][c["id"]]
        arquivos = sorted(arquivos_por_id.get(c["id"], []))
        registro = f._registro(c["id"])
        mr = f._mr(c["id"])
        tipo = frase(m["tipo"])
        anos = re.search(r"\d{4}/\d{4}", tipo)
        curto = f"CCT {anos.group(0)}" if anos and "convenção" in tipo.lower() else tipo
        ancora = "cct-" + slug(c["nome"])
        while ancora in ancoras:
            ancora += "-2"
        ancoras.add(ancora)
        ini, fim = m["vigencia_inicio"], m["vigencia_fim"]
        situacao = ("sem_vigencia" if not fim else "futura" if ini and hoje.isoformat() < ini
                    else "vigente" if hoje.isoformat() <= fim else "vencida")
        c.update({
            "_arquivos": arquivos,
            "_pdfs": sorted(pdfs_por_id.get(c["id"], [])),
            # o arquivo começa pelas lojas: "552, 584, 676_FECOSUL_..." são 3 lojas, não 1
            "_lojas": sorted({l.strip() for a in arquivos for l in a.split("_")[0].split(",") if l.strip()},
                             key=lambda l: (not l.isdigit(), int(l) if l.isdigit() else 0, l)),
            "_registro": registro,
            "_uf": registro[:2] if registro else "?",
            "_tipo": tipo,
            "_mr": mr,  # em destaque ao lado das lojas (pedido de 02/12/2026), por isso não se repete no _doc
            "_doc": (f"{curto} · registro {registro}" if registro
                     else f"{curto} · sem registro no texto" if mr else curto),
            "_ini": ini,
            "_fim": fim,
            "_situacao": situacao,
            "_atraso": (hoje - date.fromisoformat(fim)).days if fim else None,
            # vigente que vence logo: a etiqueta fica amarela e o e-mail avisa (pedido de 01/12/2026)
            "_vence_logo": situacao == "vigente" and (date.fromisoformat(fim) - hoje).days <= DIAS_AVISO_VENCIMENTO,
            "_data_base": m.get("data_base") or "",
            "_sindicatos": f._sindicatos(c["id"]),
            "_ancora": ancora,
            "_complementar": bool(c.get("complementar")),
        })
        c["_busca"] = slug(" ".join([c["nome"], registro, mr, c["_uf"], " ".join(arquivos), " ".join(c["_lojas"])]
                                    + [n for lado in c["_sindicatos"].values() for n, _ in lado]))
    if dados.get("diaria"):  # consulta diária: as mais recentes primeiro, como na fila
        dados["ccts"].sort(key=lambda c: (c["_ini"], c["nome"]), reverse=True)
        analisadas = set(f._carregar_analisadas())
        de_hoje = {c["id"] for c in dados["ccts"]}
        dados["_fila"] = len(set(indice["ccts"]) - analisadas - de_hoje)
        dados["_total_analisadas"] = len(analisadas | de_hoje)
    else:
        dados["ccts"].sort(key=lambda c: (c["_fim"], c["nome"]))
    return dados, indice, hoje


def fora_da_vigencia(desde, ini, fim) -> bool:
    """Data de piso (dd/mm/aaaa) antes do início ou depois do fim da vigência (aaaa-mm-dd). Sem a vigência, não julga."""
    d = data_br(desde)
    return bool(d) and bool((ini and d < date.fromisoformat(ini)) or (fim and d > date.fromisoformat(fim)))


def nome_grupo(dados) -> str:
    """Como chamar as CCTs do filtro ("atrasadas", "vigentes"...). Sem filtro, "analisadas" ("CCTs todas" não é frase)."""
    grupo = dados.get("grupo") or "analisadas"
    return "analisadas" if grupo == "todas" else grupo


def vencimento(c) -> str:
    if c["_situacao"] == "sem_vigencia":
        return "vigência não informada no texto"
    if c["_situacao"] == "futura":
        return f"início em {br(c['_ini'])}"
    if c["_atraso"] > 0:
        return f"vencida em {br(c['_fim'])} · há {c['_atraso']} dias"
    if c["_vence_logo"]:  # a data vem primeiro; os dias só complementam
        faltam = -c["_atraso"]
        return f"vigente até {br(c['_fim'])} · " + ("vence hoje" if faltam == 0 else
                                                     f"vence em {faltam} {'dia' if faltam == 1 else 'dias'}")
    return f"vigente até {br(c['_fim'])}"


# ------------------------------------------------------------------ fichas (resultado por CCT)

def sindicatos(c) -> str:
    """Laboral e patronal com CNPJ, como estão no cabeçalho da CCT (o Mediador às vezes corta o nome)."""
    s = c["_sindicatos"]

    def lista(partes):
        return "".join(f'<span class="sind">{esc(n)}<span class="cnpj">CNPJ {esc(cnpj)}</span></span>'
                       for n, cnpj in partes)
    if "laboral" in s:
        return (f'<div><dt>Sindicato laboral</dt><dd>{lista(s["laboral"])}</dd></div>'
                f'<div><dt>Sindicato patronal</dt><dd>{lista(s["patronal"])}</dd></div>')
    if s.get("partes"):
        return f'<div class="dois"><dt>Sindicatos</dt><dd>{lista(s["partes"])}</dd></div>'
    return '<div class="dois"><dt>Sindicatos</dt><dd>não identificados no cabeçalho · consultar o PDF</dd></div>'


def bloco_pisos(c, inf, r) -> str:
    """Tabela com todos os pisos da CCT, agrupados por data (pedido de 02/12/2026): da data mais antiga para a mais
    nova e, em cada data, as funções na ordem em que a CCT as lista. Data fora da vigência da CCT leva aviso."""
    cab = f'<p class="f-rot">{icone(r["st"])}{esc(inf)}</p>'
    if r["st"] == "nao" or not r.get("pisos"):
        texto = r.get("curta") or ROTULO[r["st"]]
        return f'<div class="f-pisos">{cab}<p class="f-vazio">{esc(texto)}</p></div>'
    ordem, por_data = {}, {}
    for p in r["pisos"]:
        ordem.setdefault(p["funcao"], len(ordem))  # mesma ordem de funções em todas as datas
        por_data.setdefault(p["desde"], []).append(p)
    linhas = []
    for desde in sorted(por_data, key=data_br):
        aviso = ('<span class="nota">⚠ data fora da vigência da CCT</span>'
                 if fora_da_vigencia(desde, c["_ini"], c["_fim"]) else "")
        # rótulo escolhido pelo usuário em 02/12/2026, depois de testar "Pisos válidos a partir de" e "Desde"
        linhas.append(f'<tr class="etapa"><th colspan="2" scope="colgroup">A partir de {esc(desde)}{aviso}</th></tr>')
        for p in sorted(por_data[desde], key=lambda p: ordem[p["funcao"]]):
            nota = f'<span class="nota">⚠ {esc(p["nota"])}</span>' if p.get("nota") else ""
            linhas.append(f'<tr><td>{esc(p["funcao"])}{nota}</td><td class="num">{esc(p["valor"])}</td></tr>')
    linhas = "".join(linhas)
    return (f'<div class="f-pisos">{cab}<table class="pisos"><thead><tr><th>Função</th><th>Valor</th>'
            f'</tr></thead><tbody>{linhas}</tbody></table></div>')


def destaques(inf, r) -> list:
    """Percentuais em destaque além do ATS (pedido de 02/12/2026: o Cargos gostou do destaque do ATS e quer mais
    percentuais assim). Cada item é (percentual, rótulo curto). Percentual null não entra: fica na curta."""
    d = r.get("dados") if isinstance(r.get("dados"), dict) else {}

    def ok(v):
        return v is not None and _num(v)
    if inf == "Reajustes":  # duas casas, como nas CCTs (4,00%)
        return [(f"{e['percentual']:.2f}%".replace(".", ","), f"em {e.get('desde') or '?'}")
                for e in d.get("etapas") or [] if ok(e.get("percentual"))]
    if inf == "Quebra de caixa":  # com mais de uma regra, a condição diz qual é qual
        regras = [g for g in d.get("regras") or [] if ok(g.get("percentual"))]
        return [(numero(g["percentual"], "%"), g.get("condicao", "") if len(regras) > 1 else "") for g in regras]
    if inf == "Horas extras":
        return [(numero(a["percentual"], "%"), a.get("quando", ""))
                for a in d.get("adicionais") or [] if ok(a.get("percentual"))]
    if inf == "Jovem aprendiz" and d.get("regra") == "percentual_piso" and ok(d.get("percentual")):
        return [(numero(d["percentual"], "%"), "do piso")]
    return []


def bloco_info(inf, r) -> str:
    """Uma informação na grade da ficha. O ATS (com 'periodo') tem o percentual em número grande, o destaque principal
    do cartão. Os percentuais de destaques() viram blocos menores lado a lado, cada um com o seu rótulo: repetir o
    número grande do ATS em cada linha pesava demais nas horas extras (02/12/2026)."""
    pcts = destaques(inf, r) if r["st"] != "nao" else []
    if r["st"] != "nao" and isinstance(r.get("valor"), (int, float)) and r.get("periodo"):
        valor = (f'<p class="grande">{esc(numero(r["valor"], "%"))}<small>por {esc(r["periodo"])}</small></p>'
                 + (f'<p class="f-val">{esc(r["curta"])}</p>' if r.get("curta") else ""))
    elif pcts:
        curta = r.get("curta") or ""
        if len(pcts) == 1 and not pcts[0][1] and curta:  # um percentual sem rótulo: a curta vira o rótulo do bloco
            # em minúscula, como os outros rótulos ("10% sobre o salário profissional"), menos sigla ("INPC...")
            rotulo = curta[:1].lower() + curta[1:] if curta[1:2].islower() else curta
            pcts, curta = [(pcts[0][0], rotulo)], ""
        blocos = "".join(f'<span class="pct"><b>{esc(n)}</b>{f"<small>{esc(t)}</small>" if t else ""}</span>'
                         for n, t in pcts)
        valor = f'<div class="pcts">{blocos}</div>' + (f'<p class="f-val">{esc(curta)}</p>' if curta else "")
    else:
        texto = r.get("curta") or ROTULO[r["st"]]
        if r["st"] == "nao" and r.get("curta"):
            texto = f'Não consta · {r["curta"]}'
        valor = f'<p class="f-val">{esc(texto)}</p>'
    return f'<div class="f-info {r["st"]}"><p class="f-rot">{icone(r["st"])}{esc(inf)}</p>{valor}</div>'


def tabela_proporcional(r) -> str:
    """Reajuste proporcional por mês de admissão (admitidos depois da data-base), quando a CCT traz a tabela."""
    linhas = (r.get("dados") or {}).get("proporcional") or []
    if not linhas:
        return ""
    corpo = "".join(f'<tr><td>{esc(l["admissao"])}</td><td class="num">'
                    + (f'{l["percentual"]:.2f}%'.replace(".", ",") if l.get("percentual") is not None else "—")
                    + '</td></tr>' for l in linhas)  # duas casas, como nas tabelas das CCTs (5,00%)
    return (f'<details class="trecho"><summary>Ver reajuste proporcional por mês de admissão ({len(linhas)} meses)'
            f'</summary><table class="pisos prop"><thead><tr><th>Admissão</th><th>Reajuste</th></tr></thead>'
            f'<tbody>{corpo}</tbody></table></details>')


def detalhe_fontes(c, infos) -> str:
    """O que fica dentro de "Ver detalhes e fontes": arquivos e, para cada informação, itens, cláusula e trecho."""
    arquivos = "".join(f'<li><a href="{esc(uri)}" target="_blank" rel="noopener" title="Abrir este PDF">{esc(nome)}'
                       f' ↗</a></li>' for nome, uri in c["_pdfs"])
    corpo = [f'<details class="arquivos"><summary><b>Arquivos com este texto</b> ({len(c["_arquivos"])})</summary>'
             f'<ul>{arquivos}</ul></details>']
    for inf in infos:
        r = c["infos"][inf]
        pontos = "".join(f"<li>{esc(p)}</li>" for p in r.get("pontos", []))
        fonte = (f'<p class="fonte">Fonte: {esc(frase(r["clausula"]))} · '
                 f'{link_pdf(c, r.get("pag"), "pág. " + str(r.get("pag", "?")))}</p>' if r.get("clausula") else "")
        trecho = (f'<details class="trecho"><summary>Ver trecho da CCT</summary><blockquote>“{esc(r["trecho"])}”'
                  f'</blockquote></details>' if r.get("trecho") else "")
        corpo.append(f'<div class="info" style="--c:{COR_INFO[inf]}"><div class="rot">{esc(inf)}<span class="st">'
                     f'{icone(r["st"])}{ROTULO[r["st"]]}</span></div><div><ul>{pontos}</ul>'
                     f'{tabela_proporcional(r)}{fonte}{trecho}</div></div>')
    if c.get("obs"):
        corpo.append('<div class="obs"><b>Outras observações</b><ul>'
                     + "".join(f"<li>{esc(o)}</li>" for o in c["obs"]) + "</ul></div>")
    return "".join(corpo)


def faixa_lojas(c, tag="p") -> str:
    """Lojas e número MR em destaque logo abaixo do município (lojas: pedido de 26/11/2026, antes ficavam por último,
    despercebidas; MR: pedido de 02/12/2026)."""
    if not c["_lojas"] and not c["_mr"]:
        return ""
    lojas = ""
    if c["_lojas"]:
        rotulo = "Loja" if len(c["_lojas"]) == 1 else "Lojas"
        lojas = f'<span class="lojas-rot">{rotulo}</span>' + "".join(f'<span class="loja">{esc(l)}</span>'
                                                                    for l in c["_lojas"])
    mr = f'<span class="mr" title="Número da solicitação no Mediador">{esc(c["_mr"])}</span>' if c["_mr"] else ""
    return f'<{tag} class="lojas">{lojas}{mr}</{tag}>'


def links_alertas(c, meus) -> str:
    """Pontos de atenção da CCT, como links: o clique leva ao alerta e destaca o que é desta CCT."""
    if not meus:
        return ""
    itens = "".join(f'<li><span class="nv n-{a["nivel"]}"></span><a href="#{a["_ancora"]}" '
                    f'data-de="{c["_ancora"]}" data-nome="{esc(c["nome"])}">{esc(a["titulo"])}</a></li>'
                    for a in meus)
    return f'<div class="f-alertas"><p class="f-rot">Pontos de atenção</p><ul>{itens}</ul></div>'


def ficha(c, infos, meus, aditivos) -> str:
    com_pisos = next((i for i in infos if "pisos" in c["infos"][i]), None)
    blocos = "".join(bloco_info(i, c["infos"][i]) for i in infos if i != com_pisos)
    pisos = bloco_pisos(c, com_pisos, c["infos"][com_pisos]) if com_pisos else ""
    alertas = links_alertas(c, meus)
    if aditivos:  # aditivos que valem junto com esta CCT (seção "Aditivos das CCTs")
        itens = "".join(f'<li><a href="#{d["_ancora"]}">{esc(d["nome"])} — {esc(d["complementar"].get("assunto", ""))}'
                        f'</a></li>' for d in aditivos)
        alertas += f'<div class="f-aditivos"><p class="f-rot">Aditivos desta CCT</p><ul>{itens}</ul></div>'
    situacoes = ",".join(c["infos"][i]["st"] for i in infos)  # usado pelos filtros
    return f"""<article class="ficha s-{c["_situacao"]}{" a-vencer" if c["_vence_logo"] else ""}" id="{c["_ancora"]}" data-busca="{c["_busca"]}" data-st="{situacoes}">
<header class="f-cab"><div><h3>{esc(c["nome"])}</h3><p class="doc">{esc(c["_doc"])}</p>{faixa_lojas(c)}</div>
<span class="sit">{esc(vencimento(c))}</span></header>
<dl class="f-dados">{sindicatos(c)}
<div><dt>Vigência</dt><dd>{br(c["_ini"])} a {br(c["_fim"])}<br>data-base {esc(c["_data_base"] or "—")}</dd></div></dl>
<div class="f-corpo">{pisos}<div class="f-grade">{blocos}</div>{alertas}</div>
<details class="f-det"><summary>Ver detalhes e fontes</summary><div class="f-det-corpo">{detalhe_fontes(c, infos)}</div></details>
</article>"""


# ------------------------------------------------------------------ seções

def secao_topo(dados, hoje) -> str:
    return f"""
<header class="topo">
  <div class="linha-topo"><div class="marca"></div><h1>Consulta de CCTs</h1><div class="data">{hoje:%d/%m/%Y}</div></div>
  <p class="rotulo">Pedido</p>
  <p class="pedido">{esc(dados["pedido"])}</p>
  <p class="detalhe">{esc(dados["filtro"]) + "<br>" if dados.get("filtro") else ""}Fonte: convenções coletivas obtidas no sistema Mediador.</p>
</header>"""


def secao_foco(dados) -> str:
    """Logo abaixo do pedido: as informações procuradas, só pelo nome (pedido de 30/11/2026: o Cargos conhece os
    termos). O `foco` detalhado é a instrução do leitor; no relatório aparece só ao passar o mouse."""
    foco = "".join(f'<li style="--c:{COR_INFO[i["nome"]]}" title="{esc(i.get("foco", ""))}">{esc(i["nome"])}</li>'
                   for i in dados["infos"])
    return f"""
<section class="sec foco">
  <p class="rotulo">Foco desta consulta</p>
  <p>A análise de cada CCT concentrou-se nas seguintes informações:</p>
  <ul class="foco-lista">{foco}</ul>
</section>"""


def secao_legenda() -> str:
    """Faixa própria abaixo do foco (separada dele, pedido de 26/11/2026): como ler os status, numa linha."""
    legenda = "".join(f'<li><span class="chip {k}">{icone(k)}{ROTULO[k]}</span>{SIGNIFICADO[k]}</li>' for k in ROTULO)
    return f"""
<section class="sec leg">
  <ul class="legenda"><li class="rotulo">Como ler os resultados</li>{legenda}</ul>
</section>"""


def secao_resultado(dados, indice, principais, ccts, alertas_por_cct, aditivos_por_cct) -> str:
    infos = [i["nome"] for i in dados["infos"]]
    lojas = {l for c in ccts for l in c["_lojas"]}
    grupo = nome_grupo(dados)
    if dados.get("diaria"):
        kpis = [(len(ccts), "CCTs analisadas hoje"), (len(lojas), "lojas"),
                (dados["_fila"], "CCTs pendentes de análise"), (dados["_total_analisadas"], "CCTs analisadas no total")]
    else:
        n_arquivos = sum(len(c["_arquivos"]) for c in ccts)
        kpis = [(len(ccts), f"CCTs {grupo}"), (len(lojas), f"lojas ({n_arquivos} arquivos)"),
                (len(indice["ccts"]), "CCTs distintas na pasta"), (len(indice["arquivos"]), "arquivos na pasta")]
    caixas = "".join(f'<div class="kpi" style="--c:{c};--t:{t}"><div class="n">{n}</div><div class="l">{esc(l)}</div>'
                     f'</div>' for (n, l), (c, t) in zip(kpis, KPI_COR))
    fichas = "".join(ficha(c, infos, alertas_por_cct.get(c["id"], []), aditivos_por_cct.get(c["id"], []))
                     for c in principais)
    op_info = "".join(f'<option value="{n}">{esc(i)}</option>' for n, i in enumerate(infos))
    op_st = "".join(f'<option value="{k}">{ROTULO[k]}</option>' for k in ROTULO)
    return f"""
<section class="sec" id="resultado">
  <div class="cab-sec"><p class="rotulo">Resultado por CCT</p>
  <div><button class="btn" id="abrir">Expandir detalhes</button> <button class="btn" id="fechar">Recolher detalhes</button></div></div>
  <div class="kpis">{caixas}</div>
  <div class="filtros">
    <input id="busca" class="busca" type="search" aria-label="Filtrar"
      placeholder="Filtrar por cidade, loja (ex.: 044), sindicato, registro ou MR">
    <label class="campo"><span>Situação</span><select id="f-st"><option value="">Todas</option>{op_st}</select></label>
    <label class="campo"><span>Informação</span><select id="f-info" disabled>
      <option value="">Todas</option>{op_info}</select></label>
    <button class="btn" id="limpar" type="button">Limpar</button>
  </div>
  <p class="contagem" id="contagem"></p>
  <div class="fichas">{fichas}</div>
</section>"""


def secao_complementares(dados, comps, por_id, alertas_por_cct) -> str:
    """Aditivos em linhas compactas que abrem ao clicar (pedido de 30/11/2026). Fechada, a linha diz o que o Cargos
    precisa saber de relance: lojas, assunto, vigência, quais informações o aditivo afeta e se há ponto de atenção.
    Aberta, mostra as mesmas peças da ficha: blocos por informação, pontos de atenção e "Ver detalhes e fontes"."""
    if not comps:
        return ""
    ordem = [i["nome"] for i in dados["infos"]]
    itens = []
    for c in comps:
        k = c["complementar"]
        meus = alertas_por_cct.get(c["id"], [])
        infos = [i for i in ordem if c.get("infos", {}).get(i, {}).get("st") in ("sim", "parcial")]
        blocos = (f'<div class="f-grade">{"".join(bloco_info(i, c["infos"][i]) for i in infos)}</div>' if infos
                  else '<p class="f-vazio">Não dispõe sobre as informações solicitadas.</p>')
        etiquetas = "".join(f'<span class="ad-info" style="--c:{COR_INFO[i]}">{icone(c["infos"][i]["st"])}{esc(i)}'
                            f'</span>' for i in infos) or '<span class="ad-sem">Sem informações solicitadas</span>'
        aviso = (f'<span class="ad-alerta"><span class="nv n-{meus[0]["nivel"]}"></span>'
                 f'{len(meus)} {"ponto" if len(meus) == 1 else "pontos"} de atenção</span>' if meus else "")
        if k.get("principal") in por_id:
            p = por_id[k["principal"]]
            de = f'Aditivo da CCT de <a href="#{p["_ancora"]}">{esc(p["nome"])}</a>'
        else:
            txt = k.get("principal_txt") or "CCT principal destas lojas não incluída nesta consulta."
            de = esc(txt[:1].upper() + txt[1:])
        resumo = "".join(f"<li>{esc(p)}</li>" for p in k.get("pontos", []))
        itens.append(f"""<details class="ad s-{c["_situacao"]}{" a-vencer" if c["_vence_logo"] else ""}" id="{c["_ancora"]}" data-busca="{c["_busca"]}" data-nome="{esc(c["nome"])}">
<summary><span class="seta" aria-hidden="true">▸</span><span class="ad-linha">
<span class="ad-topo"><span class="chip-ad">Aditivo</span><b class="ad-nome">{esc(c["nome"])}</b>
<span class="ad-assunto">{esc(k.get("assunto", ""))}</span><span class="sit">{esc(vencimento(c))}</span></span>
{faixa_lojas(c, "span")}<span class="ad-infos">{etiquetas}{aviso}</span></span></summary>
<div class="ad-corpo">
<p class="ad-de">{de} · {esc(c["_doc"])} · {link_pdf(c, None, "Abrir PDF")}</p>
{f'<ul class="ad-resumo">{resumo}</ul>' if resumo else ""}{blocos}{links_alertas(c, meus)}
<details class="f-det"><summary>Ver detalhes e fontes</summary><div class="f-det-corpo">{detalhe_fontes(c, infos)}</div></details>
</div>
</details>""")
    return f"""
<section class="sec" id="aditivos">
  <p class="rotulo">Aditivos das CCTs</p>
  <div class="comps">{"".join(itens)}</div>
</section>"""


def secao_alertas(dados, por_id) -> str:
    if not dados.get("alertas"):
        return ""
    grupos = []
    for nivel, (nome, acao) in NIVEL.items():  # do mais grave para o mais leve
        meus = [a for a in dados["alertas"] if a["nivel"] == nivel]
        if not meus:
            continue
        itens = []
        for a in meus:
            ids = a.get("ccts", [])
            onde = ", ".join(f'<a href="#{por_id[i]["_ancora"]}">{esc(por_id[i]["nome"])}</a>' for i in ids)
            rotulo = "CCTs" if len(ids) > 1 else "CCT"
            pontos = []
            for p in a.get("pontos", []):
                # marca a quais CCTs o item se refere (pelo nome da cidade), para destacá-lo ao vir da ficha
                citadas = [por_id[i]["_ancora"] for i in ids if slug(por_id[i]["nome"].split(" (")[0]) in slug(p)]
                attr = f' data-ccts="{" ".join(citadas)}"' if citadas else ""
                pontos.append(f"<li{attr}>{esc(p)}</li>")
            pontos = "".join(pontos)
            itens.append(f'<article class="alerta n-{nivel}" id="{a["_ancora"]}"><h3>{esc(a["titulo"])}</h3>'
                         f'<ul>{pontos}</ul>{f"<p class=onde>{rotulo}: {onde}</p>" if onde else ""}</article>')
        grupos.append(f'<div class="nivel"><p class="titulo-nivel"><span class="chip-nivel n-{nivel}">{nome}</span>'
                      f'{acao} <span class="qtd">({len(meus)})</span></p><div class="alertas">{"".join(itens)}'
                      f'</div></div>')
    return f"""
<section class="sec">
  <p class="rotulo">Pontos de atenção</p>
  {"".join(grupos)}
</section>"""


def secao_sobre(dados) -> str:
    """Fim da página: como o relatório foi feito."""
    grupo = nome_grupo(dados)
    passos = [
        ("Sem IA", "Seleção", f"Um programa lê todos os PDFs da pasta, agrupa os que têm o mesmo texto e "
         f"seleciona as CCTs {grupo}."),
        ("Com IA", "Leitura", "Para cada CCT, a IA consulta a lista de cláusulas e lê apenas as que tratam das "
         "informações solicitadas, registrando o valor, a cláusula e a página."),
        ("Com IA", "Revisão", "As respostas são consolidadas e comparadas. Ausências e inconsistências são "
         "registradas como pontos de atenção."),
        ("Sem IA", "Montagem", "Um programa gera esta página e transcreve do cabeçalho de cada CCT o registro, a "
         "vigência e os sindicatos, sem calcular nem completar valores."),
    ]
    caixas = "".join(f'<div class="passo {"com-ia" if t == "Com IA" else ""}"><span class="ia">{t}</span>'
                     f'<h3>{i}. {esc(n)}</h3><p>{esc(d)}</p></div>' for i, (t, n, d) in enumerate(passos, 1))
    return f"""
<section class="sec">
  <p class="rotulo">Como este relatório foi feito</p>
  <div class="passos">{caixas}</div>
</section>"""


# ------------------------------------------------------------------ página

CSS = """
:root{
  /* tema claro com a identidade do Robô Mediador: verde, cantos retos, rótulos em maiúsculas */
  --fundo:#F3F6F1; --card:#FFFFFF; --card-2:#F7FAF6; --borda:#DCE4D9; --borda-2:#C5D1C1;
  --texto:#0F1A12; --texto-2:#4E6153; --texto-3:#6B7B6E;
  --verde:#1C6D27; --verde-vivo:#5AD46D; --verde-faixa:#1C5A24;
  /* status (validados para daltonismo) e fundos suaves */
  --st-sim:#2E9B45; --st-parcial:#E0A100; --st-nao:#7D8A80;
  --t-sim:#E9F6EC; --t-parcial:#FFF4D4; --t-nao:#F1F3F1;
  /* níveis dos pontos de atenção */
  --n-alto:#C0392B; --n-medio:#E0A100; --n-baixo:#4F7396;
  --t-alto:#FCECEA; --t-medio:#FFF6DC; --t-baixo:#ECF2F8;
}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--fundo);color:var(--texto);font:14px/1.55 "Segoe UI",system-ui,-apple-system,Roboto,sans-serif;-webkit-print-color-adjust:exact;print-color-adjust:exact}
a{color:var(--verde);text-decoration:none;border-bottom:1px solid #A9D3B1}
a:hover{border-bottom-color:var(--verde)}
h3{font-size:14px;margin:0}
ul{margin:0;padding-left:18px}
.pagina{max-width:1120px;margin:0 auto;padding:24px 30px 40px}
/* faixa do topo, no verde do robô */
.topo{background:var(--verde-faixa);color:#fff;padding:20px 26px 24px;border-bottom:4px solid var(--verde-vivo)}
.linha-topo{display:flex;align-items:center;gap:16px;padding-bottom:16px;margin-bottom:18px;border-bottom:1px solid rgba(255,255,255,.18)}
.marca{width:18px;height:18px;background:var(--verde-vivo);flex:none}
.topo h1{margin:0;flex:1;font-size:26px;font-weight:700;text-transform:uppercase;letter-spacing:.01em}
.topo .data{font-size:11px;font-weight:700;letter-spacing:.06em;color:#D6F0DA;border:1px solid rgba(255,255,255,.3);padding:9px 14px}
.topo .rotulo{color:#A9DDB2}
.topo .pedido{margin:0 0 6px;font-size:22px;font-weight:700;line-height:1.3}
.topo .detalhe{color:#CFE8D3;margin:0}
.sec{padding:24px 0;border-bottom:1px solid var(--borda)}
.rotulo{margin:0 0 10px;font-size:11px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;color:var(--texto-2)}
.detalhe{margin:8px 0 0;font-size:13px;color:var(--texto-2)}
.foco p{margin:0 0 10px}
.foco-lista{list-style:none;padding:0;margin:0;display:flex;flex-wrap:wrap;gap:8px}
.foco-lista li{display:flex;align-items:center;gap:8px;background:var(--card);border:1px solid var(--borda);border-left:4px solid var(--c);padding:6px 12px;font-size:13.5px;font-weight:600;cursor:help}
.sec.leg{padding:14px 0}
.legenda{list-style:none;padding:0;margin:0;display:flex;flex-wrap:wrap;align-items:center;gap:6px 20px;font-size:12.5px;color:var(--texto-2)}
.legenda li{display:flex;align-items:center;gap:6px}
.legenda li.rotulo{margin:0}
.legenda .chip{padding:2px 8px;font-size:12px}
.chip{display:inline-flex;align-items:center;font-weight:700;color:var(--texto);padding:3px 10px;font-size:12.5px}
.chip.sim{background:var(--t-sim)} .chip.parcial{background:var(--t-parcial)} .chip.nao{background:var(--t-nao)}
.ic{flex:none;vertical-align:-1px;margin-right:6px}
.kpis{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px}
.kpi{padding:14px 16px;border-left:4px solid var(--c);background:var(--t)}
.kpi .n{font-size:28px;font-weight:700;color:var(--c);line-height:1.15}
.kpi .l{font-size:10.5px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:var(--texto-2)}
/* pontos de atenção */
.nv{display:inline-block;width:9px;height:9px;margin-right:7px;vertical-align:0}
.nv.n-alto{background:var(--n-alto)} .nv.n-medio{background:var(--n-medio)} .nv.n-baixo{background:var(--n-baixo)}
.nivel+.nivel{margin-top:18px}
.titulo-nivel{margin:0 0 8px;font-size:13px;color:var(--texto-2);display:flex;flex-wrap:wrap;align-items:center;gap:8px}
.chip-nivel{font-size:11px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;padding:3px 10px;color:#fff}
.chip-nivel.n-alto{background:var(--n-alto)} .chip-nivel.n-medio{background:var(--n-medio);color:#231a00} .chip-nivel.n-baixo{background:var(--n-baixo)}
.titulo-nivel .qtd{color:var(--texto-3)}
.alertas{display:grid;gap:6px}
.alerta{background:var(--t-baixo);border-left:4px solid var(--n-baixo);padding:10px 16px;scroll-margin-top:12px}
.alerta.n-alto{background:var(--t-alto);border-left-color:var(--n-alto)}
.alerta.n-medio{background:var(--t-medio);border-left-color:var(--n-medio)}
.alerta h3{margin-bottom:3px}
.alerta ul{font-size:13px;color:#33463A}
.alerta .onde{margin:6px 0 0;font-size:12.5px;color:var(--texto-2)}
/* destaque ao chegar pela ficha de uma CCT */
.alerta.destaque{box-shadow:0 0 0 3px var(--verde-vivo);animation:pulso 1.4s ease-out 1}
@keyframes pulso{0%{box-shadow:0 0 0 12px rgba(90,212,109,0)}35%{box-shadow:0 0 0 7px rgba(90,212,109,.55)}100%{box-shadow:0 0 0 3px var(--verde-vivo)}}
.alerta li.marcado{background:rgba(90,212,109,.3);color:var(--texto);font-weight:600;padding:0 6px;margin-left:-6px}
.alerta a.marcado{background:rgba(90,212,109,.3);font-weight:700;padding:0 3px}
.alerta .voltar{display:inline-block;margin-top:8px;font-size:12px;font-weight:700}
@media (prefers-reduced-motion:reduce){.alerta.destaque{animation:none}}
/* filtros */
.busca{width:100%;margin:12px 0;padding:12px 14px;font:inherit;font-size:13px;color:var(--texto);background:var(--card);border:1px solid var(--borda-2);border-radius:0}
.busca:focus{outline:none;border-color:var(--verde)}
.busca::placeholder{color:var(--texto-3)}
.filtros{display:flex;flex-wrap:wrap;align-items:flex-end;gap:10px;margin:16px 0 8px}
.filtros .busca{flex:1 1 280px;margin:0}
.campo{display:flex;flex-direction:column;gap:3px}
.campo span{font-size:10.5px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:var(--texto-2)}
.campo select{font:inherit;font-size:13px;padding:11px 10px;min-width:170px;color:var(--texto);background:var(--card);border:1px solid var(--borda-2);border-radius:0;cursor:pointer}
.campo select:focus{outline:none;border-color:var(--verde)}
.campo select:disabled{color:var(--texto-3);background:var(--fundo);cursor:not-allowed}
.campo:has(select:disabled) span{color:var(--texto-3)}
.filtros .btn{padding:12px 14px}
.contagem{margin:0 0 10px;font-size:12.5px;color:var(--texto-2)}
/* fichas: uma por CCT, com tudo à vista */
.fichas{display:grid;gap:16px}
.ficha{background:var(--card);border:1px solid var(--borda);border-top:4px solid var(--verde-vivo);scroll-margin-top:12px;min-width:0}
.ficha.s-vencida{border-top-color:var(--n-alto)}
.ficha.s-futura{border-top-color:var(--n-baixo)}
.f-cab{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:flex-start;gap:8px 16px;padding:14px 18px 12px}
.f-cab h3{font-size:19px;line-height:1.25}
.f-cab .doc{margin:2px 0 0;font-size:12.5px;color:var(--texto-2)}
.lojas{display:flex;flex-wrap:wrap;align-items:center;gap:6px;margin:8px 0 0}
.lojas-rot{font-size:10.5px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:var(--texto-2);margin-right:2px}
.loja{font-size:15px;font-weight:700;color:var(--verde);background:var(--t-sim);border:1px solid var(--verde-vivo);padding:1px 10px;font-variant-numeric:tabular-nums}
/* número MR: mesmo tamanho das lojas, em tom neutro para não parecer outra loja */
.mr{font-size:15px;font-weight:700;color:var(--texto);background:var(--card);border:1px solid var(--borda-2);padding:1px 10px;margin-left:10px;font-variant-numeric:tabular-nums}
.lojas .mr:first-child{margin-left:0}
.sit{font-size:11px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;padding:6px 10px;background:var(--t-sim);color:var(--verde);white-space:nowrap}
.ficha.s-vencida>.f-cab .sit,.ad.s-vencida>summary .sit{background:var(--t-alto);color:var(--n-alto)}
.ficha.a-vencer>.f-cab .sit,.ad.a-vencer>summary .sit{background:var(--t-parcial);color:#7A5B00}
.ficha.s-futura>.f-cab .sit,.ad.s-futura>summary .sit{background:var(--t-baixo);color:var(--n-baixo)}
.s-sem_vigencia .sit{background:var(--t-nao);color:var(--texto-2)}
.f-dados{display:grid;grid-template-columns:3fr 3fr 2fr;gap:2px;margin:0 18px}
.f-dados div{background:var(--fundo);padding:8px 12px;min-width:0}
.f-dados .dois{grid-column:span 2}
.f-dados dt,.f-rot{font-size:10.5px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:var(--texto-2)}
.f-dados dd{margin:2px 0 0;font-size:12.5px;overflow-wrap:anywhere}
.sind{display:block}
.sind+.sind{margin-top:4px}
.cnpj{display:block;font-size:11.5px;color:var(--texto-3)}
.f-corpo{padding:14px 18px 16px}
.f-rot{display:flex;align-items:center;margin:0 0 6px}
.pisos{width:100%;border-collapse:collapse;font-size:13.5px}
.pisos th{text-align:left;font-size:10.5px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:var(--texto-2);padding:6px 12px;border-bottom:2px solid var(--borda-2);background:#EEF3EC}
.pisos td{padding:7px 12px;border-bottom:1px solid var(--borda);vertical-align:top}
.pisos td.num{font-weight:700;white-space:nowrap;font-variant-numeric:tabular-nums}
.pisos .nota{display:block;font-size:12px;color:#7A5B00}
/* pisos agrupados por data: uma faixa por data, com um respiro entre as datas */
.pisos tr.etapa th{padding:7px 12px;font-size:14px;letter-spacing:0;text-transform:none;color:var(--verde);background:var(--t-sim);border-bottom:1px solid var(--borda-2);font-variant-numeric:tabular-nums}
.pisos tbody tr.etapa:not(:first-child) th{border-top:12px solid var(--card)}
.pisos tr.etapa .nota{font-weight:600}
.pisos.prop{width:auto;min-width:240px;margin-top:6px;font-size:12.5px}
.f-vazio{margin:0;color:var(--texto-3)}
.f-grade{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:8px;margin-top:14px}
.f-grade:first-child{margin-top:0}
.f-info{padding:10px 12px;background:var(--t-sim);border-left:4px solid var(--st-sim);min-width:0}
.f-info.parcial{background:var(--t-parcial);border-left-color:var(--st-parcial)}
.f-info.nao{background:var(--t-nao);border-left-color:var(--st-nao)}
.f-val{margin:0;font-size:13.5px}
.f-info.nao .f-val{color:var(--texto-3)}
/* ATS: o percentual é o destaque principal do cartão */
.grande{margin:0 0 2px;font-size:30px;font-weight:700;line-height:1.1}
.grande small{font-size:13px;font-weight:600;color:var(--texto-2);margin-left:6px}
/* demais percentuais: lado a lado sobre a cor do cartão (fundo branco destoava, 02/12/2026), separados por um
   fio vertical; número em cima e rótulo embaixo */
.pcts{display:flex;margin:2px 0 8px}
.pct{flex:1 1 0;min-width:0;display:flex;flex-direction:column;padding:0 12px;border-left:1px solid var(--borda-2)}
.pct:first-child{padding-left:0;border-left:0}
.pct b{font-size:22px;font-weight:700;line-height:1.15}
.pct small{margin-top:2px;font-size:11.5px;line-height:1.3;color:var(--texto-2)}
.f-alertas{margin-top:14px;font-size:13px}
.f-alertas ul{list-style:none;padding:0}
.f-det{border-top:1px solid var(--borda);padding:0 18px}
.f-det>summary{cursor:pointer;padding:11px 0;font-size:11px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:var(--verde)}
.f-det-corpo{padding-bottom:14px}
/* detalhes e fontes */
.cab-sec{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:8px;margin-bottom:12px}
.cab-sec .rotulo{margin:0}
.btn{font:inherit;font-size:11px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:var(--verde);background:var(--card);border:1px solid var(--borda-2);padding:9px 14px;cursor:pointer}
.btn:hover{background:var(--t-sim)}
.arquivos{font-size:12px;color:var(--texto-3);margin:0 0 4px}
.arquivos summary{cursor:pointer;color:var(--texto-2)}
.arquivos summary b{font-weight:600}
.arquivos ul{list-style:none;padding:4px 0 0 18px;word-break:break-word}
.arquivos li{padding:1px 0}
.info{display:grid;grid-template-columns:170px 1fr;gap:6px 16px;padding:12px 0;border-top:1px solid var(--borda)}
.info:first-of-type{margin-top:10px}
.info .rot{font-weight:700;border-left:4px solid var(--c);padding-left:10px}
.info .st{display:block;font-weight:400;font-size:12.5px;color:var(--texto-2);margin-top:2px}
.info ul{font-size:13.5px}
.fonte{margin:6px 0 0;font-size:12px;color:var(--texto-2)}
.trecho summary{cursor:pointer;font-size:12px;color:var(--verde);margin-top:2px}
.trecho blockquote{margin:6px 0 0;padding:6px 12px;border-left:3px solid var(--c,var(--borda-2));background:var(--fundo);font-size:12.5px;color:var(--texto-2)}
.obs{margin-top:8px;padding-top:10px;border-top:1px solid var(--borda);font-size:13px;color:var(--texto-2)}
.obs b{color:var(--texto)}
/* aditivos (CCTs complementares) e como foi feito */
.f-aditivos{margin-top:14px;font-size:13px}
.f-aditivos ul{list-style:none;padding:0}
.comps{display:grid;grid-template-columns:minmax(0,1fr);gap:8px;margin-top:12px}
.ad{background:var(--card);border:1px solid var(--borda);border-left:4px solid var(--n-baixo);scroll-margin-top:12px;min-width:0}
.ad>summary{list-style:none;display:flex;gap:10px;align-items:flex-start;padding:11px 16px;cursor:pointer}
.ad>summary::-webkit-details-marker{display:none}
.ad>summary:hover{background:var(--card-2)}
.ad .seta{color:var(--verde);font-size:13px;line-height:24px;transition:transform .15s}
.ad[open]>summary .seta{transform:rotate(90deg)}
.ad-linha{display:flex;flex-direction:column;gap:7px;flex:1;min-width:0}
.ad-topo{display:flex;flex-wrap:wrap;align-items:center;gap:6px 12px}
.ad-nome{font-size:15.5px}
.ad-linha .lojas{margin:0}  /* mesmas etiquetas de loja da ficha principal, numa linha própria */
.ad-assunto{font-size:13px;color:var(--texto-2)}
.ad-topo .sit{margin-left:auto;padding:4px 8px}
.ad-infos{display:flex;flex-wrap:wrap;align-items:center;gap:6px 10px}
.ad-info{display:inline-flex;align-items:center;gap:6px;font-size:12.5px;font-weight:600;padding:2px 9px;border:1px solid var(--borda);border-left:3px solid var(--c)}
.ad-sem{font-size:12.5px;color:var(--texto-3)}
.ad-alerta{font-size:12.5px;color:var(--texto-2)}
.ad-corpo{padding:12px 16px 4px 40px;border-top:1px solid var(--borda)}
.ad .f-grade{grid-template-columns:repeat(auto-fill,minmax(200px,1fr))}
.ad .f-det{padding:0}
.ad-de{margin:0 0 10px;font-size:12.5px;color:var(--texto-2)}
.ad-resumo{margin:0 0 12px;padding-left:18px;font-size:13px}
.chip-ad{display:inline-block;padding:2px 7px;font-size:10.5px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:var(--verde);border:1px solid var(--verde)}
.passos{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px}
.passo{background:var(--card);border:1px solid var(--borda);border-top:4px solid var(--n-baixo);padding:14px 16px}
.passo.com-ia{border-top-color:var(--verde-vivo)}
.passo h3{margin:8px 0 4px}
.passo p{margin:0;font-size:13px;color:var(--texto-2)}
.ia{display:inline-block;font-size:10.5px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;padding:3px 8px;color:#fff;background:var(--n-baixo)}
.com-ia .ia{background:var(--verde-faixa)}
footer{padding-top:18px;font-size:11px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:var(--texto-3)}
.oculto{display:none!important}
@media (max-width:860px){
  .comps{grid-template-columns:minmax(0,1fr)}
  .passos,.kpis{grid-template-columns:repeat(2,minmax(0,1fr))}
  .f-dados{grid-template-columns:1fr 1fr}
}
@media (max-width:560px){
  .pagina{padding:16px 16px 32px}
  .topo{padding:16px}
  .topo h1{font-size:19px}
  .topo .pedido{font-size:18px}
  .info{grid-template-columns:1fr}
  .passos,.f-dados{grid-template-columns:minmax(0,1fr)}
  .f-dados .dois{grid-column:auto}
  .f-cab,.f-corpo,.f-det{padding-left:12px;padding-right:12px}
  .f-dados{margin:0 12px}
  .pisos th,.pisos td{padding:6px 8px}
}
@media print{
  body{background:#fff}
  .busca,.btn,.filtros{display:none}
  .ficha,.alerta{break-inside:avoid}
}
"""

JS = """
const norm = s => s.normalize('NFD').replace(/[\\u0300-\\u036f]/g, '').toLowerCase();
// filtros das fichas: texto (cidade, loja, sindicato, registro) + informação + situação
const busca = document.getElementById('busca');
const fInfo = document.getElementById('f-info');
const fSt = document.getElementById('f-st');
const contagem = document.getElementById('contagem');
function filtrar() {
  const q = norm(busca.value.trim()).replace(/[^a-z0-9]+/g, '-');
  // a informação só filtra junto com uma situação (toda CCT tem todas as informações)
  fInfo.disabled = !fSt.value;
  if (!fSt.value) fInfo.value = '';
  const inf = fInfo.value, st = fSt.value;
  let vistas = 0, total = 0;
  document.querySelectorAll('.ficha').forEach(el => {
    const sts = el.dataset.st.split(',');
    const ok = (!q || el.dataset.busca.includes(q)) &&
               (!st || (inf === '' ? sts.includes(st) : sts[+inf] === st));
    el.classList.toggle('oculto', !ok);
    total++; if (ok) vistas++;
  });
  document.querySelectorAll('.comps [data-busca]').forEach(el =>
    el.classList.toggle('oculto', q !== '' && !el.dataset.busca.includes(q)));
  const filtro = st ? ' · ' + fSt.options[fSt.selectedIndex].text + ' em ' +
                 (inf === '' ? 'alguma informação' : fInfo.options[fInfo.selectedIndex].text) : '';
  contagem.textContent = (vistas === total && !q && !st) ? 'Exibindo ' + total + ' CCTs'
                        : 'Exibindo ' + vistas + ' de ' + total + ' CCTs' + filtro;
  // aditivos que batem com a pesquisa: ficam numa seção mais abaixo, então a contagem aponta para eles
  const ads = [...document.querySelectorAll('.comps [data-busca]')].filter(el => !el.classList.contains('oculto'));
  const secAd = document.getElementById('aditivos');
  if (secAd) secAd.classList.toggle('oculto', ads.length === 0);
  if (ads.length) {
    contagem.append(' · ' + (ads.length === 1 ? '1 aditivo: ' : ads.length + ' aditivos: '));
    ads.forEach((el, i) => {
      if (i) contagem.append(', ');
      const a = document.createElement('a');
      a.href = '#' + el.id; a.textContent = el.dataset.nome + ' ↓';
      contagem.append(a);
    });
  }
}
busca.addEventListener('input', filtrar);
fInfo.addEventListener('change', filtrar);
fSt.addEventListener('change', filtrar);
function limparFiltros() { busca.value = ''; fInfo.value = ''; fSt.value = ''; filtrar(); }
document.getElementById('limpar').onclick = limparFiltros;
filtrar();
function ir(id) {
  const el = document.getElementById(id);
  if (!el) return;
  if (el.classList.contains('oculto')) limparFiltros();  // a ficha estava escondida por um filtro
  if (el.classList.contains('ad')) el.open = true;  // aditivo: a linha compacta abre ao chegar por um link
  el.scrollIntoView({behavior: 'smooth', block: 'start'});
}
// ponto de atenção clicado na ficha de uma CCT: vai até ele e destaca o que é daquela CCT
function limparDestaque() {
  document.querySelectorAll('.destaque, .marcado').forEach(el => el.classList.remove('destaque', 'marcado'));
  document.querySelectorAll('.alerta .voltar').forEach(el => el.remove());
}
function destacarAlerta(alerta, cct, nome) {
  limparDestaque();
  alerta.classList.add('destaque');
  alerta.querySelectorAll('li[data-ccts]').forEach(li => {
    if (li.dataset.ccts.split(' ').includes(cct)) li.classList.add('marcado');
  });
  const link = alerta.querySelector('.onde a[href="#' + cct + '"]');
  if (link) link.classList.add('marcado');
  const voltar = document.createElement('a');
  voltar.href = '#' + cct; voltar.className = 'voltar'; voltar.textContent = '↩ Retornar à CCT de ' + nome;
  alerta.appendChild(voltar);
  alerta.scrollIntoView({behavior: 'smooth', block: 'center'});
}
document.addEventListener('click', e => {
  limparDestaque();  // o destaque é passageiro: qualquer clique na página tira
  const a = e.target.closest('a[href^="#"]');
  if (!a) return;
  e.preventDefault();
  const alvo = document.getElementById(a.getAttribute('href').slice(1));
  if (a.dataset.de && alvo) { destacarAlerta(alvo, a.dataset.de, a.dataset.nome); return; }
  ir(a.getAttribute('href').slice(1));
});
document.addEventListener('keydown', e => { if (e.key === 'Escape') limparDestaque(); });
document.getElementById('abrir').onclick = () => document.querySelectorAll('.f-det, .ad').forEach(d => d.open = true);
document.getElementById('fechar').onclick = () => document.querySelectorAll('.f-det, .ad').forEach(d => d.open = false);
"""


def montar(dados, indice, hoje) -> str:
    COR_INFO.clear()
    for n, inf in enumerate(dados["infos"]):  # sem repetir cor: da 10ª informação em diante, cinza
        COR_INFO[inf["nome"]] = COR["infos"][n] if n < len(COR["infos"]) else COR["outra"]
    ccts = dados["ccts"]
    por_id = {c["id"]: c for c in ccts}
    principais = [c for c in ccts if not c["_complementar"]]
    comps = [c for c in ccts if c["_complementar"]]
    alertas_por_cct = {}
    for i, a in enumerate(dados.get("alertas", []), 1):
        a["_ancora"] = f"alerta-{i}"
        for cid in a.get("ccts", []):
            alertas_por_cct.setdefault(cid, []).append(a)
    for lista in alertas_por_cct.values():
        lista.sort(key=lambda a: list(NIVEL).index(a["nivel"]))
    aditivos_por_cct = {}
    for c in comps:
        aditivos_por_cct.setdefault(c["complementar"].get("principal"), []).append(c)
    corpo = (secao_topo(dados, hoje)
             + secao_foco(dados)
             + secao_legenda()
             + secao_resultado(dados, indice, principais, ccts, alertas_por_cct, aditivos_por_cct)
             + secao_complementares(dados, comps, por_id, alertas_por_cct)
             + secao_alertas(dados, por_id)
             + secao_sobre(dados))
    return f"""<!doctype html>
<html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Consulta de CCTs</title><style>{CSS}</style></head>
<body><div class="pagina">{corpo}
<footer>Gerado automaticamente pelo agente de consulta de CCTs · {hoje:%d/%m/%Y}</footer>
</div><script>{JS}</script></body></html>
"""


REGRA_APRENDIZ = ("valor_fixo", "percentual_piso", "salario_minimo", "salario_minimo_hora", "outra")


def _num(v) -> bool:
    """Número ou null (null = o texto não permite saber o valor)."""
    return v is None or (isinstance(v, (int, float)) and not isinstance(v, bool))


def faltas_para_excel(inf, r) -> list:
    """Campos que a planilha do Cargos vai usar (pedido de 26/11/2026): obrigatórios nas informações padrão.
    Dado que a CCT não traz é null ou lista vazia, nunca campo ausente; assim um esquecimento não passa calado."""
    d = r.get("dados") if isinstance(r.get("dados"), dict) else None
    if inf == "Pisos salariais":
        pisos = r.get("pisos") or []
        if not pisos or any("valor_num" not in p or not _num(p["valor_num"]) for p in pisos):
            return ["'pisos' precisa de ao menos um item, e cada piso de 'valor_num' (número, ou null se o texto "
                    "não traz o valor)"]
    elif inf == "Reajustes":
        if d is None or not d.get("etapas") or "teto" not in d or not isinstance(d.get("proporcional"), list):
            return ["'dados' precisa de 'etapas' (ao menos uma), 'teto' (número ou null) e 'proporcional' "
                    "(lista vazia se a CCT não tiver tabela)"]
        erros = []
        if any(not e.get("desde") or "percentual" not in e or not _num(e["percentual"]) or "base" not in e
               for e in d["etapas"]):
            erros.append("cada etapa precisa de 'percentual' (número ou null), 'desde' e 'base' (mês dos salários "
                         "sobre os quais incide, ou null)")
        if not _num(d["teto"]):
            erros.append("'teto' deve ser número ou null")
        if any(not l.get("admissao") or l.get("percentual") is None or not _num(l["percentual"])
               for l in d["proporcional"]):
            erros.append("cada linha de 'proporcional' precisa de 'admissao' e 'percentual' (número)")
        return erros
    elif inf == "Retroatividade":
        if (d is None or "desde" not in d or not isinstance(d.get("pagamento"), list) or "parcelas" not in d
                or not _num(d["parcelas"])):
            return ["'dados' precisa de 'desde' (data ou null), 'pagamento' (lista de meses, vazia se a CCT não "
                    "diz) e 'parcelas' (número ou null)"]
    elif inf == "Jovem aprendiz":
        if d is None or d.get("regra") not in REGRA_APRENDIZ:
            return [f"'dados' precisa de 'regra' ({', '.join(REGRA_APRENDIZ)})"]
    elif inf == "Quebra de caixa":
        if d is None or not d.get("regras") or any("percentual" not in g or not _num(g["percentual"])
                                                   or not g.get("base") for g in d["regras"]):
            return ["'dados' precisa de 'regras' (ao menos uma), cada uma com 'percentual' (número ou null) e "
                    "'base'"]
    elif inf == "Horas extras":
        if d is None or not isinstance(d.get("adicionais"), list) or any(
                "percentual" not in a or not _num(a["percentual"]) or not a.get("quando") for a in d["adicionais"]):
            return ["'dados' precisa de 'adicionais' (lista vazia se a CCT não traz percentual), cada um com "
                    "'percentual' (número ou null) e 'quando'"]
    return []


def datas_dos_pisos(pisos, m):
    """Datas dos pisos (pedido de 02/12/2026): o relatório agrupa os pisos por data, então cada 'desde' precisa ser
    uma data real, sem a mesma função duas vezes na mesma data. Data fora da vigência da CCT não é erro (o texto pode
    trazer assim), mas volta como aviso para o agente conferir na cláusula; a tabela de pisos também a marca."""
    erros, fora, vistas = [], [], set()
    for p in pisos:
        if not data_br(p["desde"]):
            erros.append(f"piso '{p['funcao']}': 'desde' deve ser uma data real, em dd/mm/aaaa (está '{p['desde']}')")
        elif (p["funcao"], p["desde"]) in vistas:
            erros.append(f"piso '{p['funcao']}' repetido em {p['desde']}: um item por função em cada data")
        elif fora_da_vigencia(p["desde"], m["vigencia_inicio"], m["vigencia_fim"]) and p["desde"] not in fora:
            fora.append(p["desde"])
        vistas.add((p["funcao"], p["desde"]))
    vigencia = f"{br(m['vigencia_inicio'])} a {br(m['vigencia_fim'])}"
    return erros, [f"piso em {d}, fora da vigência da CCT ({vigencia})" for d in fora]


def conferir(dados, indice) -> list:
    """Para cedo, com mensagem clara, se o JSON tiver algo que o relatório não sabe mostrar.
    Devolve os avisos: o que pode estar certo, mas o agente precisa confirmar no texto da CCT."""
    erros, avisos = [], []
    nomes = [i["nome"] for i in dados.get("infos", [])]
    for c in dados.get("ccts", []):
        if c.get("id") not in indice["ccts"]:
            erros.append(f"CCT '{c.get('nome')}': id '{c.get('id')}' não está no índice")
            continue
        if c.get("complementar"):
            continue
        for inf in nomes:
            r = c.get("infos", {}).get(inf)
            if not r or r.get("st") not in ROTULO:
                erros.append(f"CCT '{c['nome']}': falta '{inf}' ou o status não é sim/parcial/nao")
                continue
            pisos = r.get("pisos", [])
            if any(not p.get("funcao") or not p.get("valor") or not p.get("desde") for p in pisos):
                erros.append(f"CCT '{c['nome']}', {inf}: todo piso precisa de 'funcao', 'valor' e 'desde'")
            elif pisos:
                e, a = datas_dos_pisos(pisos, indice["ccts"][c["id"]])
                erros += [f"CCT '{c['nome']}', {inf}: {x}" for x in e]
                avisos += [f"CCT '{c['nome']}', {inf}: {x}" for x in a]
            if r["st"] != "nao":
                erros += [f"CCT '{c['nome']}', {inf}: {e}" for e in faltas_para_excel(inf, r)]
    for a in dados.get("alertas", []):
        if a.get("nivel") not in NIVEL:
            erros.append(f"Ponto de atenção '{a.get('titulo')}': nível deve ser alto, medio ou baixo")
        for cid in a.get("ccts", []):
            if cid not in {c.get("id") for c in dados.get("ccts", [])}:
                erros.append(f"Ponto de atenção '{a.get('titulo')}': id '{cid}' não está entre as CCTs do JSON")
    if erros:
        sys.exit("Corrija o resultado.json:\n- " + "\n- ".join(erros))
    return avisos


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    caminho = Path(sys.argv[1]) if len(sys.argv) > 1 else PROJETO / "saida" / "resultado.json"
    bruto = json.loads(caminho.read_text(encoding="utf-8"))
    avisos = conferir(bruto, f._carregar_indice())
    dados, indice, hoje = carregar(caminho)
    destino = Path(sys.argv[2]) if len(sys.argv) > 2 else PROJETO / "saida" / "consulta.html"
    destino.write_text(montar(dados, indice, hoje), encoding="utf-8")
    principais = sum(1 for c in dados["ccts"] if not c["_complementar"])
    print(f"Relatório salvo em {destino} ({principais} CCTs principais, "
          f"{len(dados['ccts']) - principais} aditivos, {len(dados.get('alertas', []))} pontos de atenção)")
    if avisos:
        print("Datas de piso a confirmar na cláusula (a tabela de pisos marca com ⚠):\n- " + "\n- ".join(avisos))


if __name__ == "__main__":
    main()
