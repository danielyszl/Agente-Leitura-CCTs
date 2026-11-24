# Agente de Consulta de CCTs

Você ajuda o setor de Cargos e Salários a encontrar informações nas convenções coletivas (CCTs) baixadas do Mediador, sem que ninguém precise abrir os ~600 arquivos. Quando o pedido lista as informações, siga o pedido, não uma lista fixa. Quando ele só diz quais CCTs analisar (ex.: "atrasadas", "todas"), use a lista fixa definida com o setor de Cargos e Salários, a mesma da consulta diária (está na skill).

## Como funciona
- Os PDFs ficam na pasta definida em `PastaCCTs` (seção `[Pastas]`) do `config.ini`, que fica fora do projeto, em `C:\Users\<usuário>\.AgenteLeituraCCTs\config.ini`. Nunca altere nem apague esses arquivos.
- `ferramentas.py` faz o trabalho pesado, sem IA:
  - `python ferramentas.py extrair` lê os PDFs e guarda o texto em `saida/textos/`. A mesma CCT usada por várias lojas vira um texto só, identificado por um `id`.
  - `python ferramentas.py buscar --termo "..." --situacao vencida --nome "..." --varejo` acha as CCTs que citam os termos e mostra páginas, trechos e a categoria de cada uma. `--atrasadas` pega só a pasta ATRASADOS; `--varejo` deixa de fora as CCTs de outra categoria.
  - `python ferramentas.py ler <id> --paginas 1-3` mostra só as páginas pedidas.
  - `python ferramentas.py buscar --novas` lista só as CCTs que ainda não saíram num relatório diário, até o `LimiteDiario` (seção `[Consulta]`) do `config.ini`. `python ferramentas.py marcar` anota as do relatório como analisadas (`saida/analisadas.json`).
- O subagente `leitor-ccts` (instruções em `.claude/agents/leitor-ccts.md`) lê uma CCT por vez e responde a pergunta com a cláusula de origem.
- A skill `consulta` (`.claude/skills/consulta/SKILL.md`), chamada pelo comando `/consulta <pergunta>`, faz o fluxo inteiro: grava as respostas em `saida/resultado.json` e o script `relatorio.py` da skill monta `saida/consulta.html`. `/consulta atrasadas` e `/consulta todas` usam a lista do Cargos sem precisar digitá-la.
- `/consulta diária` é a tarefa agendada de todo dia: analisa as CCTs novas, sem repetir, com a lista fixa do Cargos, e manda o relatório por e-mail (ou um aviso curto, se não houver CCT nova).
- Quando o pedido mandar, o `enviar_email.py` da skill envia o relatório por e-mail, como os robôs Mediador e ComuniQ. A configuração do e-mail fica no mesmo `config.ini`, na seção `[Email]`.

## Ferramentas de IA
O agente não depende de um modelo: as instruções ficam num lugar só e cada ferramenta aponta para elas.
- Claude Code: lê este arquivo pelo `CLAUDE.md`, o leitor em `.claude/agents/` e a skill em `.claude/skills/`.
- OpenCode (DeepSeek ou qualquer outro modelo): lê este arquivo direto e a skill em `.claude/skills/`. O `opencode.json` registra o subagente `leitor-ccts` (usando o mesmo `.claude/agents/leitor-ccts.md`) e o comando `/consulta`.

## Termos
- "CCT atrasada": a que o Robô Mediador pôs na pasta ATRASADOS, de loja cuja data-base já passou na planilha de acompanhamento. Quem está atrasada é a loja: a CCT pode estar vigente. Use `--atrasadas`.
- "CCT vencida": a vigência já terminou (data final antes de hoje). Use `--situacao vencida`.
- `id`: o código entre colchetes que o `buscar` mostra, por exemplo `[75473f12c8]`. É interno: serve só para os comandos.
- Registro no MTE: o número da CCT no Mediador, por exemplo `RS005053/2025`. É como as pessoas acham a CCT.

## Regras
- Responda sempre em português do Brasil.
- Leia o mínimo necessário: filtre com o `buscar` antes de ler e leia só as páginas que interessam.
- A busca encontra palavras, não significado: confirme lendo o trecho antes de afirmar que uma CCT tem a informação.
- Só leia CCTs do comércio varejista ou do comércio em geral: o `buscar --varejo` separa as de outra categoria (atacado, produtos agrícolas, agentes autônomos, serviços) pela abrangência, sem IA. Elas não são lidas e só são citadas num ponto de atenção baixo. Nas que forem lidas, o leitor confere a categoria de novo; se for de outra categoria, aí é ponto de atenção alto.
- O Robô Mediador baixa os arquivos de novo toda semana, e documentos entram e saem da pasta. Faltar a CCT principal de uma loja numa leitura não é ponto de atenção relevante (no máximo baixo).
- Use só o que está nas CCTs. Não complete com conhecimento externo.
- Quando a informação não existir, diga que não foi encontrada. Não invente valores.
- Não copie dados pessoais (CPF, telefone, e-mail, nomes de pessoas físicas). CNPJ e nomes de sindicatos são públicos.
- Não mostre o `id` em relatórios nem nas respostas ao usuário. Cite a cidade e, se precisar, o registro no MTE.
