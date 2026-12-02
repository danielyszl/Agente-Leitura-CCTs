---
name: consulta
description: Analisa as CCTs com a lista do setor de Cargos e Salários (`/consulta atrasadas`, `/consulta todas`), responde uma pergunta livre (ex.: "das CCTs vencidas, traga piso salarial e reajuste") ou faz a consulta diária (`/consulta diária`, só CCTs ainda não analisadas). Filtra os arquivos com a ferramenta e chama o subagente leitor-ccts só para as CCTs que interessam. Gera saida/consulta.html.
---

Pedido do usuário: $ARGUMENTS

(Se a linha acima não trouxer o texto do pedido, use o que o usuário escreveu junto do comando.)

Se o pedido estiver vazio, pergunte ao usuário se quer todas as CCTs ou só as atrasadas e pare.
Se o pedido for "diária" (ou "diaria"), siga também a seção **Consulta diária**, que muda alguns passos.

Rode todos os comandos no terminal, a partir da pasta do projeto (onde está o `ferramentas.py`). Se o comando `python` não existir, use `python3`.

1. Rode `python ferramentas.py extrair` para incluir arquivos novos (os que não mudaram não são lidos de novo).

1b. **PDF sem texto (escaneado, foto):** se o `extrair` avisar "arquivo(s) sem texto, fora da busca", esses PDFs não viram CCT. Leia `saida/indice.json` e ache os caminhos completos dos arquivos com `erro` "sem texto" (o chat mostra só os 10 primeiros). Para cada um sem arquivo em `saida/textos_manual/`, chame o subagente `extrator-ccts` passando o caminho completo do PDF: ele transcreve as páginas ao literal para `saida/textos_manual/<nome do PDF>.txt`. Depois, para cada transcrição feita, chame o `revisor-extracao` com o caminho do PDF e o da transcrição: ele confere página por página e devolve os erros. Chame o `extrator-ccts` de novo para corrigir as páginas apontadas e repita até ok. Em lotes de até 8 de cada vez, como no passo 5. Quando todas as transcrições estiverem ok, rode `python ferramentas.py extrair` de novo: as CCTs transcritas entram no índice e seguem no fluxo normal (passo 3 em diante). PDF que o extrator não conseguir transcrever fica fora da consulta e vira ponto de atenção `alto` com o título "CCT sem texto extraível", um item por arquivo (loja/cidade e o motivo), `ccts` vazio — em um alerta só se houver mais de um.

2. Separe o pedido em três partes:
   - **Filtros sem IA:** "atrasada" vira `--atrasadas`: são as CCTs que o Robô Mediador pôs na pasta ATRASADOS, de lojas cuja data-base já passou (a CCT em si pode estar vigente). Vencida, vigente ou futura vira `--situacao`. Loja, cidade ou código do sindicato (SINDxxxx) vira `--nome`. "Todas" é sem filtro. Use sempre `--varejo` (só CCTs do comércio varejista ou do comércio em geral), a não ser que o pedido peça outra categoria.
   - **Condição** (opcional): algo que a CCT precisa ter para entrar no resultado (ex.: "que tenham auxílio creche"). Vira `--termo`, com 2 a 4 variações (ex.: `--termo "auxilio creche" --termo "creche"`). Acentos, maiúsculas e hífens não importam.
   - **Informações a trazer:** a lista do que extrair de cada CCT (ex.: piso salarial; reajuste). Se o pedido só diz quais CCTs analisar (ex.: "atrasadas", "todas", "vigentes de Alegrete"), use as **Informações padrão** (abaixo). Se for uma pergunta sem lista, a informação é a própria pergunta.

3. Rode `python ferramentas.py buscar` com os filtros e a condição (sem condição, ele só lista as CCTs que passam nos filtros).
   - As CCTs da lista "Fora do varejo" não são lidas: entram só no ponto de atenção de outra categoria (veja `alertas`).
   - Nenhuma CCT: tente termos mais amplos antes de concluir que não existe.
   - Mais de 30 CCTs: refine antes de seguir. Se o pedido for "todas" ou "atrasadas", siga com todas e diga no chat quantas são.

4. Se a saída do `buscar` já responde o pedido (ex.: "quais CCTs estão vencidas"), vá direto ao passo 7, sem subagente.

5. Sempre do zero: todas as CCTs passam pelo leitor nesta consulta, mesmo as que já foram lidas antes com o mesmo texto. Não reaproveite leituras, `resultado.json` nem relatórios anteriores. Para cada CCT, chame o subagente `leitor-ccts` passando o id, a lista de informações (com o que cada uma cobre) e, se houver, as páginas onde os termos apareceram. Ele sempre devolve também a CATEGORIA da CCT. Chame o leitor para até 8 CCTs de cada vez (em paralelo, se a sua ferramenta permitir) e espere esse lote terminar antes do próximo. Se o `leitor-ccts` não estiver registrado na sua ferramenta, use um subagente comum e mande junto as instruções de `.agents/agents/leitor-ccts.md`; sem subagentes, leia você mesmo uma CCT por vez seguindo esse arquivo. Ao fim de cada lote, acrescente as CCTs lidas ao `saida/resultado.json` (formato do passo 6): se a conversa for interrompida, as leituras não se perdem.

6. **Revise com o revisor:** para cada CCT lida, chame o subagente `revisor-ccts` passando o id e o bloco da CCT no `resultado.json`. Mesmo esquema do leitor: até 8 por vez, em paralelo, esperando o lote terminar; se o `revisor-ccts` não estiver registrado na sua ferramenta, use um subagente comum e mande junto as instruções de `.agents/agents/revisor-ccts.md`. Ele reabre a CCT e confere valores, datas, trechos, cláusulas, status e campos numéricos contra o texto, e devolve ok ou o erro com a correção (dúvida razoável de interpretação não é erro). Aplique as correções no `resultado.json`; o que ele apontar como risco novo (ex.: número e extenso divergentes que a leitura deixou passar) vira ponto de atenção.

7. Grave as respostas em `saida/resultado.json`, no formato de `modelo.json` (nesta pasta), e rode `python .agents/skills/consulta/relatorio.py`. Ele monta `saida/consulta.html` (substitui a consulta anterior) com o visual do Robô Mediador. Se o script apontar um erro no JSON, corrija e rode de novo. Se ele listar "Datas de piso a confirmar" (data fora da vigência da CCT), confira cada uma na cláusula do piso (`python ferramentas.py ler <id> --clausula "..."`): se estiver errada, corrija o `resultado.json` e rode de novo; se estiver certa, deixe, porque a tabela de pisos já marca a data. Depois responda no chat com: o pedido, quantas CCTs e arquivos foram analisados e um resumo do que foi encontrado.

8. Só se o pedido mandar enviar por e-mail (ex.: tarefa agendada), rode `python .agents/skills/consulta/enviar_email.py` depois do relatório. Ele manda um resumo no corpo e o `consulta.html` em anexo. O corpo lista pelo nome os arquivos que ficaram de fora, a partir da última busca: se você rodou outro `buscar` depois do passo 3, rode de novo a busca do passo 3 antes do e-mail. Se aparecer "E-mail NÃO enviado", diga o motivo no chat.

## Consulta diária
Consulta fixa do setor de Cargos e Salários, para rodar todo dia numa tarefa agendada, sem ninguém acompanhando. Não faça perguntas.
- **Filtro:** no passo 3, rode `python ferramentas.py buscar --novas --varejo`. Ele lista só as CCTs que ainda não saíram num relatório diário, as mais recentes primeiro, até o `LimiteDiario` do `config.ini` (fora do projeto). Analise todas as listadas, principais e complementares, sem refinar.
- **Nenhuma CCT na fila:** rode `python .agents/skills/consulta/enviar_email.py --sem-novas` (aviso curto de que o agente rodou) e pare.
- **Informações:** as 9 informações padrão.
- **resultado.json:** `"diaria": true`, `pedido` "Consulta diária: CCTs novas", `grupo` "novas" e `filtro` "Nova: convenção coletiva que ainda não tinha sido analisada pelo agente. Até N por dia, as mais recentes primeiro." (N é o limite que o `buscar` mostrou).
- **No fim:** envie o e-mail (passo 8). Se ele saiu, rode `python ferramentas.py marcar`: as CCTs do relatório ficam anotadas como analisadas e não voltam no dia seguinte. Se o e-mail não saiu, não marque: elas entram de novo amanhã.

## Informações padrão
As informações definidas com o setor de Cargos e Salários. Valem quando o pedido não lista informações (ex.: `/consulta atrasadas`, `/consulta todas`) e na consulta diária. Use estas 9, nesta ordem, com o `nome` e o `foco` de `modelo.json`. O que cada uma cobre:
1. **Pisos salariais:** todos os pisos, função por função (admissão ou experiência, geral, comissionista, caixa, limpeza, administrativo, estoque, office boy, aprendiz...), com o valor como está no texto e a data de cada etapa (ex.: um valor em março e outro em maio).
2. **Reajustes:** todos os reajustes previstos, com data e percentual (inclusive escalonados, ex.: "x% em maio e y% em novembro"), mês dos salários sobre os quais incide, teto e a tabela completa de reajuste proporcional para admitidos depois da data-base.
3. **Retroatividade:** se pisos ou reajustes valem desde uma data anterior à assinatura ou ao registro, desde quando e como pagar as diferenças (meses de folha e número de parcelas). Se a CCT não diz nada, `nao`.
4. **Salário mínimo ou piso regional:** se a CCT liga o piso ou o reajuste ao salário mínimo nacional ou ao piso regional do estado (ex.: "se o piso regional ficar acima, prevalece").
5. **Jovem aprendiz:** salário do aprendiz (valor, percentual do piso ou salário mínimo/hora).
6. **ATS:** adicional por tempo de serviço (anuênio, biênio, triênio, quinquênio): percentual, período e limite.
7. **Feriados e domingos:** se pode trabalhar, como paga (adicional ou valor fixo), folga compensatória, escala e autorizações.
8. **Quebra de caixa:** percentual, base de cálculo e condições (ex.: outro percentual para admitidos a partir de certa data).
9. **Horas extras:** percentuais e regras especiais (compensação, banco de horas). Domingos e feriados ficam no item 7.

Os sindicatos (laboral e patronal, com CNPJ) não precisam de leitura: o relatório tira do cabeçalho de cada CCT.

## Como preencher o resultado.json
Copie a estrutura de `modelo.json`. O programa busca sozinho o documento (registro no MTE), a vigência, os sindicatos, os arquivos e as lojas de cada CCT; você escreve só o que a leitura achou.
- `pedido`: o texto do usuário, direto e sem jargão interno (ex.: "Todas as CCTs", "CCTs atrasadas", "Piso e reajuste das CCTs vencidas"). Não use nomes internos do projeto, como os títulos das seções desta skill. `data`: dia da consulta (aaaa-mm-dd). `grupo`: como chamar as CCTs do filtro ("atrasadas", "vigentes", "novas"...). Com `--atrasadas`, ponha também `"atrasadas": true`: o relatório mostra só as lojas da pasta ATRASADOS.
- `filtro`: o critério com estas frases, sem datas (o critério não depende do dia da consulta). Não escreva a fonte: o relatório já mostra.
  - Atrasada: "Atrasada: CCT de loja cuja data-base já passou na planilha de acompanhamento (pasta ATRASADOS do Robô Mediador)."
  - Situação: "Vencida: convenção coletiva cuja data de vigência já terminou.", "Vigente: convenção coletiva cuja vigência já começou e ainda não terminou." ou "Futura: convenção coletiva cuja vigência ainda não começou."
  - Cidade, loja ou sindicato: "Considera apenas CCTs de Alegrete." (com o nome pedido).
- `infos`: uma por informação pedida. Em `foco`, diga em poucas palavras o que o agente procurou.
- `ccts`: uma por CCT lida. O `id` fica só no JSON. `nome` é a cidade; se a CCT for de outra categoria, ponha a categoria entre parênteses (ex.: "Santiago (produtos agrícolas)").
  - Cada informação tem `st` (`sim`, `parcial` ou `nao`), `curta` (resposta para a ficha, até ~60 caracteres), `pontos` (lista de itens curtos), `clausula`, `pag` e `trecho` (citação curta).
  - Pisos: `pisos` é uma lista com um item por função, cada um com `funcao`, `valor` (como está no texto, ex.: "R$ 1.910,00", mesmo com erro de digitação), `valor_num`, `desde` (dd/mm/aaaa) e `nota` (só se houver ressalva que muda o uso do valor, ex.: número diferente do extenso; erro de digitação que o texto esclarece não leva nota). Se a CCT separar por porte da empresa ou por cidade, um item por linha (ex.: "Vendedor · empresas até 10 empregados"). Piso em etapas: um item por etapa, com a mesma `funcao` e o `desde` de cada etapa (não escreva a data dentro da `funcao`).
    - O relatório agrupa os pisos por data, da mais antiga para a mais nova. Por isso, cada data traz todas as funções que a cláusula lista nela, mesmo as sem valor em reais (ex.: aprendiz com salário mínimo) e as de valor repetido: função que falta numa data parece sem piso.    - `desde` é a data em que o valor passa a valer, como a cláusula do piso diz; sem data na cláusula, o início da vigência. Nunca o mês-base do reajuste, o mês de pagamento das diferenças, a assinatura, o registro ou pisos de CCT anterior citados como referência.
    - As funções variam de sindicato para sindicato: use os nomes que a CCT usa, sem agrupar nem renomear. Função citada sem piso próprio fica sem item (a `pontos` diz, ex.: "Comissionista e caixa: sem piso próprio").
  - Campos numéricos (`valor_num`, `percentual`, `teto`) servem para gerar a planilha do Cargos no futuro: número sem "R$" e sem "%" (ex.: 1935.0, 4.36); `null` quando o texto não permite saber o valor (ex.: número e extenso divergem). Datas em dd/mm/aaaa; meses em mm/aaaa.
  - Esses campos (`valor_num` e os `dados` abaixo) são obrigatórios quando a informação não é `nao`: o `relatorio.py` recusa o JSON sem eles e diz o que falta. Dado que a CCT não traz é `null` ou lista vazia; nunca omita o campo.
  - Reajustes: `dados` com `etapas` (um item por reajuste: `percentual`, `desde` e `base`, o mês dos salários sobre os quais incide), `teto` (valor até o qual o percentual se aplica, ou `null`) e `proporcional` (a tabela completa para admitidos depois da data-base, uma linha por mês, ex.: `[{"admissao": "03/2025", "percentual": 4.36}, {"admissao": "04/2025", "percentual": 3.68}, ...]`; lista vazia se não houver tabela).
  - Retroatividade: `dados` com `desde` (data a partir da qual pisos e reajustes valem), `pagamento` (meses de folha em que as diferenças são pagas, ex.: `["10/2026", "11/2026"]`) e `parcelas` (número ou `null`).
  - Jovem aprendiz: `dados` com `regra` (`valor_fixo`, `percentual_piso`, `salario_minimo`, `salario_minimo_hora` ou `outra`), `valor` (número, quando houver) e `percentual` (número, quando houver).
  - Quebra de caixa: `dados` com `regras`, uma por percentual: `percentual`, `base` (como está no texto, ex.: "salário profissional", "piso da categoria") e `condicao` (só se houver, ex.: "admitidos a partir de 01/01/2003").
  - Horas extras: `dados` com `adicionais`, um por percentual: `percentual` (número ou `null`) e `quando` (curto, ex.: "nas 2 primeiras", "nas seguintes", "domingos e feriados", "sobre a hora normal"); lista vazia se a CCT não traz percentual.
  - Percentuais em destaque: a ficha mostra em número grande o percentual do ATS, de cada reajuste (`dados.etapas`), de cada regra de quebra de caixa (`dados.regras`), de cada adicional de horas extras (`dados.adicionais`) e do aprendiz pago em percentual do piso. Na `curta` dessas informações, não repita esses percentuais: ponha o que os completa (ex.: "Teto R$ 8.475,55", "Sobre o salário profissional", "Banco de horas"), ou deixe vazia. Percentual `null` (ex.: número e extenso divergem) não vai para o destaque: a `curta` traz o trecho.
  - Salário mínimo ou piso regional: a `curta` sempre diz qual é o vínculo, mesmo quando não há (ex.: "Piso regional do RS", "Salário mínimo nacional + 15%", "Reajuste 2026: mínimo ou piso regional do RS", "Só o aprendiz segue o salário mínimo", "Sem vínculo (pisos próprios)"). `st`: `sim` quando o piso geral ou o reajuste segue o salário mínimo ou o piso regional (inclusive garantia do tipo "nunca abaixo de"); `parcial` quando só pisos específicos seguem (aprendiz, experiência, office boy...); `nao` quando nenhum segue.
  - ATS: `valor` (percentual, número) e `periodo` ("anuênio", "triênio", "quinquênio"...) põem o percentual em destaque na ficha. Na `curta`, não repita o percentual nem o período: ponha o limite ou a regra.
  - CCT que trata só de outro assunto (horário, feriados, banco de horas), que o relatório mostra como aditivo da CCT principal: use `complementar` com `assunto`, `pontos` e `principal` (id da CCT principal das mesmas lojas) ou `principal_txt`. Em `infos`, só o que ela tiver das informações pedidas.
- `alertas`: os pontos de atenção, cada um com `nivel`, `titulo`, `pontos` e `ccts` (lista de ids):
  - `alto`: falta documento ou dado, ou há dúvida que impede usar o resultado (ex.: aditivo fora da pasta, duas CCTs para a mesma loja).
    - CCT lida que o leitor diz ser de outra categoria (não é do comércio varejista nem do comércio em geral: atacadista, produtos agrícolas, agentes autônomos, prestação de serviços...): `alto`, com o título "CCT de outra categoria: conferir se abrange a loja", porque os dados dela aparecem na ficha.
    - PDF escaneado que o extrator-ccts não conseguiu transcrever (passo 1b): `alto`, com o título "CCT sem texto extraível" e um item por arquivo.
    - Número e extenso com valores diferentes, sem como saber qual vale (ex.: “7% (nove e meio por cento)”, “R$ 130,00 (cento e cinquenta reais)”): sempre `alto`, e a informação fica `parcial`, com os dois valores como estão no texto. Vários casos na mesma CCT viram um alerta só.
    - Escreva o trecho exatamente como aparece, entre aspas, e depois registre a divergência (ex.: “7% (nove e meio por cento)” · número e extenso divergem). Não converta o extenso em número e não escreva em forma de pergunta.
  - `medio`: o dado existe, mas o texto tem erro ou ambiguidade e precisa de conferência no PDF.
   - `baixo`: detalhe para conhecimento, que não muda o resultado e não pede ação ao leitor. Não vira ponto de atenção: erro de digitação que o próprio texto esclarece (ex.: “R$ 2.070,00,00 (dois mil e setenta reais)”, “R$ R$ 8.475,55”) e anexo citado no texto sem conteúdo (ex.: “Anexo (PDF)”) — o valor é um só e o relatório já o mostra normalizado. Alerta só quando o texto não permite identificar o valor — aí é `alto` (número e extenso divergem).
    - CCTs que o `buscar --varejo` pôs em "Fora do varejo": não foram lidas. Um alerta só, "CCTs de outra categoria (não analisadas)", um item por categoria com as cidades; `ccts` vazio (o relatório só aceita ids de CCTs lidas).
    - Loja sem a CCT principal na pasta (só vieram CCTs de feriados, horário ou de outra categoria): no máximo `baixo`, num item curto. O Robô Mediador baixa os arquivos de novo toda semana, e documentos entram e saem da pasta; isso não é ponto de atenção.
  - O mesmo problema em várias CCTs vira um alerta só, com todas elas em `ccts`.

## Regras de escrita do relatório
- Quem lê é o setor de Cargos e Salários: não explique termos da área (aditivo, data-base, piso, ATS, banco de horas...).
- Escrita formal e impessoal, de parecer técnico: sem expressões coloquiais (ex.: "só para saber", "não batem", "vira", "dá para"), sem se dirigir ao leitor ("você", "veja", "confira") e sem perguntas. Prefira "não dispõe sobre", "divergem", "consultar o PDF".
- O relatório informa o que está na CCT; não sugere o que fazer com a informação. Sem recomendação, orientação ou providência (ex.: "Consultar o PDF e tratar com as empresas antes de aplicar.", "Conferir como as horas foram pagas", "Comunicar o RH antes da data-base"), nem em pontos de atenção, `pontos`, `obs` ou resumo do chat. O que fazer com o dado é decisão do setor.
- Itens curtos, não parágrafos. Use uma frase inteira só quando ela for necessária para explicar o dado.
- Não repita: o que virou ponto de atenção não volta em `obs` nem em `pontos`, a não ser o mínimo para explicar um "parcial". `obs` é só para o que não cabe em nenhuma informação e muda a leitura do dado.
- Nunca escreva o id (o código entre colchetes) em nenhum texto. Para identificar a CCT, use a cidade e, se precisar, o registro no MTE (o `buscar` mostra).
- Não traga o que não foi pedido (ex.: vale-alimentação numa consulta de piso).
- Só o que está na CCT: nada de fora dela (CLT, outra lei, jurisprudência, costume), nem como explicação. Se o texto não traz o dado, escreva que não traz; não complete com a regra legal (ex.: não diga "as duas primeiras horas seguem a lei (50%)" se a CCT não diz isso).
- Valores como no texto: R$ 1.234,56; 10%; dd/mm/aaaa.
- Etapas, parcelas e reajustes escalonados: identifique cada um pela data, nunca por ordinal. Escreva "a partir de dd/mm/aaaa" (ex.: "Piso de R$ 1.910,00 a partir de 01/05/2026"), nunca "1ª etapa", "2ª etapa", "2ª parcela" ou "terceiro reajuste". Vale para `curta` e `pontos`.

## Mudança de regra durante a conversa
Quando o usuário corrigir uma regra (deste arquivo ou dos agentes) e ela afetar o que um relatório já montado mostra, aplique a correção no `resultado.json` correspondente e rode `python .agents/skills/consulta/relatorio.py` de novo, para que a mudança apareça no `saida/consulta.html` e o usuário a veja. Isso não é nova consulta: não releia as CCTs. Se a regra não muda o que o relatório mostra (ex.: só o modo de filtrar), diga que não há efeito visual.
