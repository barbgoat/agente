# Pesquisa de Referências — material elétrico e pneumático

Aplicação desktop (Python + PySide6) para encontrar códigos de fabricante, marca, fornecedor e preço
de materiais, só nos sites que autorizar. A IA corre em cloud. O PC só corre a interface, a pesquisa nos
sites e a base de dados. Não precisa de GPU.

## Instalar e arrancar

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python main.py
```

A janela abre maximizada, a ocupar o ecrã todo (também pelo atalho do ambiente de trabalho). **F11** passa a
ecrã inteiro, sem barra de título nem barra de tarefas, e volta. Em ecrãs baixos (portátil) nada fica
esmagado: a conversa da pesquisa desliza.

Só há uma janela de cada vez: abrir o atalho outra vez traz para a frente a que já está aberta (ou espera por
ela, se ainda estiver a abrir). Depois de alterar o código, feche a janela antes de voltar a abrir; senão
continua a ver a versão antiga.

Primeira utilização: menu **Definições** (em cima, à esquerda, ou `Ctrl+,`)
1. **Motores de IA**: escolha o motor padrão e cole a chave de cada motor (fica encriptada com a conta do
   Windows, em `data\chave_*.bin`; a app nunca volta a mostrar a chave, só "guardada").
   - *Claude*: crie a chave em <https://platform.claude.com/keys/api-keys> (Claude Console). É uma conta
     separada da subscrição do claude.ai, paga por uso, e precisa de créditos. A chave (`sk-ant-…`) só é
     mostrada uma vez, quando é criada.
   - *Compatível OpenAI*: OpenRouter, Together, Groq (chave da conta de cada serviço) ou um Ollama remoto
     (`http://SERVIDOR:11434/v1`, sem chave).
   - *Google Gemini (gratuito)*: escolha a predefinição "Google Gemini (gratuito)", que preenche o endereço e
     o modelo (`gemini-3.8-flash`, lê também fotos) com o modelo de reserva `gemini-3.5-flash-lite`, usado
     sozinho quando o principal está sobrecarregado (erro 503, comum no plano gratuito) ou não responde em 30 s;
     durante os 2 minutos seguintes vai logo à reserva. O plano gratuito dá poucos pedidos por dia ao modelo
     principal (20 em dezembro de 2026); quando acabam, a app passa sozinha para a reserva, que tem um limite à
     parte. Esses limites escrevem-se em **Pedidos por dia, limite da conta (principal, reserva)** (a predefinição põe
     20 no principal; 0 é "não indicado"): são só a referência da página **Uso**, a app não deixa de pedir por causa
     deles. Crie a chave em <https://aistudio.google.com/apikey>
     (conta Google, sem cartão), cole-a em "Chave da API", Guardar e Testar ligação. No plano gratuito há
     limite de pedidos por minuto, e a Google pode usar o texto enviado para melhorar os seus produtos
     (vai o pedido, o texto das páginas lidas nas lojas e até 5 referências parecidas já guardadas nos
     projetos; nunca o resto dos projetos, as chaves ou ficheiros).
   - Use **Testar ligação** para confirmar. O botão conta os segundos (o plano gratuito do Gemini já demorou mais de
     um minuto) e pode continuar a usar as Definições enquanto espera.
   - Sem nenhuma chave, a app pesquisa na base local e nos sites e lê a referência tal como a loja a
     escreve ("Ref. fabricante", dados schema.org), sem interpretar o pedido. Com chave, os resultados são
     mais certeiros (termos de pesquisa melhores e escolha do produto certo).
2. **Sites permitidos**: um domínio por linha. Deixe o URL de pesquisa vazio para detetar sozinho, ou
   indique-o com `{q}` (ex: `https://www.efapel.pt/pesquisa?q={q}`). Use **Testar site selecionado**.
3. **Rede local** (opcional): ligue e ponha o mesmo token em todos os PCs. O token fica encriptado em
   `data\chave_partilha.bin`, como as chaves; nunca vai para o `config.json`, que está no Git.
   Apagar um projeto vale só para esse PC: os outros ficam com a sua cópia, e ele não volta a aparecer. Se o quiser de
   volta, apague a linha dele em `data\projetos\apagados.json` e ele chega completo na sincronização seguinte.
4. **Uso**: a referência do que se gasta, por período (hoje, últimos 7 dias, este mês, mês passado). Dos motores, os
   pedidos (cada tentativa, também as que falham, porque contam para os limites, como os pedidos por dia do plano
   gratuito do Gemini), os tokens de entrada e de saída, as pesquisas feitas e os tokens por pesquisa; por modelo, os
   de hoje e os do mês. Da Exa, que conta pesquisas e não tokens, o contador do mês com o limite e as pesquisas por
   período. Com o limite por dia indicado em **Motores**, mostra os pedidos de hoje a cada modelo contra esse limite
   (o dia como o Gemini o conta: repõe à meia-noite da Califórnia, 8:00 em Portugal), quantos faltam e a que horas se
   repõe,
   com uma barra (o texto fica amarelo a partir de 80% e vermelho no limite). Nos últimos 30 dias, mostra a parte dos
   pedidos com o motor sobrecarregado em cada faixa de 4 horas, com a melhor faixa por cima.
   Na barra de cima, ao lado do motor, a etiqueta diz **Pronto**, **Sobrecarregado** (o motor está em pausa, ou
   metade dos pedidos da última hora não teve resposta) ou **Limite do dia**, e, com o limite indicado, **Faltam N de
   20**; a dica diz quando se repõe e as horas com menos sobrecargas. Atualiza-se depois de cada pesquisa e de minuto a
   minuto. Conta-se por dia neste PC (`data\motores\uso.json` e `data\exa\uso.json`), desde a versão que trouxe
   esta página: noutro PC com as mesmas chaves, o uso da conta é a soma dos dois. A página lê os números de novo
   sempre que se abre.

## Níveis de pesquisa: LOW, MEDIUM, HIGH

Os três botões ao lado de **Pesquisar** escolhem quanto esforço pôr em cada pesquisa. O nível vale para todos os
projetos, fica guardado e não muda a meio de uma pesquisa. Também está em **Pesquisa > Nível de pesquisa**
(`Ctrl+Shift+1`, `2` e `3`).

| | LOW (rápida) | MEDIUM (média, por omissão) | HIGH (completa) |
|---|---|---|---|
| Pedidos ao motor por material | 1 | 2 | 2 |
| Termos de pesquisa | as palavras do pedido | propostos pelo motor | propostos pelo motor |
| Modelo que analisa os resultados | o de reserva (rápido) | o principal | o principal |
| Raciocínio pedido ao modelo | baixo | médio | alto |
| Espera pelo modelo principal | não espera | 30 s | 45 s |
| Resultados sem motor primeiro | sim: aparecem logo, e o motor tem 15 s no total para os atualizar | não | não |
| Páginas lidas por site | normal | normal | o dobro |
| Completa o catálogo da loja | depois de responder | depois de responder | antes de responder |

Em LOW, os resultados lidos das páginas sem motor aparecem logo na tabela; se o motor responder dentro de 15 s (no
total), a resposta dele substitui-os; senão ficam, com o aviso "O motor não respondeu em 15 s (nível LOW)".
LOW serve para códigos e materiais bem descritos; se a referência não convencer, repita em MEDIUM ou HIGH. Os termos
de pesquisa e a reserva usam sempre raciocínio baixo. Sem modelo de reserva, os três níveis usam o modelo principal. O
raciocínio só é pedido ao Claude e ao Gemini. Por cima dos resultados aparecem o nível e o tempo que a pesquisa
demorou; com o rato em cima, o modelo usado e o tempo à espera do motor.

Motor sobrecarregado: cada modelo espera no máximo 45 s e o pedido inteiro 60 s (todos os modelos e tentativas). Com
modelo de reserva, um erro 503 no principal passa logo para ela; dois 503 seguidos e o programa desiste e continua sem
motor, com o aviso "Motor sobrecarregado; resultados sem motor". Durante 5 minutos as pesquisas e as perguntas não tentam
o motor (não esperam por ele); **Tentar agora** acaba a pausa. As perguntas guiadas esperam pelo motor no máximo 10 s.

## Como funciona uma pesquisa

As regras de pesquisa estão todas no `REGRAS.md` (fonte única), e os números delas no `regras.toml` (lido no arranque;
`scripts\regras.py` atualiza a tabela do fim do `REGRAS.md` e lista as regras sem teste). Cada resultado é **Igual**,
**Falta confirmar**, **Muito parecido** ou **Não serve** (este fica escondido, em "excluídos"); os nomes antigos
(exato, provável, a confirmar, opção, alternativa) leem-se como os novos. Se o que se diz abaixo for diferente, vale o
`REGRAS.md`.

Antes de tudo, o pedido lê-se como se fala: os números por extenso antes de uma unidade passam a algarismos
("dezasseis amperes" é 16 A, "vinte e quatro volts" é 24 V, "dois e meio milímetros quadrados" é 2,5 mm2). Uma palavra
que nenhuma regra lê e que parece um erro de escrita de uma palavra conhecida (uma marca, um tipo de material, uma
palavra do glossário) faz uma pergunta na conversa antes de pesquisar: *Não reconheço "Fetso". Queria dizer Festo?*,
com a sugestão, "Fetso, está certo" e Outro (no máximo duas perguntas por pedido). Escolhida a palavra, segue como se
tivesse sido escrita assim. Num orçamento com várias linhas não se pergunta: a sugestão aparece no que falta confirmar
("Fetso (será Festo?)").
As palavras do pedido em si ("preciso", "urgente", "orçamento", "cliente") e o destino ("para o quadro elétrico",
"para a máquina de embalar") não contam como características; uma palavra técnica desconhecida ("blindado") fica por
confirmar. Um tipo nomeado como destino não diz o que o produto é: um "módulo de seletividade para fonte de
alimentação" ou um "suporte para sensor" não é uma fonte nem um sensor (no nome e na descrição da página).
A rosca compara-se com a família: G (G, BSP, BSPP), R (R, Rc, Rp, BSPT), NPT (NPT, NPTF) e métrica. O mesmo diâmetro
noutra família é outra rosca: G3/8 não é 3/8 NPT. "rosca 3/8", sem família, aceita G.
Uma versão (uma palavra seguida de um número sem unidade: "Raspberry Pi 5", "cat 6") compara-se: o mesmo nome com
outro número ("RPI4", "Pi3A+") é outro modelo. Na pesquisa na Web, uma página que não se lê cujo título já diz outra
versão nem como opção aparece (fica no Porquê? e num aviso).

1. **Base de dados local primeiro** (FTS5 + semelhança por n-gramas, sem IA). Responde sem ir aos sites só com uma
   referência validada que seja o código pedido, ou que seja parecida (≥ `limiar_local`) e em que nada contradiga o
   pedido: corrente, tensão, polos, curva, tipo, cor, medidas, marca, e as palavras do pedido (um diferencial não serve
   a quem pediu um disjuntor). As que contradizem o pedido também não vão ao motor. Antes de responder, abre a página
   dela na loja:
   - se a página já não existe, a referência guardada não é usada, há um aviso e a pesquisa continua nos sites;
   - se o preço mudou, mostra o novo, com a data de hoje, e avisa qual estava guardado;
   - se não consegue confirmar (sem rede, sem link, ou mais de 8 s à espera), responde com o que está guardado e
     di-lo na coluna da dúvida.
   A base não é alterada: para guardar o preço novo, volte a gravar a referência.
2. O motor de IA gera até 4 termos de pesquisa curtos (ex: 1/2" → 12 mm) e, se souber, códigos de fabricante
   prováveis. Estes códigos servem só para pesquisar: só são aceites se o site os mostrar. Enquanto o motor
   pensa, a app já está a pesquisar o pedido no site. Em LOW este passo não usa o motor.
3. **A app** procura em cada site permitido, a ler 3 páginas de cada vez. Um pedido com código (`5SY4116`,
   `6ES7 138-4CA00-0AA0`) procura-se no catálogo guardado e na pesquisa da loja; se nenhum site o tiver, procura-se pelas
   outras palavras do pedido. Um pedido em palavras (`disjuntor 16A`, `contactor 9A`, mesmo com uma medida) procura-se no
   catálogo guardado, que pesa as características e a marca (deduzida do código quando a loja não a diz, ex: 3RT é
   Siemens); a pesquisa da loja, fraca com palavras, só se usa nos sites sem catálogo ou sem nada nele, e para os
   códigos que o motor propõe. Na pesquisa da loja:
   - deteta a lista de resultados (o bloco cujos itens partilham termos com a pesquisa, ignorando menus e banners);
   - reordena-a por relevância própria, porque muitas lojas fazem "OU" entre palavras;
   - abre as melhores páginas de produto e lê os dados schema.org, as especificações e os PDFs com nome
     (ex: "Ficha técnica").
   Qualquer outro domínio é bloqueado, incluindo redirecionamentos. O robots.txt é respeitado e há uma pausa
   entre pedidos.
4. O motor escolhe as referências e tem de **citar a fonte** de cada uma. Se o motor falhar (sem rede, sem quota,
   sobrecarregado), a app lê as referências diretamente das páginas, como quando não há chave, e avisa no chat. Na
   comparação dos dois motores não o faz: a falha conta como erro desse motor.
5. Validação automática:
   - **Um código que não está escrito, como termo inteiro, numa página consultada é descartado**: nunca se
     inventam códigos. Se nada se confirma, aparece "não encontrado".
   - **Preço, marca e descrição** também têm de estar na página. O preço tem de lá estar com a moeda (numa lista de
     resultados, na linha desse produto). Se só a unidade ou o IVA não se confirmarem, fica o valor. O que não se confirma
     é retirado, com aviso na coluna da dúvida. Uma descrição com medidas que a página não mostra é trocada pelo nome que a
     loja dá ao produto. Da base local vale o que está guardado, confirmado na loja como no passo 1.
   - Links e datasheets só ficam se forem de domínios permitidos e estiverem na fonte.
   - As rejeitadas neste projeto nunca voltam, e há no máximo 3 alternativas.
   - As rejeitadas noutro projeto podem servir neste: aparecem no fim, com "Rejeitada no projeto X" na coluna da dúvida.
     Se pesquisar pelo próprio código, só levam a nota; se já a validou neste projeto, nem isso.

Resultados por material, em ordem fixa: referência · marca · fornecedor · descrição · preço (com data) ·
datasheet · página de origem · confiança (exato / provável / a confirmar / opção / alternativa / não encontrado):
- **exato**: o pedido traz um código e esta é a referência desse código. Uma descrição nunca dá "exato";
- **provável**: todas as características pedidas conferem (no nome ou na página do produto);
- **a confirmar**: nenhuma característica contradiz o pedido, mas falta confirmar alguma (a dúvida diz qual); ou o
  pedido não diz nada que se compare; ou é a única variante do código pedido (`5SY4116` e `5SY4116-7`), com "Pediu
  5SY4116, encontrei 5SY4116-7; confirme o sufixo";
- **alternativa**: alguma característica é diferente da pedida, ou não é o código pedido, mesmo que só numa letra
  ("Pediu MNH1H-2-3/8-MS, encontrei MN1H-2-3/8-MS; confirme o código"); a coluna da dúvida diz qual. Guardar uma
  referência com um código diferente do pedido pede confirmação, com os dois códigos.

O nível vem só das características, nunca da semelhança das palavras, que só desempata a ordem. A ordem: primeiro o
que tem menos características diferentes, depois o que tem menos por confirmar. Comparam-se, em português e em inglês:
medidas, tensão, AC/DC, PNP/NPN, NO/NC (NA/NF, "normally open"), número de fios ("3 fios", "3-wire"), alcance ("deteção
4 mm", "Sn 4 mm"), comprimento do cabo ("cabo 2 m", "cable 2 m"), monofásico/trifásico ("single-phase"), marca e gama.
Uma característica confirmada na página mostra a linha de onde veio: `5 A (na página: «Rated output current 5 A»)`.

Uma gama ("gama SITOP PSU100S", "SIMATIC S7-1200", "série S7-1200") não é uma referência: compara-se como gama
(PSU100L em vez de PSU100S é diferente). As marcas reconhecem-se com pequenos erros ("Telemecanqiue", "Shneider"),
com uma lista única (`app/dominio/medidas.py`) que serve para ler o pedido e para as perguntas da marca.

Um código com campos vazios (`DSBC-32- -PPVA-N3`, `...`, `xx`, `□`) é um modelo, nunca uma referência: na pesquisa
na Web, a página conta como página da série. Sem motor, uma alternativa tem de ser do mesmo tipo de material que o
pedido, com sinónimos (`app/dominio/tipos.py`): "cilindro de fechadura" não serve para "cilindro pneumático", e um
número igual ("100") nunca chega. Os subtipos são tipos diferentes: um sensor indutivo não serve a quem pede um
capacitivo, ultrassónico, fotoelétrico ou magnético (também com as abreviaturas das lojas, "DET ULT", "SEN CAP"); um
sensor que não diz o subtipo aparece, por confirmar. O tipo é o que o pedido nomeia primeiro ("sensor magnético para
cilindro" é um sensor). Se não sobrar nenhuma, fica "não encontrado" e segue para a pesquisa na Web, se estiver ligada
(também quando o motor falhou). Com a pesquisa na Web desligada e sem nenhum Igual, aparece um aviso (uma
vez por pesquisa) que diz onde se liga: o botão **Web (Exa)**, na barra de cima.

### Unidades e grandezas

Antes de comparar, o pedido e o produto passam para a mesma unidade (`app/dominio/caracteristicas.py`): mm, cm e m;
bar, MPa, kPa e psi; mA, A e kA; V e kV; W e kW; VA e kVA. Vírgula e ponto decimal valem o mesmo ("1.500" são mil e
quinhentos). A coluna "encontrado" mostra o valor na unidade do pedido e como estava escrito: `30 mA (escrito 0,03 A)`,
`145 psi (escrito 10 bar)`. Tolerância: só o ruído das contas, e 2% quando um dos lados está em psi.

Cada grandeza compara-se só consigo mesma, mesmo com a mesma unidade:
- **Corrente nominal, sensibilidade e poder de corte** nunca se comparam entre si. Com rótulo (In, IΔn, Icu, Icn) vale o
  rótulo, em qualquer unidade (`Icu 6000 A` é poder de corte de 6 kA). Sem rótulo: mA é sensibilidade só se o pedido ou
  o produto for um diferencial (fora disso, `fonte 500mA` confere com `0,5 A`); kA é poder de corte; A é corrente.
  Um `0,03 A` sem rótulo num diferencial fica "Por confirmar" como sensibilidade.
- **Inc** (corrente condicional de curto-circuito) é uma grandeza própria, nem Icu nem Icn. Num diferencial, um pedido
  em kA sem rótulo pode confirmar-se com o Inc, e a coluna mostra "(Inc)".
- **Icu e Icn**: um pedido sem rótulo confere com qualquer um e diz qual; um pedido com Icu e um produto só com Icn (ou
  o contrário) fica "Por confirmar". Ics e Icw não se comparam.
- **Descarregadores de sobretensão**: kA não é poder de corte. Imax, Iimp e In comparam-se só com o mesmo rótulo; sem
  rótulo, "Por confirmar", e a coluna mostra o que o produto indica.
- **Tensão, isolamento (Ui) e impulso (Uimp)** não se comparam entre si. Up e Uc não se comparam.
- **Contactores e disjuntores-motor**: a tensão do produto escrita junto a uma potência (`4kW 400V`) nunca dá
  "Não confere", só "Por confirmar". Uma Ue com rótulo só dá "Não confere" se for a única ou se o pedido passar da maior
  indicada (`Ue 400V 690V` e pedido de 500 V: "Por confirmar").
- **Sinais** (`4-20 mA`) são uma designação, não uma corrente. Roscas (G1/4, M12) e secções de cabo (3G2,5) também.
- Um número sem unidade continua "Por confirmar".
- Os números dentro de um código ("6EP1333-2BA20") não são medidas; as designações de roscas e cabos ("G1/4",
  "M12", "3G2,5") leem-se, também dentro de um código (`REGRAS.md`, 3.24).
- **Fontes de alimentação**: a corrente é uma mínima até `fonte_max_vezes` vezes a pedida: confere e mostra o pedido
  ("10 A, pediu 5 A"), depois das que têm o valor exato. Mais do que isso, ou abaixo do pedido, não serve. Num
  disjuntor, diferencial, fusível ou relé térmico, outra corrente não serve (`REGRAS.md`, 3.2).

### Página da loja

Na página do produto, as medidas só se confirmam no que é do próprio produto: o nome, a descrição e a tabela de
características (`texto_do_produto` em `app/extracao/html.py`). Os produtos relacionados, os acessórios, as sugestões, o
carrinho e os menus não contam (ex: na Sonepar, "3RT2016-1BB41 CONTACTOR 24DC" em "Produtos que também podem responder
às suas necessidades" não confirma 24 V DC). Se a página não tiver zonas que se separem, nenhuma medida se confirma
nela: fica "Por confirmar". O texto todo continua a servir para ler a referência e o código da loja.

Num **contactor**, a tensão só se confirma no nome do produto ou na linha da tensão de comando (bobina: "Tensão de
controle: CA 24 V"), nunca na da potência (`4 kW / 400 V`) nem nas dos contactos auxiliares. Se o pedido disser AC ou DC,
essa linha também o tem de dizer. Se o pedido não disser e o produto disser, a dúvida avisa ("Bobina 24 V AC; o pedido
não indica AC ou DC"), sem mudar a confiança. Um disjuntor-motor não tem bobina: a regra não se lhe aplica.

### Fichas técnicas

Depois de comparar, as medidas que ficaram "Por confirmar" procuram-se na ficha técnica (PDF) do produto
(`app/dominio/fichas.py`). Só nos resultados com ficha técnica de um site permitido (não nas opções), com o leitor de
sempre (robots.txt incluído), até 12 páginas e 8 MB, só com o `pypdf`. Cada ficha lida fica guardada 30 dias em
`data\fichas\` (o texto, não o PDF). À espera das fichas, no máximo 8 s; uma ficha que falha não estraga as outras nem
o resultado, e o processo da pesquisa diz porquê.

A ficha só confirma:
- só se usa se tiver escrita a referência exata do produto; uma ficha de vários modelos, ou só imagem, não se usa, e a
  dúvida diz porquê;
- cada valor vem de uma linha com um único rótulo e um único valor dessa grandeza (`Tensão de saída 24 V`). Nas fichas
  Siemens o rótulo está na linha de cima e o valor na linha com "●". Um valor sem rótulo nunca confirma nada;
- se a ficha indicar outro valor, a medida fica "Por confirmar" (nunca "Não confere"), a dúvida começa por
  "Atenção: ..., a ficha técnica indica X" e o resultado fica Falta confirmar;
- se tudo o que faltava confere, Falta confirmar passa a Igual (ou a Muito parecido, se alguma muda);
- **contactores**: a tensão pedida só se confirma na linha da tensão de comando (bobina), nunca nas da tensão de serviço
  (AC-3) nem nas dos contactos auxiliares. Se o pedido disser AC ou DC, a linha também tem de o dizer; se não disser,
  a dúvida avisa como na página ("Bobina 24 V AC; o pedido não indica AC ou DC");
- **poder de corte**: mostra a tensão a que se aplica (`100 kA a 415 V`). Com vários valores e sem a tensão no pedido,
  fica "Por confirmar": se o valor pedido for um deles, a dúvida diz "a ficha técnica tem vários valores conforme a
  tensão (...); indique a tensão", sem "Atenção";
- num resultado Igual, o motivo passa a dizer só o que ainda falta confirmar.

A coluna "encontrado" diz a página e a linha de onde veio: `24 V AC, tensão de comando (ficha técnica, pág. 4: «tensão
de alimentação de comando em CA ● em 50 Hz valor nominal 24 V»)`.

### Pesquisa na Web (Exa)

Quando a base local, os catálogos e as lojas não chegam, o programa pode procurar em sites de fabricantes com a
[Exa](https://exa.ai) (`app/servicos/pesquisa_web.py`). **Vem desligada.** Para a ligar:

1. guardar a chave na variável de ambiente `EXA_API_KEY` (nunca no `config.json`, e nunca aparece nos registos);
2. marcar o botão **Web (Exa)** na barra de cima (ou Pesquisa > **Pesquisa na Web (Exa)**): ligado, fica verde, como o
   **Pronto** do motor. Desmarcado, desliga. Por baixo do botão, uma barra mostra a percentagem do limite do mês já
   gasta (o número exato fica na dica). Fica
   guardado no `config.json`, na secção `"exa"` (`"ativo": true` ou `false`). Lá estão também os sites (por omissão `festo.com`,
   `smc.eu`, `siemens.com` e `telemecaniquesensors.com`) e o limite do mês (`"limite_mensal": 1000`).

Quando se procura:
- primeiro (REGRAS.md 6.8): fase 1, **MRO** (os sites predefinidos); fase 2, **Sem MRO** (os sites extra); e só sem
  um Igual da Exa, a fase 3, o **motor de busca** (a base, as lojas e o motor). Com a Exa desligada só há a fase 3;
- num pedido vago, não se gasta nenhuma pesquisa: o programa diz o que falta indicar, faz a fase 3 e mostra
  **Procurar em MRO**, que conta para o limite.
  Mínimos: racor (forma e medida do tubo ou rosca), tubo (diâmetro exterior), sensor (tipo), fonte (tensão de saída e
  corrente ou potência), eletroválvula (tensão da bobina e rosca ou vias), cilindro (diâmetro e curso) e interruptor
  inversor (aparelhagem de parede ou comutador de fontes). Um pedido com código, com o nome de uma série ou
  com o modelo a que se destina ("fonte para Raspberry Pi 5") nunca fica bloqueado (`app/dominio/essenciais.py`);
- com sites extra, há também **Procurar sem MRO**, que procura só neles. Cada botão faz só a sua fase.

Como se procura (REGRAS.md 7.2 e 7.10):
- no máximo 3 pesquisas por pedido, contando as em inglês, por esta ordem: a) se o pedido diz a marca e ela tem site
  na lista, só esse site; b) os sites dos fabricantes; c) por fim, as lojas obrigatórias; d) os sites extra, com uma
  pesquisa a mais, só se os outros não derem nada que sirva, ou com o botão **Procurar sem MRO**. As lojas da lista e o site de cada
  marca estão no `regras.toml`, na secção `[exa]`. Todas em português; uma em inglês só se sobrar uma pesquisa, a
  seguir à última dos fabricantes;
- a tabela tem uma secção por fase, pela ordem: **Fase 1 · MRO**, **Fase 2 · Sem MRO** (os sites extra) e
  **Fase 3 · Motor de busca**; uma fase sem resultados fica vazia;
- uma pesquisa só poupa a seguinte se tiver dado uma linha comparada (Igual, Falta confirmar com o código ou Muito
  parecido). Uma página de série, uma página que não se leu ou uma linha com o tipo de material por confirmar não
  contam;
- para a Exa vai só o texto do material, os sites e o país (nunca o projeto nem o cliente). A Exa só dá os links;
- as páginas lê-as o programa, com o leitor de sempre (só os sites da lista, com o robots.txt): primeiro as páginas em
  português, depois em inglês, as outras línguas no fim, e o mesmo artigo noutro país só uma vez. Até 5 páginas por
  pesquisa e 20 s por pedido; pára na primeira que dê uma referência exata ou provável;
- a referência tem de estar escrita na página (no nome ou no endereço, e sempre também no texto). Os dados escondidos
  da página (JSON-LD) não contam: nos fabricantes falam às vezes de outro produto. Medidas e fichas técnicas
  confirmam-se como nas lojas, mas só na zona do próprio produto: o texto corta-se nos "produtos relacionados",
  "acessórios", "related products", "clientes também compraram"... Uma página que compara ou lista vários produtos
  (`?MLFB1=...&MLFB2=...`, `/compare/`) nem se abre: fica opção, só com o link;
- uma página de série fica **opção**, com "Página da série; escolha o modelo." (o código nunca se monta). Se a página
  listar as variantes (o código escrito em cada link, como na Festo), abrem-se as páginas de artigo das que têm no
  código o que o pedido diz (a rosca sem a família, "3/8", ou como no código, "G38" para G3/8 e "N38" para 3/8 NPT,
  nunca a de outra família; diâmetros e cursos; "MS" para latão), no máximo 2, e cada
  uma compara-se como um produto: é a página do artigo que confirma (o "3/8" de um código não diz se é G ou NPT). Mais
  de 2 empatadas, ou um artigo que não se lê: ficam opção com o código, "Variante da série; página do artigo não
  lida.", e só se guardam com confirmação. Não se gasta nenhuma pesquisa a mais na Exa: até 2 páginas a mais por
  pedido, dentro dos 20 s. Um PDF (catálogo, folheto, ficha técnica) não é um produto: não aparece, não se descarrega
  e não gasta uma das 5 páginas (a ficha técnica de um produto lê-se a partir da página dele). Uma
  categoria ou uma página que não se leu (só com JavaScript, robots.txt, HTTP 403, certificado) ficam opção, só
  com o link e sem referência, e não se podem guardar. Uma opção de outro material não aparece (fica no **Porquê?**):
  um título que não diz o tipo do pedido nem confirma tudo o que se pede ("Double Knuckle Joint" para "casquilho
  duplo 3/4"), ou, num tipo que a app não conhece, que o diz com outras palavras e nada do que se pede ("CASQUILHO E14
  P/ABAJUR"). Só se esconde com prova: um título que só diz o tipo ("Casquilhos") fica. O tipo também se reconhece
  noutras línguas ("Double nipple" é um casquilho duplo). Exceção: uma página que não se leu com um código no título
  (`6EP1333-2BA20 - Siemens SiePortal`) mostra esse código, com "Código no título; página não verificada"; fica opção,
  acima das alternativas com características diferentes, e guardá-la pede confirmação. O robots.txt e o HTTP 403
  nunca se contornam;
- Nessas linhas, a **Dúvida** começa pelo que confere com o pedido ("Confere: IP65, 30 W. Por confirmar: tripé."), lido no
  título ou na página; o código próprio da loja aparece como "Loja: AB54168" e não se guarda como referência.
- cada linha diz de onde veio, no fornecedor (`Exa · festo.com`), e o **Porquê?** mostra cada pesquisa e cada página.
  Nada entra nas referências validadas sem carregar em **Guardar marcadas**.

Custos e falhas:
- uma pesquisa igual (texto, sites e país) feita há menos de 7 dias não se paga outra vez (`data\exa\cache.json`);
- o resumo mostra `Exa: X de 1000 este mês, neste computador.` No limite, não se chama e aparece um aviso.
  **O contador é de cada PC** (`data\exa\uso.json`): com vários PCs e a mesma chave, o limite real é a soma de todos.
  Conta também por dia, para **Definições > Uso**;
- sem chave, chave recusada, sem créditos, sem rede ou mais de 8 s: um aviso, e a pesquisa continua sem a Exa.

## Funcionalidades

| | |
|---|---|
| Projetos | Cada projeto fica na sua pasta. Os projetos ficam em `Documentos\ArticLab\Projetos`, que o programa cria ao abrir. **Novo projeto** abre o explorador de ficheiros nessa pasta: escolha a pasta da obra, ou crie uma com **Nova pasta**. Escolher a própria pasta dos projetos (ou uma acima dela, como Documentos) pede o nome e cria lá dentro a pasta do projeto. Um projeto também pode ficar noutro sítio (ex: numa pasta de rede): basta escolher essa pasta. A base de dados do programa fica em `<pasta do projeto>\ArticLab\projeto.db`; os orçamentos, as fotos e as exportações abrem nessa pasta. O projeto aberto aparece no botão ao lado dos menus (clicar mostra os outros, por ordem alfabética) e no título da janela; também em **Ficheiro > Projetos**. **Abrir projeto** (`Ctrl+Shift+O`) abre o de uma pasta: uma pasta mudada de nome ou de sítio no explorador volta a abrir-se assim, e uma cópia da pasta passa a ser um projeto à parte. Só o projeto aberto prende a pasta: as dos outros podem mudar de nome com o programa aberto. **Apagar projeto** tira só a base de dados do programa: a pasta e os seus outros ficheiros ficam. Os projetos de antes (em `data\projetos\<id>`) continuam a abrir; **Ficheiro > Mudar o projeto de pasta** passa-os para uma pasta sua. Numa pasta de rede, não abra o mesmo projeto em dois PCs ao mesmo tempo (para isso há a rede local) |
| Pesquisa | Na barra à esquerda, como num chat: em cima o nível (LOW, MEDIUM, HIGH), **Orçamento**, **Foto** e **Opções**; ao meio a conversa; em baixo a caixa de texto e a lupa, que envia (o `Enter` também). Os resultados ficam à direita, com a altura toda; pesquisar com outro separador à frente traz os resultados para a frente. `Ctrl+B` esconde a barra, para os resultados ficarem com a largura toda; arrastar a beira alarga-a |
| Conversa | Sem conversa, só a primeira pergunta, ao centro, com as opções por baixo. O programa pergunta um passo de cada vez e responde-se com um clique. Primeiro o tipo de material (Automação, Elétrico, Mecânico, Pneumático); depois, **com motor**, é ele que decide o que falta perguntar para aquele material (até 6 perguntas num só pedido: medidas, tensão, polos, rosca, norma, marca...), com as opções escritas como as lojas escrevem; o que o pedido já diz não se pergunta. Escrever o que procura (ex: `10 x cilindro Festo`) também começa as perguntas; um código (ex: `5SY4116-7`) pesquisa logo. Todas as perguntas têm **Não sei** e **Outro** (escreve-se a resposta na caixa por baixo); um **Não sei** numa pergunta que decide o resto (ex: que material é) faz o motor perguntar de outra maneira, no máximo 2 pedidos por material. Enganou-se? Clique na resposta já dada (ex: `Elétrico`) para voltar a essa pergunta, ou em **Voltar**; **Recomeçar** (`Ctrl+G`) volta ao início. Nas características e na marca pode escolher várias (cada uma dá uma pesquisa, até 12 de uma vez). No fim mostra o que vai pesquisar, com o nome de cada medida (`cilindro pneumático Festo diâmetro 32 mm curso 100 mm`), para a verificação saber o que é cada número, e só pesquisa ao carregar em **Pesquisar**. Por baixo mostra o que se vai comparar: o tipo de material, o código e as características em grupos (`Tem de ser igual`, `Igual ou superior`, `Pode diferir` com o limite, como `6000 K (± 500 K)`, e os números sem unidade), e avisa quando, só com o tipo ou a marca, os resultados ficam Falta confirmar (`REGRAS.md`, 9.10). Nada do que se escreveu se perde no texto do motor: se ele perde ou muda alguma coisa, pesquisa-se o pedido escrito (9.8). O que o motor deduz e o pedido não diz pergunta-se, com esse valor como opção (`Tensão: 5,1 V? O pedido não o diz.`, 9.9). Um número escrito em **Outro** leva a unidade das opções (`24` com `12V DC` e `24V DC`: `24V DC`, 9.11). Se o pedido foi escrito, as respostas vão depois de ` · ` (`caixa para raspberry pi 5 · Plástico ABS`): as respostas contam como o resto do pedido (`REGRAS.md`, 2.14). **Ver no Google** abre no navegador uma pesquisa normal do Google já com essas especificações (as várias opções juntas com `OR`, com as páginas de Portugal primeiro). O programa não lê esses resultados, e é a pessoa que confirma se a loja entrega em Portugal continental. **Sem motor** (ou se ele falhar: sem quota, sem rede) seguem as perguntas fixas dos materiais habituais, e o que se escreve pesquisa logo. As respostas e os resultados ficam na conversa; o histórico completo fica no separador Histórico. Com uma marca pedida, um produto de outra marca não serve (`REGRAS.md`, 3.2) |
| Todas as opções | Cada pesquisa procura no catálogo completo de todos os sites (feito com o mapa de cada site e mantido em dia em segundo plano) e mostra, a seguir à resposta, **todos os produtos que correspondem ao pedido**, com a confiança **opção** (as alternativas, diferentes do pedido, ficam no fim). Ex: "cabo" dá todos os cabos da Sonepar e da kaiserkraft; "disjuntor 16A" dá todos os disjuntores de 16 A. Um produto cuja referência a loja ainda não mostrou aparece com n/d: clique duas vezes na linha (ou botão direito > **Ler a referência na loja**) e o programa lê-a na página. Um pedido com código não leva opções; a comparação de motores também não. Com um tipo de material conhecido no pedido (ex: cilindro pneumático), as opções de outro tipo escondem-se ("12 opções de outro tipo escondidas", com **Mostrar**), e as que não dizem o tipo vão para o fim. **Filtrar** ajuda a escolher numa lista grande |
| Menus e atalhos | Barra no topo, à esquerda, como no VS Code: **Ficheiro** (novo, abrir, projetos, pasta do projeto, importar orçamento, exportar), **Pesquisa** (nova pesquisa, foto, opções), **Resultados** (guardar, rejeitar, pedidos de preço), **Ver** (separadores, barra da pesquisa, ecrã inteiro), **Definições** (motores, sites, rede local, uso, motor a usar) e **Ajuda**. Atalhos: `Ctrl+N` novo projeto, `Ctrl+Shift+O` abrir projeto, `Ctrl+O` importar orçamento, `Ctrl+E` exportar, `Ctrl+F` nova pesquisa, `Ctrl+G` recomeçar as perguntas, `Ctrl+S` guardar marcadas, `Ctrl+1` a `Ctrl+5` separadores, `Ctrl+Shift+1` a `Ctrl+Shift+3` nível de pesquisa, `Ctrl+B` barra da pesquisa, `F11` ecrã inteiro, `Ctrl+,` Definições, `F1` lista de atalhos. `Alt` abre os menus pelo teclado |
| Ecrã | Abre maximizada; `F11` ecrã inteiro. Cabe em 1278 x 661 (portátil Full HD a 150%), com a primeira pergunta inteira à vista; quando a conversa não cabe, desliza (fica sempre à vista a última mensagem) em vez de esmagar as linhas |
| Mensagens | Os avisos e a resposta da última pesquisa aparecem por cima dos resultados; tudo o que foi dito fica no separador **Histórico** |
| Opções | O botão **Opções** junta comparar motores e procurar sempre nos sites; mostra quantas estão ligadas |
| Motor | Seletor sempre visível na barra superior; com o rato em cima, o modelo, se lê fotos e o motor de reserva (também em **Definições > Motor a usar**). Fallback opcional para o outro motor, com aviso nos resultados |
| Uso | **Definições > Uso**: pedidos e tokens dos motores e pesquisas na Exa, por período e por modelo, contados neste PC. Serve de referência para os limites de cada conta |
| Comparação | Ligue **Opções > Comparar os dois motores**: correm lado a lado, com tempo e custo. O registo e a taxa de acerto ficam no separador **Comparações** |
| Validação | Caixa por linha: **Guardar marcadas** grava as que têm referência; **Rejeitar marcadas** pede o motivo e impede (também no botão direito). A tabela mostra o Resultado como etiqueta de cor, Referência, Descrição, Marca, Preço, Fornecedor e Links (ícones da página e da datasheet, um clique abre); Material pedido e Qtd. aparecem numa lista, Motor ao comparar, e **Colunas** mostra ou esconde as outras (Dúvida também está na dica do resultado e no **Porquê?**). **Filtrar** procura nos resultados. A rejeição impede que voltem a ser sugeridas neste projeto; nos outros aparecem no fim, com a nota. Uma linha sem código (página que não se leu) guarda-se com **Guardar, escrevendo a referência...**: escreve-se o código visto na página; rejeita-se pelo link. No botão direito, **Rejeitar** pede o motivo (outro modelo ou versão, outro material, outra medida, não é o produto pedido, outro motivo); fica na base de dados e, se o pedido já está na avaliação, entra no caso como errada |
| orçamento.txt | Uma linha por material. Quantidade opcional: `10 x tubo 12 mm`, `disjuntor 16A ; 4`, `tubo - 3 un`, `1.000 x abraçadeira`. Medidas não são quantidades (`3x2,5 cabo RV-K`). Linhas iguais juntam-se, com as quantidades somadas. Guardar uma referência que já estava no projeto soma as quantidades (a não ser que seja o mesmo pedido com a mesma quantidade) e avisa; corrige-se no separador **Base de dados** |
| Fotos | Último recurso: só fica ativo depois de uma pesquisa falhar e se o motor tiver visão. A descrição da foto volta à pesquisa normal |
| Pedidos | Separador **Pedidos a fornecedores**: um rascunho de email por fornecedor para os itens validados sem preço. Só copiar, nunca enviar |
| Exportação | Excel, CSV (`;`, abre no Excel PT) e PDF |
| Rede local | Descoberta mDNS e sincronização por timestamp (last-writer-wins). Pedidos autenticados por HMAC. Sem servidor nem cloud |

Os prompts estão em `prompts\*.txt` e são iguais para os dois motores. Pode editá-los.

## Módulos (arquitetura)

Cada parte é um módulo independente; a pesquisa só os coordena. Dependências: `ui` usa `servicos`, e ambas usam `dominio`;
`fontes`, `llm`, `dados` e `sync` cumprem as interfaces de `dominio/portas.py`. Os testes da área `dependencias` verificam-no.

| Módulo | Faz |
|---|---|
| `app/dominio/` | Regras e tipos, sem acesso a ficheiros nem à internet: `regras.py` (nunca inventar códigos; o resultado de cada linha e a ordem, pelas secções 4 e 5 do `REGRAS.md`), `parametros.py` (os números do `regras.toml`), `confirmacao.py` (preço, marca e descrição têm de estar na página), `caracteristicas.py` (o que o pedido exige e o produto diz: corrente, tensão, polos, curva, cor, medidas, marca; o que contradiz e o que falta confirmar), `medidas.py` e `texto.py` (escrita dos pedidos, códigos no pedido, marca pelo código), `tipos.py` (o tipo de material do pedido e do produto, com sinónimos), `modelos.py` (tipos de dados), `portas.py` (o que uma fonte, um motor ou uma base têm de saber fazer). |
| `app/fontes/` | **Um módulo por site.** `base.py` define o contrato (pesquisar, ler produto, catálogo, listagens de categoria) e a `Fonte` genérica, que serve qualquer site; `sonepar.py`, `kaiserkraft.py` e `unis.py` só têm o que é de cada site. Novo site com regras próprias = novo ficheiro + 1 linha em `MODULOS` (`fontes/registo.py`). |
| `app/dados/catalogo_db.py` | **Índice local do catálogo de cada site** (`data/catalogos/<domínio>.db`): encontra o artigo a partir de palavras, com medidas (16a, 30ma, 2p, 2,5 mm2), secções e tipos de cabo (3G2,5, H07V-K), curvas e abreviaturas das lojas. Mantém-se em dia sozinho, em segundo plano (ver abaixo). |
| `app/infra/robots.py` | Regras do `robots.txt` (RFC 9309, com `*` e `$`): o que cada site pede aos programas que não leiam. |
| `app/infra/http.py` | Acesso à internet: só domínios permitidos, robots.txt, pausas, repetições. |
| `app/fontes/leitor.py` | Pesquisa nos sites e memória de páginas. |
| `main.py` | Arranque, e o único sítio que liga os serviços às implementações (`ligacoes`, `definicoes`), indica as pastas à interface e começa o registo. |
| `app/extracao/html.py` | Lê o HTML: lista de resultados, dados schema.org, texto e PDFs, e à parte o texto só do produto (nome, descrição, características), onde se confirmam as medidas. |
| `app/extracao/referencias.py` | Lê referência de fabricante, marca e datasheet das páginas, sem IA, e ordena os candidatos. Se a página não mostrar a referência, procura-a na ficha técnica (só com rótulo, ou se for o mesmo código do nome/endereço). |
| `app/extracao/pdf.py` | Texto das fichas técnicas em PDF: para a referência, até 3 páginas; para confirmar as medidas, até 12 páginas, só com o `pypdf`. |
| `app/dominio/fichas.py` | O que a ficha técnica confirma das medidas por confirmar (rótulos, linhas, tensão de comando, poder de corte). |
| `app/infra/cache_fichas.py` | Fichas técnicas já lidas, guardadas 30 dias em `data\fichas\`. |
| `app/servicos/pesquisa_web.py` | Pesquisa na Web (Exa): as pesquisas, as páginas lidas, os limites de tempo e o que fica opção. |
| `app/dominio/tradutor.py` | O vocabulário técnico em português, inglês e espanhol, num só sítio: o produto de uma página em inglês ou espanhol lido em português (o pedido é sempre em português; o texto original fica, e é o que se mostra), o pedido em inglês para a Exa, as palavras do pedido noutras línguas (latão = brass = latón), os sinónimos e como se escreve cada tipo de material noutras línguas. Uma palavra nova entra aqui. |
| `app/dominio/descoberta_web.py`, `app/dominio/essenciais.py` | Quando se procura na Web, as línguas e a ordem dos links, o que se lê de uma página de fabricante; o mínimo que cada material tem de dizer. |
| `app/fontes/exa.py`, `app/fontes/fabricantes.py` | O pedido à Exa (chave em `EXA_API_KEY`) e a leitura das páginas de fabricantes; a marca e o tipo de página (artigo, série, categoria) de cada site. |
| `app/infra/uso_exa.py` | Pesquisas na Web guardadas 7 dias e o contador do mês e de cada dia, neste PC (`data\exa\`). |
| `app/infra/uso_motores.py` | Pedidos aos motores (com os tokens) e pesquisas feitas, por dia e por modelo, neste PC (`data\motores\uso.json`). |
| `app/servicos/uso.py` | O resumo da página **Uso**: somas por período (hoje, 7 dias, este mês, mês passado) e por modelo. |
| `app/llm/` | Motores (Claude, compatível OpenAI). |
| `app/dominio/niveis.py` | O que muda em LOW, MEDIUM e HIGH (só dados: para afinar um nível basta mexer aqui). |
| `app/servicos/pesquisa.py` | Coordena: base local → catálogo/site → (motor) → resultados. |
| `app/servicos/questionario.py` e `app/dominio/questionario.py` | As perguntas antes de pesquisar: o pedido ao motor (`prompts\questionario.txt`), a validação da resposta, o guião e o texto a pesquisar. |
| `app/dados/projeto_db.py` | Base de dados de cada projeto, na pasta dele (`data/projetos/pastas.json` diz onde está cada um). Só a do projeto em uso fica aberta. Uma estragada não impede de usar as outras. |
| `app/dados/copias.py` | Cópias de segurança dos projetos: quando fazer, quantas guardar, repor uma base estragada. |
| `app/infra/ficheiros.py` | Gravar sem deixar ficheiros a meio: escreve ao lado e troca de uma vez. |
| `app/infra/config.py`, `segredos.py` | Definições (`config.json`) e, encriptados, as chaves e o token da rede local. |
| `app/infra/logs.py` | Registo de erros e métricas: ficheiro, máscara de chaves e exceções não tratadas. |
| `app/servicos/projetos.py` | Projetos: listar, criar numa pasta, abrir o de uma pasta, mudar de pasta, mudar o nome, apagar e chegar aos dados de cada um. |
| `app/servicos/definicoes.py` | Guardar definições e chaves, escolher o motor, testes de ligação, rede local e o uso. |
| `app/servicos/` (`orcamento.py`, `validacao.py`, `pedidos.py`, `exportacao.py`) | orçamento.txt, validar e rejeitar, rascunhos, exportação. |
| `app/sync/` | `catalogo.py`: quando atualizar e completar o índice de cada site. `lan.py`: rede local. |
| `app/ui/familias.py` | Perguntas da conversa: tipos, materiais e as suas medidas, requisitos e marcas (só dados; para juntar um material novo basta acrescentar aqui). |
| `app/ui/conversa.py` | A conversa da pesquisa: o guião (decide a próxima pergunta) e o painel (perguntas, respostas, resumo). |
| `app/fontes/navegador.py` | O endereço da pesquisa normal no Google do botão **Ver no Google** (o programa nunca lê os resultados). |
| `app/ui/instancia.py` | Uma só janela: um cadeado (`data/programa.lock`) e um canal local, por onde o segundo arranque pede à janela aberta que venha para a frente. |
| `app/ui/` | Interface (`main_window.py`: janela, menus, atalhos e projetos; `project_view.py`: a pesquisa à esquerda e os separadores à direita; `conversa.py`: a conversa da pesquisa, com as perguntas uma de cada vez; `nivel.py`: os botões LOW, MEDIUM e HIGH). |

Sonepar: o catálogo vem do mapa do site público (cerca de 124 mil produtos, ~15 s na 1.ª vez). O mapa abrevia os nomes
e ainda lista produtos que já não existem; por isso a app lê também as listagens das categorias dos melhores
candidatos, 3 páginas de cada vez: em LOW e MEDIUM depois de mostrar os resultados, em segundo plano (até 20 s, e pára
se começar outra pesquisa); em HIGH antes de responder (até 8 s). As listagens trazem o nome completo, a marca
e a referência do fabricante. Uma categoria lida até ao fim fica válida uma semana, e os produtos que não aparecem
nela deixam de ser sugeridos.

**Catálogos em dia, como num motor de busca** (`app/sync/catalogo.py`, `app/servicos/indices.py`): com o programa
aberto, 30 s depois de abrir, um varrimento em segundo plano refaz a lista de cada site quando tem mais de uma semana e
lê as listagens de **todas** as categorias, uma página de cada vez com uma pausa de 1 s (primeiro as nunca lidas;
depois cada uma volta a ler-se uma vez por mês). Assim a referência e a marca de cada produto ficam guardadas mesmo nas
categorias nunca pesquisadas. Pára sempre que há uma pesquisa a decorrer, e a pesquisa nunca espera por ele: usa o
índice que houver, e só espera que se refaça se estiver vazio ou ninguém o tiver atualizado há 4 semanas. Na Sonepar
são cerca de 5 200 páginas, umas 3 a 4 horas de programa aberto da primeira vez. O que já está guardado vê-se em
**Definições > Catálogos dos sites…**.

Na ordem do catálogo, o que se pede (a primeira palavra do pedido que não é medida nem marca, ex: "fonte") vale o dobro,
como as medidas: uma fonte Siemens sem a tensão no nome fica à frente de um telerruptor de 230 V.

## Cópias de segurança e ficheiros estragados

Cada projeto é copiado para `data\copias\<id do projeto>\<dia>.db` quando mudou: ao abrir o programa, de hora a hora e ao
fechar. A cópia do dia vai sendo atualizada; ficam as dos últimos 7 dias em que o projeto mudou. Ao apagar um projeto, as
cópias dele ficam mais 30 dias.

- **Projeto estragado** (ex: falha de luz): ao abrir, é trocado pela cópia mais recente que esteja boa, com um aviso. O
  ficheiro estragado fica ao lado, em `projeto.estragada.db`. Com a rede local ligada, o que faltar vem dos outros PCs. Sem
  cópia, o projeto não aparece e há um aviso; os outros funcionam na mesma.
- **`config.json` estragado**: são usadas as definições da última vez que o programa abriu bem
  (`data\config.anterior.json`), com um aviso. O ficheiro estragado fica em `data\config.estragado.json`.
- **Voltar a um dia anterior**, ou recuperar um projeto apagado: com o programa fechado, copie o ficheiro desse dia para
  `<pasta do projeto>\ArticLab\projeto.db` (nos projetos de antes, `data\projetos\<id do projeto>\projeto.db`; se a
  pasta já não existir, crie-a) e abra-o com **Ficheiro > Abrir projeto**.

As cópias estão no mesmo disco. Para se proteger da perda do PC, copie de vez em quando para outro sítio a pasta `data` e
as pastas dos projetos (cada uma leva o seu projeto, na subpasta `ArticLab`). As chaves (`chave_*.bin`) só funcionam nesta
conta do Windows: noutro PC, volte a escrevê-las.

## Registo de erros e métricas

Fica em `data\logs\articlab.log`, só neste PC (a pasta `data` não vai para o Git). Ao chegar a 5 MB passa a
`articlab.log.1`, e assim por diante: 5 ficheiros no total, no máximo 25 MB. Pode apagá-los com o programa fechado.

| Linha | Contém |
|---|---|
| `pesquisa` | Uma por material: `id`, nível, material (até 80 caracteres), tempo total, do motor e do resto (`web`), modelo, `fallback`, `falhou`, tokens de entrada e de saída (`tin`, `tout`), custo estimado em USD, número de fontes e confiança do primeiro resultado (ou `erro`) |
| `motor` | Uma por tentativa: `id` da pesquisa, modelo, tempo, tokens, tipo de erro e código HTTP. As repetições e o modelo de reserva têm a sua linha, porque também contam para a quota. No Claude é uma por pedido: as repetições são feitas pela biblioteca |
| Erros | Exceções, tratadas ou não, com o sítio do código onde aconteceram |

`-` quer dizer que não se aplica ou não se sabe (ex: sem preços nas Definições não há custo). `web` é o tempo em que não se
esteve à espera do motor; parte da leitura dos sites acontece enquanto o motor pensa. `fallback=sim` quer dizer que
respondeu o outro motor; o uso do modelo de reserva vê-se em `modelo`. `falhou=sim` quer dizer que nenhum motor
analisou as páginas: o resultado, se houver, foi lido sem motor.

Os pedidos ao motor (com os tokens) e as pesquisas contam-se também em `data\motores\uso.json`, só com números e o nome
do modelo, para **Definições > Uso**.

**Contém os materiais pesquisados**: tenha isso em conta antes de enviar o ficheiro a alguém. Não contém chaves, cabeçalhos
de autorização, páginas, respostas dos motores nem as mensagens de erro deles. Uma máscara tapa ainda o que pareça uma
chave, mas é só uma segurança extra. Se não for possível escrever o ficheiro, o programa funciona na mesma.

## Avaliação da pesquisa

Para medir se uma mudança melhora a pesquisa: `avaliacao\avaliacao.csv` tem pedidos com a referência certa conhecida
(vai para o Git: só a descrição do material e a referência, nunca clientes nem preços). Colunas: `pedido`,
`referencia_certa` (várias separadas por `;`, ou `nenhuma` quando não há produto que sirva), `notas` e `reservado`
(`sim` ou `não`). Os reservados não servem para afinar as regras: no relatório aparecem só em percentagem.
Um pedido sem resposta gravada aparece como "sem resposta gravada; corra --atualizar" e não conta como "não
encontrou" nem como "piorou".

Para juntar um caso: na tabela de resultados, botão direito numa linha, **Juntar à avaliação** (logo a seguir a
**Guardar esta referência**). Um pedido que já lá está ganha mais uma referência certa. Vai só o pedido inicial, sem as respostas às perguntas. As rejeitadas com motivo desse pedido entram na coluna `erradas` (`REF | motivo`), as de antes e as de depois de o juntar (a ordem dos cliques não conta), e a avaliação conta quantas vezes uma aparece à frente da certa.

```powershell
.venv\Scripts\python.exe scripts\avaliar.py              # com as respostas gravadas: sem rede nem créditos
.venv\Scripts\python.exe scripts\avaliar.py --atualizar  # vai à rede só pelo que falta (casos novos) e grava (gasta créditos da Exa)
.venv\Scripts\python.exe scripts\avaliar.py --refazer    # volta a pedir tudo à rede (os sites mudaram)
.venv\Scripts\python.exe scripts\avaliar.py --casos outro.csv
.venv\Scripts\python.exe scripts\avaliar.py --modo comparar  # só lojas, só Exa e as duas, numa tabela
```

Com `--modo` escolhe-se onde se pesquisa: `ambas` (como na app, o habitual), `lojas` (sem a Exa), `exa` (só a pesquisa
na Web) ou `comparar` (os três, numa tabela com o que cada um acertou, as pesquisas da Exa e os pedidos aos sites). Um
modo que ainda não correu com `--atualizar` não tem as respostas gravadas: a primeira vez é `--modo comparar --atualizar`.

Cada caso pesquisa-se sem motor e sem a base local, com a pesquisa na Web ligada (e o que o botão **Procurar também
na web** daria). Conta a certa em 1.º (separando "certa e verificada" de "encontrada, página não verificada", quando o código
só está no título de uma página que não se leu), a certa nas 5 primeiras, não encontrou e **errado com confiança** (um
"provável" ou "exato" que não é a certa), que tem de ser 0. Cada erro diz a causa: não encontrou, ordem, nível ou
leitura da página. As respostas ficam em `data\avaliacao\cache` (sem as chaves; nunca as de 401, 402, 429 e 5xx), e a
avaliação anterior em `data\avaliacao\ultima.json`, para dizer o que melhorou e o que piorou. As pesquisas na Exa da
avaliação não entram no contador da app; o resumo de cada modo diz quantas foram à rede (só essas gastam créditos).

## Testes

```powershell
scripts\correr_testes.bat rapida              # nível 1: só as regras da pesquisa (~170 casos, sem janelas)
scripts\correr_testes.bat regras              # nível 2: um grupo (regras, pesquisa, interface ou dados)
scripts\correr_testes.bat interface escrita   # grupos e áreas juntos (as áreas em baixo)
scripts\correr_testes.bat                     # nível 3: todos
scripts\correr_testes.bat falhados            # só os que falharam da última vez (junta-se a outros nomes)
scripts\correr_testes.bat -x                  # para no primeiro erro (aceita opções do pytest)
```

A bateria tem três níveis, para não esperar pelos testes todos a cada mudança:

| Nível | Corre | Quando |
|---|---|---|
| 1. `rapida` | As áreas que só testam regras do `REGRAS.md`: `caracteristicas`, `regras`, `texto`, `leituras`, `resultado`, `fases`, `fontes_pode_servir`, `regras_ficheiro`, `referencia_certa`, `tradutor` | A cada mudança |
| 2. Grupo | O grupo do que mudou e as áreas dos testes novos (cada grupo tem 400 testes no máximo; passando, divide-se) | Quando se muda essa parte |
| 3. Todos | A bateria toda | Mudança nas regras do domínio (`app/dominio`), mudança grande, antes de cada commit |

Depois de uma correção, `falhados` corre só o que falhou da última vez. A memória do pytest fica em
`%LOCALAPPDATA%\ArticLab\pytest_cache`, fora da pasta do projeto.

| Grupo | Áreas |
|---|---|
| `regras` | `caracteristicas`, `regras`, `texto`, `fase2_comparacao`, `referencia_certa`, `codigos`, `tipos`, `escrita`, `fichas`, `paginas`, `confirmacao`, `fontes_pode_servir`, `regras_ficheiro`, `leituras`, `resultado`, `tradutor` |
| `pesquisa` | `fase1_pesquisa`, `exa`, `catalogo_fontes`, `robustez`, `local_confirmado`, `opcoes`, `niveis`, `motor_falha`, `motor_pausa`, `avisos_motor`, `teste_ligacao`, `servicos`, `avaliacao` |
| `interface` | `ui`, `janela`, `tabela`, `conversa`, `pesquisa_guiada`, `questionario`, `instancia_unica`, `historico` |
| `dados` | `copias`, `fase3_validacao_bd`, `fase4_orcamento_emails`, `fase5_fotos`, `fase6_sync`, `logs`, `uso`, `arquitetura`, `dependencias` |

939 testes, todos em `scripts\testes\test_articlab.py`, com os sites e motores falsos que usam. O ficheiro está dividido
por áreas, e o nome de cada teste começa pela área (`test_<área>__…`), por isso `correr_testes.bat niveis` corre só essa:

| Área | Testa |
|---|---|
| `fase1_pesquisa` a `fase6_sync` | Pesquisa, comparação, validação e base de dados, orçamento e emails, fotos, rede local |
| `catalogo_fontes`, `robustez` | Catálogo e módulo da Sonepar; falhas de rede e memória de páginas |
| `avisos_motor`, `motor_falha`, `niveis` | Mensagens e limites dos motores; falha a meio da pesquisa; LOW, MEDIUM e HIGH |
| `copias` | Definições e projetos estragados, cópias de segurança e reposição |
| `confirmacao`, `local_confirmado` | Preço, marca e descrição confirmados na página; referências guardadas confirmadas na loja |
| `paginas`, `fichas`, `fontes_pode_servir` | Medidas só no que é do produto na página da loja (excertos da página real da Sonepar) e na ficha técnica (excertos de fichas reais); fontes com mais corrente que servem |
| `regras_ficheiro`, `leituras`, `resultado` | O `regras.toml` e a tabela do `REGRAS.md`; as leituras da versão 3 (temperatura, cor da luz, altura, máximos, intervalos, opções, marcas antigas, estado do produto); os resultados, a ordem e os exemplos obrigatórios (secções 4, 5 e 11) |
| `ui`, `janela`, `tabela`, `pesquisa_guiada`, `conversa`, `instancia_unica`, `historico`, `teste_ligacao` | Interface, ecrãs de portátil, menus, tabela de resultados, histórico por dias, uma só janela, testes de ligação e arranque rápido |
| `motor_pausa`, `opcoes` | Motor sobrecarregado: limites de tempo, dois 503 seguidos, pausa de 5 minutos e "Tentar agora"; opções do catálogo por tipo de material |
| `codigos`, `tipos`, `questionario` | Códigos-modelo, código diferente do pedido e variantes; o tipo de material sem motor; o que o pedido já diz não se pergunta |
| `exa` | Pesquisa na Web com uma Exa e sites de fabricantes falsos: quando se chama, pedido vago, línguas, páginas, séries, cache, limite do mês e falhas (nunca chamam a Exa) |
| `fases` | As três fases da pesquisa (REGRAS.md 6.8): MRO, sem MRO e o motor de busca por fim; secções e linhas guardadas com a ordem antiga |
| `referencia_certa` | A referência certa só pela descrição: zona do produto, nível pelas características, ordem, subtipos, saída/contacto/fios/cabo, gamas, código no título, marcas (erros só a partir de 6 letras), LOW sem motor primeiro, Exa desligada, vários que servem ficam Igual, palavras do pedido que nenhuma regra lê (casos reais: sensor Telemecanique e fonte Siemens PSU100S) |
| `tradutor` | O vocabulário em português, inglês e espanhol: a pesquisa em inglês, as palavras e os tipos comparados noutras línguas, tudo num só módulo |
| `escrita` | Números por extenso, milímetros quadrados, palavras mal escritas: sugestões, pergunta na conversa e na janela |
| `avaliacao` | Casos da avaliação, contas e causas dos erros (Igual errado e Certa excluída têm de ser 0), reservados, comparação com a anterior, respostas gravadas, "Juntar à avaliação" |
| `arquitetura`, `dependencias`, `servicos`, `logs` | Camadas e as suas dependências, serviços, registo de erros e métricas |
| `uso` | A página **Uso**: pedidos e tokens por dia e por modelo, pesquisas na Exa por dia, somas por período, o limite por dia de cada modelo (no dia da Califórnia), as sobrecargas por faixa de horas, ficheiros estragados e sem disco, e que os testes nunca contam no uso verdadeiro |

Usam sites e motores simulados, por isso não gastam créditos nem precisam de rede. Um teste é instável:
`test_avisos_motor__time_limit_covers_the_retries` mede tempos reais num servidor local, e cada pedido ao motor abre
uma ligação nova (cerca de 0,35 s), o que às vezes passa o limite do teste.

## Sites testados

| Site | Estado |
|---|---|
| loja.sonepar.pt | ✔ Pesquisa e páginas de produto (ref. fabricante, GTIN, especificações, ficha técnica). **Preços só com login**: os itens validados sem preço entram nos rascunhos de email. A pesquisa do site faz "OU" entre palavras e não ordena por relevância, por isso funciona melhor por código ou com termos curtos |
| kaiserkraft.pt | ✔ Módulo próprio. O site pede aos programas que não usem a pesquisa, por isso procura-se no catálogo guardado no PC (mapa do site, cerca de 16 800 produtos, atualizado uma vez por semana). **Preços sem IVA.** A referência é o número de artigo da loja, porque ela não publica a do fabricante. Só se pesquisa por palavras, não por código |
| unisgroup.com | ✔ Módulo próprio: peças de automação (Siemens, Fanuc, Schneider, Baumuller…), cerca de 14 500 referências. **A maioria é recondicionada**, o que aparece na descrição e na dúvida. **Preços sem IVA.** O site pede aos programas que não usem a pesquisa, por isso procura-se no catálogo guardado no PC. Só se pesquisa por código completo, que pode vir no meio do pedido |
| efapel.pt, legrand.pt | ✔ Sites de fabricante |
| mauser.pt, leroymerlin.pt | ✖ Recusam pedidos automáticos (HTTP 403) |
| es.rubix.com | ✖ Recusa pedidos automáticos (HTTP 403), até na página inicial e no mapa do site, e o `robots.txt` pede que não se use a pesquisa |
| pt.rs-online.com, es.rs-online.com | ✖ O `robots.txt` pede que não se use a pesquisa, e as páginas de produto recusam pedidos automáticos (HTTP 403) |
| manutan.pt | ✖ O `robots.txt` pede que não se use a pesquisa, e as páginas de produto respondem com um captcha anti-robô (noutro domínio, que o leitor recusa). Entra só na Exa: os links ficam Falta confirmar |
| vwr.com (avantorsciences.com) | ✖ O `robots.txt` pede que não se use a pesquisa, as páginas só mostram o conteúdo com JavaScript e o mapa do site não lista produtos. Entra só na Exa: os links ficam Falta confirmar |
| dexis-iberica.com, satherm.com, one-mrosupply.com, Rubix | ✖ Sem loja online (compra por contacto ou cotação): não se pesquisam |

Na Exa (7.1), as lojas são pt.rs-online.com, es.rs-online.com, manutan.pt, kaiserkraft.pt, vwr.com, avantorsciences.com, unisgroup.com e
loja.sonepar.pt (regras.toml, [exa] lojas); pesquisam-se todas juntas, numa só pesquisa, depois dos fabricantes.
São a lista obrigatória. Os sites extra (hoje mauser.pt) juntam-se e tiram-se em **Definições > Sites permitidos** e
são a fase 3 da pesquisa (REGRAS.md 6.8). Para juntar uma loja obrigatória, escreva o domínio no `regras.toml`, em
"lojas", e volte a abrir a app. Para a tirar, apague-a também em `config.json` (exa > sites): um site que só lá esteja
conta como fabricante.

## Limitações conhecidas

- **Sites com proteção anti-robô** (Cloudflare, etc.) ou que só mostram produtos com JavaScript **não podem
  ser pesquisados**. Exemplos testados: mauser.pt, pt.rs-online.com, es.rubix.com e leroymerlin.pt devolvem HTTP 403.
  Sites de fabricantes como efapel.pt e legrand.pt funcionam. A app mostra um aviso por site quando é
  recusada.
- A pesquisa local por semelhança é lexical (n-gramas), não semântica: "disjuntor" não encontra "MCB".
- O custo do Claude é estimado pelos tokens e pelos preços nas Definições. No OpenRouter é usado o custo
  real devolvido pela API.
- Para Claude Opus 5.5 / Sonnet 5.5 a app pede à API o *fallback* automático de modelo em caso de recusa
  por política (`fallbacks: "default"`).
