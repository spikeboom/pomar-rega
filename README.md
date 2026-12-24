# Pomar · projeto master do quintal

Aplicação local em português: HTML, CSS, JavaScript, Python 3 e SQLite (SQL de verdade, persistido em arquivo). Não precisa de npm, pip, cadastro ou internet. O Python faz a ponte entre a página e o banco; abrir apenas o HTML não inicia a aplicação.

O funcionamento do calendário do aspersor está em um único diagrama:
[PNG](docs/algoritmo-rega.png) e [fonte PlantUML](docs/algoritmo-rega.puml).
Ele distingue execução das paradas, dose atendida e saldo que segue para o próximo
dia, com um exemplo histórico do abacateiro calculado em 10/11/2026. No modo
alternativo, o roteiro prioriza completar a dose da árvore no mesmo dia. Uma
rega parcial continua como pendência e uma dose concluída inicia um novo ciclo.

## Exemplo reproduzível de um período sem chuva

A [demonstração no portfólio](https://robertocruz.tech/#pomar) usa um quintal fictício
de 9,5 × 7,5 m com oito plantas. Para gerar os dados da demonstração em JSON, execute

```sh
python3 exemplo_seca.py > /tmp/pomar-exemplo.json
```

O script usa os perfis iniciais de `schema.sql` em memória e o planejador
`build_limited` com até quatro paradas por dia, sem agrupar dias. O mapa particular,
o banco de uso diário e os backups ficam fora desse cálculo.

A última chuva repõe todos os ciclos. A primeira rega ocorre quatro dias depois.
Cada cenário mantém o mesmo raio (1 m, 1,43 m ou 2 m) e vazão hipotética de
10 L/min durante os três dias simulados. As projeções do quinto e do sexto dia
pressupõem que as regas sugeridas nos dias anteriores aconteceram. Cada elemento
de `balances` corresponde à árvore de mesmo índice em `trees`. O campo `due` indica
se a dose venceu, `need` indica o saldo antes da rega e `credit` é o volume que o
modelo abate desse saldo, em litros. O volume total que sai do aspersor pode ser
maior que a soma dos créditos. As doses são hipóteses do projeto.

## Modo alternativo: limite de pontos por dia

O seletor **Modo** no Calendário do aspersor permite alternar entre o modelo original
de cobertura uniforme e **Alternativo · pontos variáveis**. A escolha fica salva
no navegador. Mapas, metas e registros reais são compartilhados; consultar ou trocar
de modo não confirma nenhuma rega. O modelo original e suas regras foram preservados.

**Teto padrão** guarda o máximo diário do projeto (1 a 50). Em **Limite desta data**,
digite um valor e clique em **Aplicar** para ajustar somente o dia selecionado.
**Voltar ao automático** recupera o teto padrão. Cada parada já confirmada ocupa
uma vaga. A projeção usa o roteiro de cada data para calcular o saldo da seguinte.
Se ontem foi marcado como **Não reguei** ou teve rega registrada, e ainda
sobram pendências de ontem no roteiro de hoje, aparece um botão para aumentar
o teto de hoje em até duas paradas. Aceitar a oferta salva um ajuste só para hoje.

A partir da ativação, o modo alternativo compara roteiros até o teto do dia.
Entre os roteiros avaliados que completam o maior número de doses, escolhe a menor
quantidade de paradas que conserva pelo menos 95% do melhor volume útil desse grupo.
Pode sugerir zero. O centro fica fora dos símbolos das árvores e guarda uma margem
de 50 cm de bordas e estruturas. As paradas ficam a pelo menos 70 cm entre si,
incluindo as confirmadas. Cada nova parada deve durar pelo menos dois minutos
e acrescentar à demanda vencida pelo menos 25% da água que aplica, descontando a
sobreposição com as demais. Essas margens são critérios práticos do roteiro.
A data de ativação fica em `route_policy.variable_stops_from`. O SQLite guarda
o teto do projeto em `route_preferences` e as exceções em
`route_day_limits`. O backup inclui ambos.

Desde a data salva em `route_policy.group_stops_from`, o modo alternativo compara
o roteiro de cada dia com a projeção do dia seguinte, inclusive com o teto manual
de cada data. Quando a mesma posição aparece nos dois, testa reunir os minutos
em uma visita hoje ou amanhã. A comparação inclui todas as árvores alcançadas,
o crédito útil individual nos dois dias e as doses que precisam ser concluídas
até cada dia. O solo e o aproveitamento de cada parada são verificados novamente.
O roteiro informa a posição e a data escolhida. Quando chega o dia da visita,
o roteiro é recalculado com as confirmações e os demais registros feitos até então.
Se a posição que foi adiada para hoje continuar no roteiro, o agrupamento
mantém a visita para hoje. O resumo mostra o tempo total do aspersor em horas
e minutos. O total previsto soma as paradas confirmadas e as pendentes.

**Raio (cm)** fica disponível nos dois modos. Digite a distância do aspersor até a
borda molhada (10 a 2000 cm) e pressione Enter ou saia do campo: o valor é salvo no
mapa do projeto (`irrigation.radius`, em metros) e o roteiro é recalculado. O valor
inicial é **143 cm**. Mapa, simulação e calendário usam o mesmo raio; as regas já
confirmadas preservam o raio original. A vazão permanece igual: mudar o raio altera
a área molhada e a quantidade aplicada por metro quadrado, além dos pontos e tempos.

**Vazão (L/min)**, ao lado do raio, também fica disponível nos dois modos. Aceita
0,01 a 200 L/min, salva ao pressionar Enter ou sair do campo e recalcula o roteiro.
É a vazão informada para o aspersor: pode ser uma medição na saída ou uma estimativa.
O valor é compartilhado com o simulador (`map.irrigation.flow`), permanece salvo
entre acessos e não altera os perfis das paradas já confirmadas. O campo mostra
duas casas decimais, preservando a precisão salva até uma alteração explícita.
A calibração do calendário manual é independente. A medição original de 10 L em
53 s foi feita **na torneira**, e não comprova a vazão na ponta dos 30 m de mangueira.
O valor existente é preservado até o usuário informar outro; nenhuma perda é
aplicada automaticamente. Projeções usam a vazão atual.

### Corrigir os parâmetros das paradas já confirmadas

Em **Calendário do aspersor**, selecione Hoje ou uma data passada, ajuste e salve o
raio e a vazão no topo e abra **Corrigir raio e vazão deste dia**. O painel mostra
os novos valores, o número de paradas e o total de litros antes/depois. **Aplicar**
atualiza somente as paradas confirmadas daquela data; conserva IDs, posições,
minutos e quantidade de paradas. Não adiciona regas, não muda outros dias e não
altera a calibração do calendário manual. Salvar os campos do topo, sozinho,
continua preservando os perfis já registrados.

O saldo, a cobertura e as projeções são reconstruídos usando os registros
corrigidos. Assim, tanto simular amanhã quanto abrir o dia seguinte de fato usam
o raio e a vazão corrigidos para a rega anterior. Os cards exibem os valores usados
e o volume estimado. Corrigir é diferente de confirmar uma nova aplicação.

**Desfazer última correção** restaura exatamente os registros anteriores, sem
alterar os campos do topo. Várias correções podem ser desfeitas da mais recente
para a mais antiga em cada data. Confirmações posteriores são preservadas, e uma
confirmação excluída não é recriada. Uma alteração conflitante interrompe o desfazer
inteiro. O histórico de correções é persistido em `sprinkler_corrections`, junto do
banco e do backup SQL, com os conteúdos antes/depois e a data do desfazer. A criação
da tabela é automática em bancos existentes, sem modificar os registros de rega.
Roteiros calculados antes de uma alteração precisam ser recalculados.

O modo alternativo (`limited_planner.py`, algoritmo `plant-v7-paired-stops`) acompanha
um saldo por árvore limitado a uma dose. Uma nova rega entra no roteiro quando o
saldo acumula a dose cadastrada. A busca favorece completar a dose no mesmo dia,
contando a água já aplicada, e dá mais peso às pendências antigas. Um saldo de até
3% da dose é tolerado para iniciar o próximo ciclo. Uma pendência maior continua
elegível nos próximos dias se o limite de paradas ou a capacidade local do solo
impedir a reposição. Chuva medida e água recebida de paradas para vizinhas podem
adiar a próxima rega. Cada árvore tem dose e intervalo editáveis.

A data de ativação dessa regra fica em `route_policy.complete_dose_from`. Os dias
anteriores são reconstruídos com o cálculo anterior (limiar inicial de 90%). Regas
confirmadas entram imediatamente no saldo. “Choveu” repõe todos os ciclos.
Chuva medida usa sua quantidade efetiva.

As paradas confirmadas permanecem em **Ordem das paradas** e no mapa, marcadas
como realizadas (✓), com os minutos e o raio usados e um botão para desfazer.
Elas aparecem antes das pendentes, em ordem de confirmação, inclusive ao recarregar
ou consultar outro dia. O resumo de minutos/litros e as cores representam o roteiro
restante; exibir os registros não reaplica água nem consome uma segunda parada.

O limite escolhido inclui **todas as paradas já confirmadas naquele dia**, inclusive
as feitas no modo original. Com padrão 9, confirmar uma deixa no máximo oito restantes;
recalcular não renova o limite. O saldo não atendido segue adiante. As paradas
sugeridas só abatem o saldo quando são confirmadas. Reduzir o limite abaixo do que já foi realizado
preserva os registros e deixa zero pontos disponíveis naquele dia. A mudança invalida
roteiros anteriores para evitar confirmações com uma configuração desatualizada.
Não há garantia de que o limite escolhido consiga
atender toda a demanda, nem de que as pendências desapareçam quando a capacidade
diária for insuficiente. O limite se refere a paradas, não ao número de aspersores:
usa-se um aspersor, sequencialmente.

Este modo permite distribuição em parte da área, adotando uma hipótese explícita
de concentração local de até **2 vezes a referência uniforme em L/m²**. Em uma
área sem raízes compartilhadas, aproximadamente metade da área nominal pode assim
receber uma dose completa. A capacidade local disponível é consumida pela água
aplicada e se recupera linearmente ao longo do intervalo configurado. Trata-se de
uma aproximação experimental: o solo, a absorção pelas raízes e esse limite não
foram medidos. Não é uma autorização para aplicar toda a dose num ponto minúsculo.

Água nas áreas de raízes sobrepostas é repartida proporcionalmente às referências
de litros por área, sem creditar o mesmo litro integralmente a várias árvores.
Uma parcela que exceda a demanda/capacidade modelada não conta como dose útil.
Neste modo, o mapa abre em **Dose por planta**. A cor no círculo de cada árvore
compara os **litros atribuídos antes de limitar o crédito** com sua dose pendente.
Há faixas de menos de 30%, 30–59%, 60–89% e 90–100%; acima da dose aparece um
alerta de sobra no planejamento. A escala avança de amarelo para verde-amarelado,
verde, verde-azulado e azul (acima de 100%), com luminosidade decrescente. O cinza
indica ausência de pendência e fica separado da escala de quantidade. Não significa
encharcamento medido. Uma planta
com 96 L atribuídos para 100 L pendentes fica próxima da meta, mesmo que receba
água em parte da área. Com 120 L atribuídos, mostra 120%, crédito de 100 L e
sobra de 20 L. Sem dose pendente, não há divisão por zero: uma aplicação adicional
é exibida em litros acima da dose. A comparação usa a precisão exibida de 0,1 L.

O botão **Aplicação no solo** mostra separadamente a concentração em tons de azul,
em relação à referência uniforme em L/m². Ao consultar um trecho, também mostra
quanto do limite local experimental será usado, incluindo a água anterior ainda
retida no modelo. Azul escuro não significa excesso da dose total da árvore.
Áreas sem aplicação ficam sem cor. Círculos numerados são árvores e losangos P1,
P2… são paradas; selecionar qualquer um deles não move sua posição.
A tabela aberta **Dose estimada e pendência por planta** mostra dose pendente,
água atribuída, crédito limitado à pendência, eventual sobra, saldo restante e área
molhada. Os indicadores descrevem as paradas restantes, após os registros já feitos.
Os percentuais por planta deste modo não são diretamente comparáveis aos percentuais
por trechos do modo original.

A busca escolhe conjuntamente posições e tempos, revisa as posições e verifica
o limite local numa malha mais fina. Não é um corte dos primeiros pontos de
um roteiro maior e não garante ótimo global. O raio e a vazão salvos no mapa são
usados nos dois modos. A versão anterior está preservada em `data/antes-modo-nove-*`.

## Saldo ao mudar de dia

O saldo de cada dia usa as paradas confirmadas, as regas manuais e a chuva
registrada. Se você confirmar parte do roteiro, só a água dessas paradas é
creditada e a pendência segue para os dias seguintes. O histórico é recalculado
com base nos registros existentes.

Ao consultar uma data futura, a projeção supõe que as paradas restantes, a
partir de hoje, serão realizadas. Quando a data chega, o cálculo usa os registros
feitos até então. Com a página aberta, a data é conferida a cada minuto e ao
voltar à janela.

## Marcações por dia e consulta do passado

No **Calendário do aspersor**, escolha uma data, use as setas ou volte a **Hoje**.
Datas desde 01/01/2000 podem ser consultadas; o futuro continua limitado a 60 dias.

- **Choveu — considerar tudo regado**: assume reposição completa do ciclo de todas
  as árvores naquela data e recalcula as próximas regas. É uma referência escolhida
  pelo usuário para chuva suficiente, sem inventar milímetros ou litros. A chuva
  fica em `events` com `basis=rain_cycle_reference` e `amount=NULL`.
- **Não reguei**: registra que não houve rega manual ou aspersão no dia. Na
  projeção, o cálculo pula as sugestões desse dia. A marcação fica em
  `unwatered_days`, incluída no backup SQL.
- As opções são independentes: ambas podem estar marcadas quando apenas a chuva
  regou o quintal. Salva ao marcar; desmarcar desfaz e recalcula.

Não é possível marcar “Não reguei” junto de uma rega manual ou parada confirmada
na mesma data. Os registros reais são preservados; uma correção exige desfazer o
registro incorreto. Dias futuros não aceitam marcações de acontecimentos.

A consulta de uma data passada reconstrói o saldo com os eventos até aquela data,
usando mapa e metas atuais. As paradas sugeridas ficam como referência. As regas
registradas aparecem em “Registros deste dia”. As marcações de chuva e de dia sem
rega podem ser corrigidas.

Chuvas antigas sem medição (`rain_observation`) mantêm seu significado anterior,
sem crédito numérico, até o usuário escolher considerá-las rega completa. Uma chuva
medida em mm não é substituída pelo atalho; sua forma de registro pode ser editada
no formulário de chuva. A migração v4 preserva os registros existentes.

## Modelo atual: distribuição uniforme

Por solicitação do usuário, o cálculo atual distribui a vazão igualmente por toda
a área do círculo de **raio configurável (inicialmente 1,43 m)**, com aplicação zero
além do limite escolhido.
A referência inicial da torneira é **600/53 = 11,3207547 L/min**; o cálculo usa
a vazão configurada para o aspersor. Cada ponto aplica
`vazão × minutos / (π × raio²)` L/m², independentemente da distância ao centro.
As sobreposições somam aplicações. O controle de excesso e a verificação espacial
continuam ativos. Foram removidos os controles de faixas e redistribuição temporal.
As seções antigas abaixo documentam versões anteriores e não descrevem o perfil atual.
Regas históricas, se houver, preservam o perfil gravado na época.

O mapa distingue seis níveis de reposição da meta restante por trecho: menos de
30% (terracota), 30–59% (ocre), 60–89% (verde claro), 90–110% (verde), acima de
110% até 150% (azul) e acima de 150% (roxo). Passar o mouse ou tocar no solo mostra
o percentual estimado e quanto falta ou excede a meta. As cores representam a soma
das paradas restantes, não a umidade medida nem a média do terreno. Sem cor indica
ausência de meta pendente no solo acessível. Selecionar um ponto destaca apenas o
contorno do aspersor para preservar as cores de reposição. Essa mudança visual não
altera os pontos, tempos, metas ou limites do cálculo.

## Revisão espacial v2 — controle de excesso

O roteiro agora considera falta **e excesso** por célula. Usa transições suaves e
mantém aplicação zero fora do raio de 1,43 m. O otimizador testa incrementos de tempo,
penaliza novas paradas e água acima do déficit e revisa posições por trocas locais.
Não há garantia de ótimo global: o algoritmo pode entregar um plano parcial.

O teto adotado para cada trecho é **déficit restante + 50% da meta de um ciclo**.
Essa margem é uma decisão de modelagem explícita, não uma tolerância agronômica
medida. No primeiro ciclo totalmente deficitário equivale a até 150% da meta.
A água confirmada no mesmo dia consome esse orçamento. Recalcular o roteiro não
renova a margem. O teto também protege áreas de árvores que não estão previstas
para aquela data. Áreas compartilhadas usam o maior orçamento das árvores presentes.

O cálculo planeja em malha de 20 cm e verifica separadamente em 10 cm, neste terreno.
Terrenos grandes usam resolução adaptativa, informada na interface. A verificação
reduz tempos em passos de 30 segundos se detectar uma violação. A regra é garantida
nos pontos amostrados do modelo, não como medição da umidade real entre as amostras.
O planejamento não força cobertura completa ao custo de saturar interseções:
**mostra a meta pendente, a área atendida e o mapa de aplicação relativa**.

Nesta versão antiga, o mapa usava amarelo para menos de 90% da reposição, verde
para 90–110% e azul para mais de 110%; a escala atual está descrita acima.
O índice de meta reposta é ponderado pela quantidade; a área que atinge
a meta é apresentada separadamente. Regiões compartilhadas não devem ser somadas
entre linhas de árvores como se fossem volumes distintos.

O mapa ocupa a altura disponível da janela, fica fixo durante a rolagem das paradas
e pode ser expandido. Clicar no ponto continua levando ao card selecionado. Há uma
única rolagem de página. Hipóteses e detalhes foram recolhidos abaixo do roteiro.

Roteiros de versões antigas devem ser recalculados antes de uma confirmação nova;
registros de regas já realizadas são preservados. A cópia anterior do código e do
banco está em `data/antes-controle-excesso-*`.

## Calendário do aspersor — roteiro por data

Abra **http://127.0.0.1:8765/#roteiro**. Escolha o dia para ver posições em metros,
ordem das paradas, minutos e alcance. A medição informada em 09/11/2026 foi
**10 L em 53 segundos = 11,3207547 L/min**; ela foi registrada no mapa e nas
configurações do calendário. O padrão de 10 L/min só é usado se a vazão for removida.

As faixas 21–40 cm e 107–143 cm têm transições suaves de 15 cm (ajustável no mapa).
O perfil usa smoothstep nas bordas internas, normalizado por integração radial.
**A aplicação é exatamente zero além de 1,43 m**: a margem nunca aumenta o raio.
A suavização substitui o perfil em degraus descrito na seção antiga abaixo.

O planejador divide o solo acessível em células de aproximadamente 40 cm e testa
pontos em grade de aproximadamente 50 cm. Estruturas e o entorno imediato dos
troncos são excluídos das posições. Áreas de rega circulares, metas e intervalos
são editáveis por árvore. Espécies desconhecidas recebem referências explícitas
por porte; isso é uma hipótese inicial, não uma necessidade agronômica medida.

A dívida de cada trecho cresce diariamente, com limite de um ciclo. Chuva medida,
regas manuais dos três indivíduos identificáveis e paradas confirmadas abatem essa
dívida. A antiga rega de bananeira não é atribuída às 13 plantas sem identificação.
Uma árvore entra no dia quando a média da dívida chega a 90% da meta. Em áreas
compartilhadas, o algoritmo usa a maior demanda por célula e credita a mesma água
às áreas que se sobrepõem, sem somar duas vezes a água física.

O algoritmo guloso acrescenta minutos conforme a redução de déficit, favorece
pontos já usados para reduzir mudanças e recalcula o perfil acumulado com o tempo.
Para ao atender 97% da demanda amostrada ou atingir 720 minutos totais/90 por ponto.
Limites ou áreas inacessíveis ficam explícitos como cobertura incompleta.
É uma heurística determinística, não uma garantia de ótimo global. Os pontos
recebem identificadores estáveis enquanto as dimensões do terreno permanecerem.
A ordem final aproxima as paradas a partir da frente do quintal.

A projeção de um dia futuro simula os roteiros intermediários cumpridos, sem novas
chuvas. Apenas **Confirmar esta parada**, com minutos reais, grava uma rega.
A água realmente aplicada é então descontada e o restante do dia é recalculado.
É possível desfazer um registro no roteiro do dia. O histórico geral também mostra
as paradas, preservando tempo, vazão, posição e perfil usados na data. Uma aba antiga
não pode confirmar um plano se metas, mapa, regas ou parâmetros já mudaram.

Os roteiros e paradas ficam nas tabelas `sprinkler_runs` e `sprinkler_done`, incluídas
no backup SQL. As metas ficam em `project_documents` sob a chave `route_targets`.
O calendário antigo por espécie permanece como referência; para a aspersão use
**Roteiro do aspersor**. Nenhuma rega é registrada só por visualizar um roteiro.

## Mapa e aspersor — integração de 09/11/2026

Este é o projeto master: calendário, histórico, mapa editável e simulação de aspersão.
Inicie com `./iniciar.sh` e abra **http://127.0.0.1:8765/#mapa**.
Use **Mapa e aspersor** no menu ou **Abrir mapa em tela inteira**.
O mapa no projeto usa Python/SQLite. A cópia baixada em HTML funciona sozinha,
sem servidor, e guarda suas próprias edições no navegador.

### Cadastro das 21 árvores

| Número | Identificação | Porte / observação |
|---|---|---|
| 1–13 | Bananeira | Nº 2, 4, 7 e 11 são tocos sem folhas |
| 14 | Palmeira não identificada | Baixa |
| 15 | Abacateiro | Enorme |
| 16 | Pitanga | Semelhante à goiabeira |
| 17 | Bergamota | Semelhante à goiabeira |
| 18 | Acerola | Semelhante à goiabeira |
| 19 | Goiabeira | Referência de porte para 16–18 |
| 20 | Limoeiro | Porte ainda não informado |
| 21 | Abacateiro | Alto |

O painel tem **Espécie / identificação**, **Condição** (não informada, viva ou toco)
e **Porte observado**. A condição de toco mantém a espécie e deixa a planta fora
do roteiro por padrão. A opção **Incluir**, nas metas por árvore, permite incluí-la.
Os círculos representam árvores e seu tamanho é um símbolo, não copa ou raízes medidas.
A numeração original 1–21 permanece; novas árvores recebem novos números.

O mapa sempre abre bloqueado. Clique para consultar; **Editar posições** libera
as alterações e **Concluir edição** bloqueia. O cadeado individual protege posição,
tamanho e exclusão, inclusive pelas setas. **Desfazer** fica na barra superior.
O desenho inicial é de 10,5 × 19 m, corrigível no painel.

### Simulação do aspersor especial

- Raio informado: **143 cm**. Faixas mais concentradas: **21–40 cm** e **107–143 cm**.
- Cada marcador azul é uma posição sucessiva do mesmo aspersor, com minutos próprios.
  Adicione posições, arraste no modo de edição e selecione para mudar o tempo.
- A camada azul soma a distribuição das etapas. Os anéis marcam as bordas das faixas.
- Vazão inicial **não medida**, sem usar os 10 L/min provisórios do calendário.
  Sem vazão há apenas índices relativos, área de alcance e tempos do cenário.
- Informe a vazão medida com o aspersor em uso para estimar volume total e L/m².
- A intensidade inicial 3× e o tempo característico de 30 min são hipóteses editáveis.
  A redistribuição progressiva também pode ser desligada; não foi calibrada em campo.
- O modelo conserva o volume usando as áreas dos anéis. A densidade acumulada é
  `t × [(1-m)/A + m×peso/N]`, onde `A=πR²`, `peso=contraste` nas faixas fortes
  e 1 nas outras, `N=A+(contraste-1)×área_forte`. Com redistribuição,
  `m=0,35+0,65×tau/t×(1-exp(-t/tau))`; sem ela, `m=1`.
- O raio permanece fixo. Mais tempo acumula água em todas as faixas e reduz a
  diferença relativa, mantendo faixas mais fortes. Não há simulação de infiltração,
  obstáculos, vento, raízes ou umidade. A área integrada numericamente é aproximada.
- A tabela mostra alcance e aplicação no **ponto marcado**, sem inferir litros por
  árvore, cobertura radicular ou tempo ideal. Retângulos contam como estruturas;
  a água sobre eles é contabilizada, mas não criam sombras no jato.
- Simular não cria eventos de rega, não muda datas e não multiplica os quatro
  parâmetros históricos do calendário pelas 21 árvores. O calendário mantém suas
  quatro referências originais, com os registros existentes preservados.

### Onde fica salvo

`data/pomar.sqlite3` é o banco master. A tabela `project_documents` contém o mapa,
classificações, cadeados, posições do aspersor e parâmetros da simulação.
`/api/backup` inclui tudo no SQL, junto com calendário e histórico. Há proteção de
revisão para uma aba não sobrescrever silenciosamente as alterações de outra.
Se o banco não salvar, o aviso permanece e **Tentar salvar novamente** reaparece;
exporte HTML ou JSON antes de recarregar nessa situação. A cópia local de recuperação
fica no armazenamento do navegador, sem substituir automaticamente o banco master.

**Baixar HTML atualizado** exporta mapa, imagens e simulador num único HTML.
É uma cópia independente, sem calendário nem acesso ao banco. Alterações nela
voltam ao master por **Exportar dados** (JSON) e **Importar dados**, com edição ativada.
Backups JSON do mapa antigo também são aceitos e recebem campos de classificação.
O SQL é o backup do projeto completo.

A versão anterior do projeto e do banco foi preservada em `data/antes-mapa-*`.
O mapa avulso anterior ficou em `arquivo/Mapa-do-Quintal-original`; a pasta antiga
em Documents passou a orientar para o master. Não use o arquivo arquivado como
versão ativa.

Validação: `python3 -m unittest discover -s tests -v` e `node tests/test_irrigation.cjs`.
Node é opcional, usado só nos testes do modelo. Para usar o aplicativo basta Python 3
com a biblioteca padrão e Firefox/Chrome/Chromium.

---

## Abrir

No terminal:

```bash
cd ~/Documents/pomar-rega
./iniciar.sh
```

Neste computador, abra **http://127.0.0.1:8765/#mapa**. Em outro dispositivo na mesma rede, use o IP do computador que roda o Pomar. Nesta rede, o endereço é **http://192.168.18.73:8765/#mapa**. Se o IP mudar, consulte o endereço atual com `ip -br -4 addr`.

Mantenha o terminal aberto. Ctrl+C encerra e os dados permanecem salvos. Para outra porta, use `./iniciar.sh --port 8766`. Para acesso apenas neste computador, use `./iniciar.sh --host 127.0.0.1`.

Também há um atalho `Pomar.desktop` dentro da pasta, para ambientes Linux que permitem executar atalhos locais. Ele abre o servidor em um terminal; o endereço para abrir no navegador é o mesmo acima. Se mover a pasta, ajuste o caminho absoluto do atalho.

Requisito: Python 3.10 ou superior, somente biblioteca padrão. Use o acesso pela rede em uma rede de confiança, pois o Pomar não exige login.

## Primeiros passos

1. Em **Minhas plantas**, revise os litros, intervalos e áreas. As quatro plantas são adultas; o abacateiro é de grande porte. O solo foi descrito como variável: superfície aparentemente arenosa, partes fofas e pontos secos/duros na seca. Não foi classificado como um único tipo.
2. Os tempos aparecem desde o início, usando um **padrão provisório de 10 L/min**, identificado como estimativa. Ele é uma hipótese de uso, não uma vazão típica garantida. Em **Calibrar mangueira**, você pode manter o padrão ou informar o volume do balde e os segundos para enchê-lo, usando o mesmo bico e abertura da rega. A vazão medida substitui o padrão nos tempos previstos.
3. A sexta-feira **06/11/2026** foi confirmada pelo usuário como regada nas quatro plantas do calendário original. Essa referência foi registrada com as faixas de minutos originais e **litros desconhecidos**. Não foram presumidas regas nos dias anteriores. Para novas regas, informe litros conhecidos ou selecione **Ciclo sem volume conhecido** quando considerar a rotina concluída. Se souber minutos e vazão, use a unidade Minutos; a conversão exige vazão semelhante à usada naquela rega.
4. Em **Registrar chuva**, escolha **Choveu, mas não medi** quando não souber os milímetros. A chuva aparece no histórico e sinaliza conferir o solo antes das próximas regas. Não há adiamento numérico sem quantidade conhecida. Se tiver medição, escolha **Tenho a quantidade em mm** para recalcular as datas. Novo registro na mesma data substitui o anterior, evitando duplicação.
5. No calendário, escolha uma data ou avance 7, 28 ou 90 dias. Regas passadas só aparecem se confirmadas. Datas futuras são projeções condicionais.

## O que mudou em relação à semana fixa

O calendário é apenas uma visualização. Cada planta tem seu próprio intervalo; pode ser 2, 3, 4, 8 ou mais dias. Não existe descanso fixo na quinta ou no domingo: a necessidade estimada pode cair em qualquer dia. O histórico real e a chuva reposicionam o ciclo.

Os exemplos iniciais são **60 L / 2 dias para bananeira, 100 L / 3 dias para goiabeira e limoeiro e 250 L / 4 dias para abacateiro**, com áreas de 4, 6, 6 e 16 m². São hipóteses editáveis para demonstrar o cálculo, não doses prescritas nem estimativas validadas para o quintal. A altura do abacateiro não basta para dimensionar sua irrigação; a área real da copa pode ser muito maior que o exemplo de 16 m². Meça e ajuste.

Não há como confirmar 6–10, 8–12 ou 20–30 minutos sem vazão, distribuição, área molhada e umidade. Como exemplo matemático, a 10 L/min esses tempos entregam 60–100, 80–120 e 200–300 L. Uma vazão duas vezes maior entrega o dobro no mesmo tempo.

## Modelo de cálculo

### Minutos por planta e por dia

Os cartões de hoje mostram os minutos previstos para hoje e o tempo de referência de um ciclo. Dias sem rega prevista mostram **0 min**. No calendário, cada tarefa mostra a planta e seu tempo; ao abrir qualquer dia, aparecem os minutos e os detalhes de cada planta. No passado, mostramos somente os tempos informados ou calculáveis pela vazão registrada naquele evento; não convertemos registros antigos usando o padrão atual.

Sem vazão medida, usamos **10 L/min como hipótese explícita**: os ciclos atuais correspondem a cerca de **6, 10, 10 e 25 minutos**, respectivamente para bananeira, goiabeira, limoeiro e abacateiro. Os tempos estimados aparecem com “≈”. Chuva sem mm continua exigindo conferir o solo antes de seguir qualquer tempo previsto.

Medir a vazão altera os minutos, não as datas nem os litros configurados. A opção de registrar minutos convertidos em litros continua exigindo vazão medida. Para registrar somente o tempo que você usou sem conhecer a vazão, use **Ciclo sem volume conhecido** e preencha o tempo, quando considerar a rega concluída. Regas parciais devem ser registradas em litros conhecidos.

### Referência corrigida em 07/11/2026

O modelo agora parte da rega de sexta-feira **06/11/2026**, confirmada pelo usuário:

| Planta | Tempo informado na rotina de sexta | Próxima conferência, sem chuva |
| --- | --- | --- |
| Bananeira | 6–10 min | Domingo, 08/11/2026 |
| Goiabeira | 8–12 min | Segunda, 09/11/2026 |
| Limoeiro | 8–12 min | Segunda, 09/11/2026 |
| Abacateiro | 20–30 min | Terça, 10/11/2026 |

As datas usam os intervalos provisórios atuais de 2, 3, 3 e 4 dias e a hipótese explícita de que a rega de sexta repôs cada ciclo. Não é possível deduzir litros das faixas de minutos sem medir a vazão. A tabela é um ponto de partida para observar o solo, não uma prescrição agronômica. Regas futuras, chuvas e mudanças de parâmetros alteram essas datas.

- Demanda diária estimada = volume do ciclo ÷ intervalo de referência.
- Falta de água aumenta diariamente até o limite do volume configurado. Esse limite evita “compensar” dias esquecidos com uma rega exagerada.
- Chuva útil (L) = chuva (mm) × área (m²) × aproveitamento (inicialmente 0,8).
- Chuva sem medida usa `basis = rain_observation`, com `amount = NULL`. Ela não é tratada como 0 mm nem convertida em mm arbitrários. Não há crédito numérico de água; as próximas datas ficam como referências com alerta de incerteza e necessidade de observar o solo. Uma nova reposição completa conhecida resolve essa incerteza no modelo. Nas projeções, uma rega sugerida suposta como realizada também inicia um novo ciclo.
- Chuva e rega real diminuem a falta de água; o saldo nunca fica negativo e o excedente é descartado.
- Um evento `cycle_reference` registra uma rega confirmada com volume desconhecido (`amount = NULL`) e, opcionalmente, faixa de minutos. Para projetar, o saldo é reiniciado nessa data pela hipótese de ciclo concluído. Esse registro não soma litros nas estatísticas e continua sem litros mesmo depois de calibrar a mangueira ou alterar o volume por ciclo. Use litros conhecidos para registrar regas parciais.
- Quando a falta atinge o limite, aparece uma sugestão. O calendário assume que as sugestões de hoje e do futuro serão realizadas para projetar as próximas. **Isso nunca cria registros de rega no banco.**
- No dia seguinte, se uma rega não foi registrada, ela continua pendente pelo saldo real. Não há compensação automática por tarefas perdidas.
- No primeiro dia conhecido, a umidade inicial é desconhecida e o saldo começa no limite: significa conferir a necessidade, não constatar que o solo esteja seco. Registrar a última rega estabelece uma referência melhor.
- As operações são diárias: primeiro demanda, depois chuva e depois rega. O primeiro dia começa no limite e não recebe demanda adicional. Não se distinguem chuva antes/depois da mangueira dentro do mesmo dia. O sistema não modela percolação horária, capacidade física do solo, evapotranspiração, lençol freático ou previsão meteorológica.
- Frações de dias são permitidas nos parâmetros, mas as tarefas caem em dias inteiros. Exemplo: 2,5 dias chega ao limite no terceiro dia.
- Alterar parâmetros recalcula o modelo completo, inclusive o passado. Registros reais conservam seus litros e a vazão conhecida na data do registro.

## Manejo no seu quintal

Observe a umidade abaixo da superfície e em diferentes pontos sob a copa. Uma crosta dura não identifica a textura do solo. Se a água escorre ou empoça, reduza a vazão e distribua em etapas, com pausas. Não some litros apenas porque o solo parece seco por cima.

Para o abacateiro grande, distribua a aplicação em vários pontos sob a copa, afastados do tronco. O objetivo é molhar uma área útil das raízes, sem encharcar um ponto. Árvores grandes podem exigir mais água do que os exemplos, dependendo do clima e da área; confirmar a infiltração e a umidade é mais útil do que aumentar minutos às cegas.

As referências apoiam os princípios gerais. Doses e frequências de outros locais não foram transferidas como prescrição para Santarém:

- [Embrapa: irrigação da bananeira](https://www.atermaisdigital.cnptia.embrapa.br/web/banana/irriga%C3%A7%C3%A3o)
- [UC IPM: rega de abacateiros e citros](https://ipm.ucanr.edu/home-and-landscape/watering-avocados-and-citrus/)
- [UC IPM: monitorar e manejar irrigação do abacateiro](https://ipm.ucanr.edu/agriculture/avocado/monitor-and-manage-irrigation/)

## Calendário original preservado

| Dia | Plantas e tempo de mangueira |
| --- | --- |
| Segunda (informada como já regada, sem data) | Bananeira 6–10 min; Goiabeira 8–12 min; Limoeiro 8–12 min; Abacateiro 20–30 min |
| Terça | Bananeira 6–10 min |
| Quarta | Bananeira 6–10 min; Goiabeira 8–12 min; Limoeiro 8–12 min |
| Quinta | Descanso |
| Sexta | Bananeira 6–10 min; Goiabeira 8–12 min; Limoeiro 8–12 min; Abacateiro 20–30 min |
| Sábado | Bananeira 6–10 min |
| Domingo | Descanso |

## Arquivos e backup

- `static/`: interface HTML, CSS e JavaScript, sem bibliotecas externas.
- `server.py`: API HTTP e acesso SQLite com consultas parametrizadas.
- `engine.py`: cálculo independente do calendário.
- `schema.sql`: tabelas, regras e exemplos iniciais.
- `migrate_v2.sql`: migração automática que preserva o histórico anterior e permite referências sem litros.
- `migrate_v3.sql`: preserva as referências de rega e permite chuva observada sem mm.
- `data/pomar.sqlite3`: banco criado automaticamente ao iniciar. Não o apague para atualizar o código.
- `tests/`: testes do cálculo e da API, usando bancos temporários.

Clique em **Exportar backup SQL** no menu para baixar estrutura e registros. Para uma cópia simples do banco, encerre o servidor e copie `data/pomar.sqlite3`. Para restaurar essa cópia, encerre o servidor, preserve o banco atual com outro nome e coloque a cópia em `data/pomar.sqlite3`.

Para restaurar o arquivo SQL exportado em um banco novo, com o servidor parado:

```bash
python3 restaurar.py /caminho/para/pomar-backup.sql
```

O restaurador valida o arquivo em um banco temporário e preserva uma cópia do banco anterior. Use somente backups gerados pelo aplicativo e de sua confiança. A restauração deve ser feita com o servidor parado.

## Verificação

```bash
python3 -m unittest discover -s tests -v
node --check static/app.js
```

Sem node instalado, o primeiro comando continua suficiente para testar o cálculo e a API. O aplicativo não depende de Node para funcionar.

Verificação realizada em 07/11/2026: 32 testes automatizados passaram, incluindo vazão padrão estimada e medida, preservação dos tempos antigos, chuva sem medida, migração e restauração de backup. A sintaxe JavaScript foi verificada e as rotas HTTP responderam. O controle de navegador do ambiente estava indisponível; a inspeção visual em desktop e celular ficou pendente.
