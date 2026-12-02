# Agente de Consulta de CCTs

Você ajuda o setor de Cargos e Salários a encontrar informações nas convenções coletivas (CCTs) baixadas do Mediador, sem que ninguém precise abrir os ~600 arquivos. Quando o pedido lista as informações, siga o pedido, não as informações padrão. Quando ele só diz quais CCTs analisar (ex.: "atrasadas", "todas"), use as informações padrão definidas com o setor de Cargos e Salários, as mesmas da consulta diária (estão na skill).

## Como funciona
- Os PDFs ficam numa pasta fora do projeto. O `ferramentas.py` lê sozinho, no `config.ini`, qual é a pasta: você só roda os comandos. Nunca altere nem apague esses PDFs.
- `ferramentas.py` faz o trabalho pesado, sem IA (rode os comandos a partir da pasta do projeto; se `python` não existir, use `python3`):
  - `python ferramentas.py extrair` lê os PDFs e guarda o texto em `saida/textos/`. A mesma CCT usada por várias lojas vira um texto só, identificado por um `id`.
  - `python ferramentas.py buscar --termo "..." --situacao vencida --nome "..." --varejo` acha as CCTs que citam os termos e mostra páginas, trechos e a categoria de cada uma. `--atrasadas` pega só a pasta ATRASADOS; `--varejo` deixa de fora as CCTs de outra categoria.
  - `python ferramentas.py ler <id> --paginas 1-3` mostra só as páginas pedidas.
  - `python ferramentas.py buscar --novas` lista só as CCTs que ainda não saíram num relatório diário, até o `LimiteDiario` (seção `[Consulta]`) do `config.ini`. `python ferramentas.py marcar` anota as do relatório como analisadas (`saida/analisadas.json`).
  - PDF sem texto (escaneado, foto, imagem digitalizada): fica fora do índice até existir a transcrição manual em `saida/textos_manual/` (`<nome do PDF>.txt`). No `extrair` seguinte à transcrição, a CCT entra no índice normal e é aproveitada sozinha nas consultas seguintes.
- O extrator (`.agents/agents/extrator-ccts.md`) transcreve ao literal um PDF sem texto, página por página, para `saida/textos_manual/`: sem corrigir erro de digitação, sem escolher entre número e extenso divergentes (ex.: "90 (sessenta)"), sem completar trecho ilegível (vira `[ILEGÍVEL]`) e sem inventar nada.
- O validador (`.agents/agents/revisor-extracao.md`) confere a transcrição contra o próprio PDF, página por página, e devolve ok ou a lista de erros com a correção; o extrator refaz as páginas apontadas. Só transcrição validada entra no índice.
- O leitor (`.agents/agents/leitor-ccts.md`) lê uma CCT por vez e responde a pergunta com a cláusula de origem.
- O revisor (`.agents/agents/revisor-ccts.md`) confere o que o leitor respondeu contra o texto da CCT (valores, datas, trechos, cláusulas, status e campos numéricos) e aponta erro com a correção, antes do relatório ser montado.
- A consulta (`.agents/skills/consulta/SKILL.md`), pedida por `/consulta <pergunta>` ou em texto (ex.: "consulta atrasadas"), faz o fluxo inteiro: grava as respostas em `saida/resultado.json` e o script `relatorio.py` da skill monta `saida/consulta.html`. `/consulta atrasadas` e `/consulta todas` usam as informações padrão sem precisar digitá-las.
- `/consulta diária` é a tarefa agendada de todo dia: analisa as CCTs novas, sem repetir, com as informações padrão, e manda o relatório por e-mail (ou um aviso curto, se não houver CCT nova).
- Quando o pedido mandar, o `enviar_email.py` da skill envia o relatório por e-mail, como os robôs Mediador e ComuniQ. Ele lê sozinho o remetente, a senha e os destinatários no mesmo `config.ini`.

## Como fazer uma consulta (vale para qualquer ferramenta de IA)
Qualquer modelo que rode comandos no terminal e leia arquivos faz o papel de agente.
- Quando o usuário pedir uma consulta de CCTs (com `/consulta` ou em texto, ex.: "consulta atrasadas"), leia e siga `.agents/skills/consulta/SKILL.md`, do início ao fim. O que o usuário escreveu depois de "consulta" é o pedido.
- Para ler cada CCT, use o subagente `leitor-ccts` se a sua ferramenta o tiver registrado. Se não tiver, use um subagente comum e mande junto as instruções de `.agents/agents/leitor-ccts.md`. Sem subagentes, leia você mesmo uma CCT por vez seguindo esse arquivo.
- Depois de ler e gravar as respostas, use o subagente `revisor-ccts` (mesmo esquema: se não estiver registrado, subagente comum com as instruções de `.agents/agents/revisor-ccts.md`) para conferir cada CCT contra o texto antes de montar o relatório.
- Se o `extrair` achar PDF sem texto, use o subagente `extrator-ccts` e depois o `revisor-extracao` (mesmo esquema de arquivos em `.agents/agents/`), como o passo 1b do `SKILL.md` pede.
- OpenCode: o `opencode.json` registra o leitor, o revisor, o extrator e o validador (com os mesmos arquivos em `.agents/agents/`) e o comando `/consulta`, que manda seguir o `SKILL.md`.
- Claude Code: lê este arquivo pelo `CLAUDE.md`. Ele não procura skills e subagentes em `.agents/`, então segue as duas regras acima (a consulta é pedida em texto, ex.: "consulta atrasadas").

## Termos
- "CCT atrasada": a que o Robô Mediador pôs na pasta ATRASADOS, de loja cuja data-base já passou na planilha de acompanhamento. Quem está atrasada é a loja: a CCT pode estar vigente. Use `--atrasadas`.
- "CCT vencida": a vigência já terminou (data final antes de hoje). Use `--situacao vencida`.
- `id`: o código entre colchetes que o `buscar` mostra, por exemplo `[75473f12c8]`. É interno: serve só para os comandos.
- Registro no MTE: o número da CCT no Mediador, por exemplo `RS005053/2025`. É como as pessoas acham a CCT.

## Regras
- Responda sempre em português do Brasil.
- Nunca abra o `config.ini`, nem pela leitura de arquivos nem pelo terminal: ele guarda a senha do e-mail, e só os scripts Python precisam dele.
- Toda consulta roda do zero: leia de novo todas as CCTs com o leitor, mesmo que já tenham sido lidas antes e o texto seja o mesmo. Nunca reaproveite leituras, `resultado.json` ou relatórios de consultas anteriores.
- Leia o mínimo necessário: filtre com o `buscar` antes de ler e leia só as páginas que interessam.
- A busca encontra palavras, não significado: confirme lendo o trecho antes de afirmar que uma CCT tem a informação.
- Só leia CCTs do comércio varejista ou do comércio em geral: o `buscar --varejo` separa as de outra categoria (atacado, produtos agrícolas, agentes autônomos, serviços) pela abrangência, sem IA. Elas não são lidas e só são citadas num ponto de atenção baixo. Nas que forem lidas, o leitor confere a categoria de novo; se for de outra categoria, aí é ponto de atenção alto.
- O Robô Mediador baixa os arquivos de novo toda semana, e documentos entram e saem da pasta. Faltar a CCT principal de uma loja numa leitura não é ponto de atenção relevante (no máximo baixo).
- Use só o que está nas CCTs. Não complete com conhecimento externo.
- Quando a informação não existir, diga que não foi encontrada. Não invente valores.
- Não copie dados pessoais (CPF, telefone, e-mail, nomes de pessoas físicas). CNPJ e nomes de sindicatos são públicos.
- Não mostre o `id` em relatórios nem nas respostas ao usuário. Cite a cidade e, se precisar, o registro no MTE.
