"""
Ferramenta do agente de CCTs.

Lê os PDFs uma vez, guarda o texto (marcando cada página) e deixa o agente
procurar e ler só o que interessa, sem abrir os 600 arquivos.

Comandos (rodar na pasta do projeto):

    python ferramentas.py extrair
        Lê os PDFs da pasta do config.ini (PastaCCTs) e guarda o texto em saida/textos/.
        Arquivos que não mudaram desde a última vez não são lidos de novo.
        PDF sem texto (escaneado, foto): usa a transcrição manual de saida/textos_manual/
        (<nome do PDF>.txt, feita ao literal pelo extrator-ccts), e a CCT entra normal
        na busca e na leitura como as demais.

    python ferramentas.py buscar --termo "auxilio creche" --termo "creche" --situacao vencida
        Lista as CCTs que citam algum dos termos, com as páginas e um trecho.
        Acentos, maiúsculas e hífens não importam. Outros filtros:
          --todos              exige todos os termos na mesma CCT
          --nome "SANTA ROSA"  só arquivos com esse pedaço no nome (loja, cidade, SINDxxxx)
          --situacao           vigente | vencida | futura | sem_vigencia
          --atrasadas          só arquivos da pasta ATRASADOS do Robô Mediador (lojas cuja
                               data-base já passou na planilha de acompanhamento)
          --novas              só as CCTs ainda não analisadas (consulta diária), as mais
                               recentes primeiro, até o LimiteDiario do config.ini
          --varejo             só CCTs do comércio varejista ou do comércio em geral (pela
                               abrangência e pelo sindicato patronal); as outras saem numa lista à parte
        Sem --termo, só lista as CCTs que passam nos filtros.

    python ferramentas.py marcar
        Anota as CCTs de saida/resultado.json como analisadas (saida/analisadas.json),
        para a consulta diária não repetir. Rodar só depois que o relatório foi enviado.

    python ferramentas.py ler <id> --paginas 1-3
        Mostra o texto da CCT (ou só das páginas pedidas). <id> é o código entre
        colchetes que o buscar mostra; também aceita parte do nome do arquivo.

    python ferramentas.py ler <id> --sumario
        Lista as cláusulas da CCT (título e página), para escolher o que ler.

    python ferramentas.py ler <id> --clausula "piso" --clausula "salario normativo"
        Mostra só as cláusulas cujo título tem algum desses termos.
"""
import argparse
import configparser
import hashlib
import json
import os
import re
import sys
import unicodedata
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from functools import lru_cache

import pypdfium2 as pdfium  # ~30x mais rápido que o pdfplumber para extrair texto

AQUI = os.path.dirname(os.path.abspath(__file__))
PASTA_TEXTOS = os.path.join(AQUI, "saida", "textos")
# transcrições manuais do extrator-ccts, para PDF sem texto (escaneado): <nome do PDF>.txt
PASTA_TEXTOS_MANUAL = os.path.join(AQUI, "saida", "textos_manual")
INDICE = os.path.join(AQUI, "saida", "indice.json")
ANALISADAS = os.path.join(AQUI, "saida", "analisadas.json")  # CCTs que já saíram num relatório diário
# o que a última busca deixou de fora (outra categoria, PDF sem texto), arquivo por arquivo: o e-mail lista pelo nome
ULTIMA_BUSCA = os.path.join(AQUI, "saida", "ultima_busca.json")
# o Robô Mediador move para Downloads\ATRASADOS as CCTs das lojas cuja data-base já passou
# (coluna H da planilha de acompanhamento): a loja está atrasada, a CCT pode estar vigente
PASTA_ATRASADOS = "ATRASADOS"
LIMITE_DIARIO = 10  # se o config.ini não tiver LimiteDiario
# configuração fora do projeto (não vai para o git), no mesmo arquivo do e-mail, como nos robôs
CONFIG_INI = os.path.join(os.path.expanduser("~"), ".AgenteLeituraCCTs", "config.ini")
MODELO_INI = ("[Pastas]\nPastaCCTs = \n\n[Consulta]\nLimiteDiario = 10\n\n"
              "[Email]\nEmailRemetente = \nSenhaApp = \nEmailDestinatario = \n")

MESES = {"janeiro": 1, "fevereiro": 2, "marco": 3, "abril": 4, "maio": 5, "junho": 6,
         "julho": 7, "agosto": 8, "setembro": 9, "outubro": 10, "novembro": 11, "dezembro": 12}
# Frase padrão do Mediador: "...vigência no período de 01º de maio de 2026 a 30 de abril
# de 2027 e a data-base da categoria em 01º de maio."
RE_VIGENCIA = re.compile(r"per[íi]odo de (.+?) a (.+?) e a data-base da categoria em (.+?)[.;]", re.I)
RE_PAGINA = re.compile(r"^=== PÁGINA (\d+) ===$", re.M)
# O Mediador numera as cláusulas por extenso: "CLÁUSULA DÉCIMA PRIMEIRA - TÍTULO".
# Só letras no rótulo: "CLÁUSULA 04 - ..." no meio do texto é citação, não cláusula nova.
RE_CLAUSULA = re.compile(r"^[ \t]*(CL[ÁA]USULA[ \t]+[A-ZÀ-Ú \t]{2,60}?)[ \t]+-[ \t]+(.+?)[ \t]*$", re.M)
RE_CONTROLE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")
# Topo da 1ª página: "NÚMERO DE REGISTRO NO MTE: RS005053/2025" (é como a CCT é achada no Mediador)
RE_REGISTRO = re.compile(r"REGISTRO NO MTE:\s*([A-Z]{2}\d{6}/\d{4})")
# "NÚMERO DA SOLICITAÇÃO: MR045356/2025": o número da CCT no Mediador. Identifica a CCT que ainda não tem
# registro no MTE no texto, e marca onde começam as partes quando o PDF abre com um recibo de protocolo.
RE_MR_PROPRIO = re.compile(r"N[ÚU]MERO DA SOLICITA[ÇC][ÃA]O:\s*(MR\d{6}/\d{4})", re.I)
# Tipo do documento; o PDF pode começar por um recibo de protocolo do SEI antes da CCT
RE_TIPO = re.compile(r"^[ \t]*((?:CONVEN[ÇC][ÃA]O COLETIVA|TERMO ADITIVO|ACORDO COLETIVO)[^\n]*)", re.I | re.M)
# Partes da CCT no cabeçalho: "SINDICATO ..., CNPJ n. 91.695.288/0001-11, neste ato representado(a) por ...;"
# O nome do representante (pessoa física) fica de fora: só nome do sindicato e CNPJ.
RE_PARTE = re.compile(r"([^;]+?),\s*CNPJ\s*n\.?\s*([\d.\s/-]+?),\s*neste\s+ato", re.S)
# A ordem das partes muda de CCT para CCT; o lado dos empregados é reconhecido pelo nome
RE_LABORAL = re.compile(r"\b(empregad\w*|empreg|trabalhador\w*|trab|comerciari\w*)\b")
# "abrangerá a(s) categoria(s) Empregados no Comércio Varejista, com abrangência territorial em ..."
RE_ABRANGENCIA = re.compile(r"abranger[áa] a\(s\) categoria\(s\)\s*(.+?)\s*,?\s*(?:com\s+)?abrang[êe]ncia\s+territorial",
                            re.S | re.I)
# o Robô Mediador às vezes baixa para a loja a CCT de outra categoria do mesmo sindicato de empregados
OUTRAS_CATEGORIAS = [("agricol", "produtos agrícolas"), ("agentes autonomos", "agentes autônomos"),
                     ("despachante", "despachantes"), ("pessoas fisicas e juridicas", "prestação de serviços")]


# ------------------------------------------------------------------ utilidades

@lru_cache(maxsize=None)
def _letra(ch: str) -> str:
    base = unicodedata.normalize("NFKD", ch)[:1].lower()[:1]
    return base if base.isalnum() else " "


def _simplificar(texto: str) -> str:
    """Tira acentos, maiúsculas e pontuação mantendo o MESMO tamanho do texto.
    Assim a posição achada no texto simplificado serve para recortar o original."""
    return "".join(map(_letra, texto))


def _normal(texto: str) -> str:
    return " ".join(_simplificar(texto).split())


def _para_data(s: str) -> str:
    """'01º de maio de 2026' ou '01/05/2026' -> '2026-05-01' ('' se não reconhecer)."""
    s = _simplificar(s)  # "01º de maio" vira "01o de maio"; "01/05/2026" vira "01 05 2026"
    try:
        m = re.search(r"(\d{1,2})o?\s+de\s+([a-z]+)\s+de\s+(\d{4})", s)
        if m and m.group(2) in MESES:
            return date(int(m.group(3)), MESES[m.group(2)], int(m.group(1))).isoformat()
        m = re.search(r"(\d{1,2})\s+(\d{1,2})\s+(\d{4})", s)
        if m:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1))).isoformat()
    except ValueError:
        pass
    return ""


def _br(iso: str) -> str:
    return f"{iso[8:10]}/{iso[5:7]}/{iso[:4]}" if iso else "?"


def _situacao(cct: dict) -> str:
    inicio, fim = cct.get("vigencia_inicio"), cct.get("vigencia_fim")
    if not fim:
        return "sem_vigencia"
    hoje = date.today().isoformat()
    if inicio and hoje < inicio:
        return "futura"
    return "vigente" if hoje <= fim else "vencida"


def _config() -> configparser.ConfigParser:
    config = configparser.ConfigParser(interpolation=None)  # sem interpolação: um % no caminho não quebra
    config.read(CONFIG_INI, encoding="utf-8")
    return config


def _em_atrasados(caminho: str) -> bool:
    """O arquivo está numa pasta ATRASADOS (ou numa subpasta dela) do Robô Mediador."""
    return PASTA_ATRASADOS in os.path.normpath(caminho).upper().split(os.sep)[:-1]


def _pasta_ccts() -> str:
    """Pasta dos PDFs: PastaCCTs na seção [Pastas] do config.ini. Vazia se não estiver preenchida."""
    return _config().get("Pastas", "PastaCCTs", fallback="").strip().strip('"')


def _carregar_indice() -> dict:
    if not os.path.exists(INDICE):
        return {"arquivos": {}, "ccts": {}}
    with open(INDICE, encoding="utf-8") as f:
        return json.load(f)


def _caminho_texto(cct_id: str) -> str:
    return os.path.join(PASTA_TEXTOS, f"{cct_id}.txt")


def _registro(cct_id: str) -> str:
    """Número de registro no MTE (ex.: RS005053/2025); '' se não estiver no topo do texto."""
    with open(_caminho_texto(cct_id), encoding="utf-8") as f:
        m = RE_REGISTRO.search(f.read(3000))
    return m.group(1) if m else ""


def _mr(cct_id: str) -> str:
    """Número da solicitação no Mediador (ex.: MR045356/2025), do cabeçalho da CCT; '' se não houver."""
    with open(_caminho_texto(cct_id), encoding="utf-8") as f:
        m = RE_MR_PROPRIO.search(f.read(8000))
    return m.group(1) if m else ""


def _sindicatos(cct_id: str) -> dict:
    """{'laboral': [(nome, cnpj)], 'patronal': [...]} lidos do cabeçalho do Mediador.
    Se não der para separar os lados, devolve {'partes': [...]}; se não achar o cabeçalho, {}."""
    with open(_caminho_texto(cct_id), encoding="utf-8") as f:
        topo = f.read(8000)
    inicio, fim = topo.find("mediador/."), topo.find("celebram")
    if inicio >= 0:
        inicio += len("mediador/.")
    else:  # PDF que começa por recibo de protocolo do SEI: as partes vêm logo depois do número da solicitação
        m = RE_MR_PROPRIO.search(topo)
        inicio = m.end() if m else -1
    if inicio < 0 or fim < inicio:
        return {}
    bloco = topo[inicio:fim]
    # termos aditivos vinculados aparecem antes das partes: não são sindicatos
    bloco = re.sub(r"^.*(TERMOS? ADITIVO|Processo n|Registro n).*$", "", bloco, flags=re.M | re.I)
    partes = []
    for nome, cnpj in RE_PARTE.findall(bloco):
        nome = re.sub(r"^E\s+", "", " ".join(nome.split()))  # o "E" entre os dois lados
        partes.append((nome, re.sub(r"\s", "", cnpj)))
    lados = {"laboral": [], "patronal": []}
    for nome, cnpj in partes:
        simples = _normal(nome)
        laboral = RE_LABORAL.search(simples) and "empregador" not in simples
        lados["laboral" if laboral else "patronal"].append((nome, cnpj))
    if lados["laboral"] and lados["patronal"]:
        return lados
    return {"partes": partes} if partes else {}


def _categoria(cct_id: str) -> tuple[bool, str]:
    """(é do comércio varejista?, categoria como está na abrangência). Comércio em geral conta como varejo.
    Sem a cláusula de abrangência no texto, também conta como varejo: o leitor confere."""
    with open(_caminho_texto(cct_id), encoding="utf-8") as f:
        topo = f.read(12000)
    m = RE_ABRANGENCIA.search(topo)
    texto = " ".join(m.group(1).split())[:120] if m else ""
    abrangencia = _normal(texto)
    sindicatos = _sindicatos(cct_id)
    patronal = " ".join(_normal(n) for n, _ in sindicatos.get("patronal", sindicatos.get("partes", [])))
    for chave, nome in OUTRAS_CATEGORIAS:
        if chave in abrangencia:
            return False, nome
    if "varejist" in abrangencia:
        return True, texto
    if "atacadist" in abrangencia or ("atacadist" in patronal and not re.search(r"varejist|lojist", patronal)):
        return False, "comércio atacadista"
    return True, texto or "abrangência não encontrada"


def _carregar_analisadas() -> dict:
    if not os.path.exists(ANALISADAS):
        return {}
    with open(ANALISADAS, encoding="utf-8") as f:
        return json.load(f)


def _ler_paginas(cct_id: str) -> list[str]:
    with open(_caminho_texto(cct_id), encoding="utf-8") as f:
        partes = RE_PAGINA.split(f.read())
    return [t.strip("\n") for t in partes[2::2]]  # split devolve ['', '1', texto1, '2', texto2, ...]


def _clausulas(cct_id: str) -> list[tuple[int, str, str]]:
    """(página, título, texto) de cada cláusula. O texto vai até o começo da próxima."""
    with open(_caminho_texto(cct_id), encoding="utf-8") as f:
        texto = f.read()
    achados = list(RE_CLAUSULA.finditer(texto))
    clausulas = []
    for i, m in enumerate(achados):
        fim = achados[i + 1].start() if i + 1 < len(achados) else len(texto)
        pagina = texto.count("=== PÁGINA ", 0, m.start())  # marcas de página antes da cláusula
        titulo = f"{' '.join(m.group(1).split())} - {m.group(2).strip()}"
        clausulas.append((pagina, titulo, texto[m.start():fim].strip()))
    return clausulas


# -------------------------------------------------------------------- extrair

def _ler_pdf(caminho: str) -> tuple[list[str], str]:
    """Devolve (texto de cada página, mensagem de erro)."""
    try:
        pdf = pdfium.PdfDocument(caminho)
        try:
            paginas = []
            for i in range(len(pdf)):
                pagina = pdf[i]
                textpage = pagina.get_textpage()
                texto = textpage.get_text_range().replace("\r\n", "\n").replace("\r", "\n")
                paginas.append(RE_CONTROLE.sub("", texto))
                textpage.close()
                pagina.close()
            return paginas, ""
        finally:
            pdf.close()
    except Exception as e:
        return [], f"{type(e).__name__}: {e}"


def _ler_manual(nome_pdf: str) -> list[str]:
    """Transcrição manual do extrator-ccts: saida/textos_manual/<nome do PDF>.txt,
    com a marca === PÁGINA n === antes de cada página. Devolve as páginas, ou [] se não houver."""
    caminho = os.path.join(PASTA_TEXTOS_MANUAL, os.path.splitext(nome_pdf)[0] + ".txt")
    if not os.path.exists(caminho):
        return []
    with open(caminho, encoding="utf-8-sig") as f:
        texto_manual = f.read().replace("\r\n", "\n").replace("\r", "\n")
    partes = RE_PAGINA.split(texto_manual)
    paginas = [RE_CONTROLE.sub("", t).strip() for t in partes[2::2]]
    return paginas if any(paginas) else []


def _dados_cct(paginas: list[str]) -> dict:
    inicio = re.sub(r"\s+", " ", " ".join(paginas)[:20000])  # a vigência fica sempre no começo
    m = RE_TIPO.search("\n".join(paginas[:2]))
    tipo = m.group(1).strip() if m else next((l.strip() for l in paginas[0].splitlines() if l.strip()), "") if paginas else ""
    m = RE_VIGENCIA.search(inicio)
    return {
        "paginas": len(paginas),
        "tipo": tipo[:100],
        "vigencia_inicio": _para_data(m.group(1)) if m else "",
        "vigencia_fim": _para_data(m.group(2)) if m else "",
        "data_base": m.group(3).strip()[:40] if m else "",
    }


def extrair(args) -> int:
    pasta = _pasta_ccts()
    if not pasta:
        if not os.path.exists(CONFIG_INI):  # primeira vez neste computador: cria o config.ini para preencher
            os.makedirs(os.path.dirname(CONFIG_INI), exist_ok=True)
            with open(CONFIG_INI, "w", encoding="utf-8") as f:
                f.write(MODELO_INI)
        print(f"Falta a pasta das CCTs: preencha PastaCCTs na seção [Pastas] de {CONFIG_INI}")
        return 1
    if not os.path.isdir(pasta):
        print(f"Pasta não encontrada: {pasta} (confira PastaCCTs em {CONFIG_INI})")
        return 1

    indice = _carregar_indice()
    atuais, para_ler = {}, []
    for raiz, _, nomes in os.walk(pasta):
        for nome in nomes:
            if not nome.lower().endswith(".pdf"):
                continue
            caminho = os.path.join(raiz, nome)
            st = os.stat(caminho)
            antigo = indice["arquivos"].get(caminho)
            if antigo and (antigo["mtime"], antigo["tamanho"]) == (st.st_mtime, st.st_size):
                # ganhou transcrição manual desde a última leitura: processa de novo
                if antigo.get("erro", "").startswith("sem texto") and _ler_manual(nome):
                    para_ler.append((caminho, st))
                else:
                    atuais[caminho] = antigo  # não mudou: aproveita a leitura anterior
            else:
                para_ler.append((caminho, st))

    # Vários PDFs ao mesmo tempo, um por núcleo do processador
    caminhos = [c for c, _ in para_ler]
    if len(caminhos) > 20:
        with ProcessPoolExecutor(max_workers=min(os.cpu_count() or 4, 16)) as executor:
            lidos = list(executor.map(_ler_pdf, caminhos, chunksize=8))
    else:
        lidos = [_ler_pdf(c) for c in caminhos]

    os.makedirs(PASTA_TEXTOS, exist_ok=True)
    via_manual = []  # PDFs escaneados que entraram pela transcrição manual do extrator-ccts
    for (caminho, st), (paginas, erro) in zip(para_ler, lidos):
        item = {"arquivo": os.path.basename(caminho), "id": "", "mtime": st.st_mtime,
                "tamanho": st.st_size, "erro": erro}
        texto = "\n".join(paginas)
        if not erro and len(texto.strip()) < 200:
            item["erro"] = "sem texto (provável PDF escaneado)"
        if item["erro"].startswith("sem texto"):
            manual = _ler_manual(item["arquivo"])
            if manual:  # transcrição ao literal no lugar do texto que o PDF não tem
                paginas, texto, item["erro"] = manual, "\n".join(manual), ""
                via_manual.append(item["arquivo"])
        if not item["erro"]:
            # Mesmo texto = mesma CCT: várias lojas usam a mesma e ela é guardada uma vez só
            cct_id = hashlib.sha1(texto.encode("utf-8")).hexdigest()[:10]
            item["id"] = cct_id
            if cct_id not in indice["ccts"] or not os.path.exists(_caminho_texto(cct_id)):
                with open(_caminho_texto(cct_id), "w", encoding="utf-8") as f:
                    for n, t in enumerate(paginas, start=1):
                        f.write(f"=== PÁGINA {n} ===\n{t.strip()}\n")
            indice["ccts"][cct_id] = _dados_cct(paginas)  # recalcula a cada leitura: pega melhorias do cabeçalho
        atuais[caminho] = item

    # CCTs que nenhum arquivo usa mais (arquivo apagado ou trocado) saem do índice
    usados = {a["id"] for a in atuais.values() if a["id"]}
    for cct_id in list(indice["ccts"]):
        if cct_id not in usados:
            del indice["ccts"][cct_id]
            if os.path.exists(_caminho_texto(cct_id)):
                os.remove(_caminho_texto(cct_id))

    indice["arquivos"] = atuais
    with open(INDICE, "w", encoding="utf-8") as f:
        json.dump(indice, f, ensure_ascii=False, indent=1)

    sem_texto = [a["arquivo"] for a in atuais.values() if a["erro"]]
    print(f"{len(atuais)} arquivos ({len(para_ler)} lidos agora, {len(atuais) - len(para_ler)} sem mudança) "
          f"-> {len(indice['ccts'])} CCTs diferentes")
    if sem_texto:
        print(f"Atenção: {len(sem_texto)} arquivo(s) sem texto, fora da busca: {'; '.join(sem_texto[:10])}")
    if via_manual:
        print(f"{len(via_manual)} arquivo(s) usaram transcrição manual (saida/textos_manual/): "
              f"{'; '.join(via_manual[:10])}")
    return 0


# --------------------------------------------------------------------- buscar

def _trecho(pagina: str, inicio: int, fim: int) -> str:
    recorte = re.sub(r"\s+", " ", pagina[max(0, inicio - 150):fim + 250]).strip()
    return f"...{recorte}..."


def buscar(args) -> int:
    indice = _carregar_indice()
    if not indice["ccts"]:
        print("Nenhum texto extraído. Rode antes: python ferramentas.py extrair")
        return 1

    filtro_nome = _normal(args.nome) if args.nome else ""
    grupos = {}  # id da CCT -> arquivos (lojas) que usam essa CCT
    for caminho, item in indice["arquivos"].items():
        if not item["id"] or filtro_nome not in _normal(item["arquivo"]):
            continue
        if args.atrasadas and not _em_atrasados(caminho):
            continue
        grupos.setdefault(item["id"], []).append(item["arquivo"])
    if args.situacao:
        grupos = {i: a for i, a in grupos.items() if _situacao(indice["ccts"][i]) == args.situacao}
    if args.novas:
        analisadas = _carregar_analisadas()
        grupos = {i: a for i, a in grupos.items() if i not in analisadas}
    categorias = {i: _categoria(i) for i in grupos}
    fora_do_varejo = []  # CCTs de outra categoria: não entram na leitura, só na lista à parte
    if args.varejo:
        fora_do_varejo = [(i, grupos.pop(i), categorias[i][1]) for i in list(grupos) if not categorias[i][0]]

    # "auxílio-creche" vira o padrão "auxilio\s+creche": acha "AUXÍLIO CRECHE", "auxilio-creche",
    # "Auxílio\ncreche"... Sem \b no final, "creche" também acha "creches".
    padroes = [re.compile(r"\b" + r"\s+".join(map(re.escape, _simplificar(t).split())))
               for t in args.termo if _simplificar(t).strip()]

    achados = []
    for cct_id, arquivos in grupos.items():
        if not padroes:
            achados.append((cct_id, arquivos, [], []))
            continue
        termos_achados, paginas_com_termo, trechos = set(), [], []
        for n, pagina in enumerate(_ler_paginas(cct_id), start=1):
            simples = _simplificar(pagina)
            primeiro = None
            for i, padrao in enumerate(padroes):
                m = padrao.search(simples)
                if m:
                    termos_achados.add(i)
                    primeiro = primeiro or m
            if primeiro:
                paginas_com_termo.append(n)
                if len(trechos) < args.trechos:
                    trechos.append((n, _trecho(pagina, primeiro.start(), primeiro.end())))
        if termos_achados and (not args.todos or len(termos_achados) == len(padroes)):
            achados.append((cct_id, arquivos, paginas_com_termo, trechos))

    if args.novas:
        # a fila anda das CCTs mais recentes para as mais antigas, no máximo LimiteDiario por dia
        limite = _config().getint("Consulta", "LimiteDiario", fallback=LIMITE_DIARIO)
        fila = len(achados)
        achados.sort(key=lambda a: (indice["ccts"][a[0]]["vigencia_inicio"], min(a[1])), reverse=True)
        achados = achados[:limite]
        resto = fila - len(achados)
        print(f"Fila da consulta diária: {fila} CCT(s) ainda não analisada(s); hoje entram as {len(achados)} "
              f"mais recentes (LimiteDiario = {limite} no config.ini)"
              f"{f'; ficam {resto} para os próximos dias' if resto else ''}.")
    else:
        achados.sort(key=lambda a: min(a[1]))
    if fora_do_varejo:
        print(f"Fora do varejo (não entram na leitura): {len(fora_do_varejo)} CCT(s) de outra categoria")
        for cct_id, arquivos, categoria in sorted(fora_do_varejo, key=lambda f: min(f[1])):
            print(f"  [{cct_id}] {categoria} | registro MTE {_registro(cct_id) or '?'} | "
                  f"arquivos ({len(arquivos)}): {'; '.join(sorted(arquivos))}")
        print()
    total_arquivos = sum(len(a[1]) for a in achados)
    print(f"{len(achados)} CCT(s) encontrada(s), usadas por {total_arquivos} arquivo(s) "
          f"(de {len(grupos)} CCTs que passaram nos filtros)")
    for cct_id, arquivos, paginas_com_termo, trechos in achados[:args.limite]:
        cct = indice["ccts"][cct_id]
        print(f"\n[{cct_id}] {_situacao(cct).upper()} | registro MTE {_registro(cct_id) or '?'} | vigência "
              f"{_br(cct['vigencia_inicio'])} a {_br(cct['vigencia_fim'])} | {cct['paginas']} págs | {cct['tipo']}")
        print(f"  arquivos ({len(arquivos)}): {'; '.join(sorted(arquivos))}")
        print(f"  categoria: {categorias[cct_id][1]}{'' if categorias[cct_id][0] else ' (outra categoria)'}")
        if paginas_com_termo:
            print(f"  termos nas páginas: {', '.join(map(str, paginas_com_termo))}")
        for n, trecho in trechos:
            print(f"  pág. {n}: {trecho}")
    if len(achados) > args.limite:
        print(f"\n... e mais {len(achados) - args.limite} CCT(s). Refine os termos/filtros ou aumente --limite.")

    sem_texto = [a["arquivo"] for a in indice["arquivos"].values() if a["erro"]]
    if sem_texto:
        print(f"\nAtenção: {len(sem_texto)} arquivo(s) sem texto não entram na busca: {'; '.join(sem_texto[:10])}")

    # registro desta busca, sem IA: arquivos que ficaram de fora, com o motivo (o PDF sem texto não tem CCT,
    # então só os filtros de nome e de pasta ATRASADOS valem para ele)
    registro = {
        "encontradas": [a[0] for a in achados],
        "fora_do_varejo": sorted(({"arquivo": arq, "categoria": cat} for _, arqs, cat in fora_do_varejo for arq in arqs),
                                 key=lambda x: x["arquivo"]),
        "sem_texto": sorted(a["arquivo"] for c, a in indice["arquivos"].items()
                            if a["erro"] and filtro_nome in _normal(a["arquivo"])
                            and (not args.atrasadas or _em_atrasados(c))),
    }
    with open(ULTIMA_BUSCA, "w", encoding="utf-8") as f:
        json.dump(registro, f, ensure_ascii=False, indent=1)
    return 0


# ------------------------------------------------------------------------ ler

def _achar_id(indice: dict, procurado: str) -> str:
    if procurado in indice["ccts"]:
        return procurado
    alvo = _normal(procurado)
    ids = {a["id"] for a in indice["arquivos"].values() if a["id"] and alvo in _normal(a["arquivo"])}
    if len(ids) == 1:
        return ids.pop()
    if not ids:
        print(f"Nenhuma CCT com id ou arquivo '{procurado}'. Use o id que o buscar mostra.")
    else:
        print(f"'{procurado}' corresponde a {len(ids)} CCTs diferentes: {', '.join(sorted(ids))}. Use o id.")
    return ""


def _intervalo(texto: str, total: int) -> list[int]:
    """'1-3,7' -> [1, 2, 3, 7], sem passar do total de páginas."""
    paginas = set()
    for parte in texto.split(","):
        inicio, _, fim = parte.strip().partition("-")
        paginas.update(range(int(inicio), int(fim or inicio) + 1))
    return sorted(p for p in paginas if 1 <= p <= total)


def ler(args) -> int:
    indice = _carregar_indice()
    cct_id = _achar_id(indice, args.id)
    if not cct_id:
        return 1
    paginas = _ler_paginas(cct_id)
    try:
        escolhidas = _intervalo(args.paginas, len(paginas)) if args.paginas else range(1, len(paginas) + 1)
    except ValueError:
        print(f"--paginas inválido: '{args.paginas}'. Use, por exemplo, 1-3 ou 6-8,12")
        return 1

    cct = indice["ccts"][cct_id]
    arquivos = sorted(a["arquivo"] for a in indice["arquivos"].values() if a["id"] == cct_id)
    print(f"CCT [{cct_id}] {_situacao(cct).upper()} | registro MTE {_registro(cct_id) or '?'} | vigência "
          f"{_br(cct['vigencia_inicio'])} a {_br(cct['vigencia_fim'])} | data-base {cct['data_base'] or '?'} | "
          f"{len(paginas)} págs")
    print(f"Arquivos ({len(arquivos)}): {'; '.join(arquivos)}")
    print(f"Texto completo: {os.path.relpath(_caminho_texto(cct_id), AQUI)}\n")

    if args.sumario:
        for pagina, titulo, _ in _clausulas(cct_id):
            print(f"pág. {pagina:>2} | {titulo}")
        return 0

    if args.clausula:
        termos = [_normal(t) for t in args.clausula]
        escolhidas_cl = [c for c in _clausulas(cct_id) if any(t in _normal(c[1]) for t in termos)]
        if not escolhidas_cl:
            print(f"Nenhuma cláusula com {args.clausula} no título. Veja os títulos com --sumario.")
        for pagina, _, texto in escolhidas_cl:
            print(f"--- pág. {pagina} ---\n{texto}\n")
        return 0

    for n in escolhidas:
        print(f"=== PÁGINA {n} ===\n{paginas[n - 1]}\n")
    return 0


# --------------------------------------------------------------------- marcar

def marcar(args) -> int:
    with open(args.resultado, encoding="utf-8") as f:
        dados = json.load(f)
    indice = _carregar_indice()
    analisadas = _carregar_analisadas()
    novas = [c["id"] for c in dados.get("ccts", []) if c.get("id") in indice["ccts"] and c["id"] not in analisadas]
    dia = dados.get("data") or date.today().isoformat()
    for cct_id in novas:
        analisadas[cct_id] = {"data": dia, "registro": _registro(cct_id)}
    with open(ANALISADAS, "w", encoding="utf-8") as f:
        json.dump(analisadas, f, ensure_ascii=False, indent=1)
    fila = len(set(indice["ccts"]) - set(analisadas))
    print(f"{len(novas)} CCT(s) anotada(s) como analisada(s). Total já analisado: {len(analisadas)}; "
          f"na fila: {fila}.")
    return 0


# ----------------------------------------------------------------------- main

def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Ferramenta do agente de CCTs")
    comandos = parser.add_subparsers(dest="comando", required=True)

    comandos.add_parser("extrair", help="lê os PDFs e guarda o texto")

    b = comandos.add_parser("buscar", help="procura termos nas CCTs")
    b.add_argument("--termo", action="append", default=[], help="pode repetir; acentos e maiúsculas não importam")
    b.add_argument("--todos", action="store_true", help="exige todos os termos na mesma CCT")
    b.add_argument("--nome", help="pedaço do nome do arquivo (loja, cidade, SINDxxxx)")
    b.add_argument("--situacao", choices=["vigente", "vencida", "futura", "sem_vigencia"])
    b.add_argument("--atrasadas", action="store_true",
                   help="só arquivos da pasta ATRASADOS do Robô Mediador (lojas com a data-base já passada)")
    b.add_argument("--varejo", action="store_true",
                   help="só CCTs do comércio varejista ou do comércio em geral; as outras saem numa lista à parte")
    b.add_argument("--trechos", type=int, default=3, help="trechos mostrados por CCT (padrão 3)")
    b.add_argument("--limite", type=int, default=30, help="máximo de CCTs mostradas (padrão 30)")
    b.add_argument("--novas", action="store_true", help="só CCTs ainda não analisadas, até o LimiteDiario do config.ini")

    l = comandos.add_parser("ler", help="mostra o texto de uma CCT")
    l.add_argument("id", help="id da CCT (mostrado pelo buscar) ou parte do nome do arquivo")
    l.add_argument("--paginas", help='ex.: "1-3" ou "6-8,12"')
    l.add_argument("--sumario", action="store_true", help="lista as cláusulas (título e página)")
    l.add_argument("--clausula", action="append", default=[], help="mostra só cláusulas com esse termo no título; pode repetir")

    m = comandos.add_parser("marcar", help="anota as CCTs do resultado como analisadas")
    m.add_argument("--resultado", default=os.path.join(AQUI, "saida", "resultado.json"))

    args = parser.parse_args()
    return {"extrair": extrair, "buscar": buscar, "ler": ler, "marcar": marcar}[args.comando](args)


if __name__ == "__main__":
    sys.exit(main())
