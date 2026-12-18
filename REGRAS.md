# Regras de pesquisa do ArticLab

Versão 3, de 17/12/2026. **As regras estão fechadas:** uma regra só muda com o acordo do utilizador, e a mudança entra
aqui na mesma alteração do código. Este documento é a fonte única das regras de pesquisa: se outro texto (README,
comentários no código, versões anteriores) disser outra coisa, vale este. As regras estão por ordem de prioridade:
quando duas chocam, vale a que está mais acima.

**Números e listas:** estão só no ficheiro editável `regras.toml` e aqui aparecem pelo nome (ex.: `cor_da_luz_k`). A
tabela do fim mostra os valores atuais e é gerada a partir do ficheiro pelo `scripts\regras.py`. O limite mensal da Exa
fica no `config.json`.

**Testes:** cada teste de uma regra de pesquisa diz o número da regra que prova ("regra 3.11"). O `scripts\regras.py`
lista as regras que ainda não têm teste.

## Objetivo

A partir de uma descrição, devolver um produto **igual ou muito parecido**, e dizer sempre o que falta confirmar ou o
que muda.

O ArticLab recebe um pedido de material elétrico, de automação ou pneumático (ex.: "disjuntor 1P 16A curva C",
"eletroválvula Festo 2/2 vias G3/8 latão", ou só um código, "5SY4116-7") e devolve a referência do fabricante, o código
da loja, a marca, o fornecedor, a descrição, o preço, a ficha técnica, o link e o resultado: **Igual**, **Falta
confirmar** ou **Muito parecido**. O que não serve fica fora da tabela, em "N excluídos: ver", com o motivo. Procura na
base de referências validadas, nas lojas configuradas (loja.sonepar.pt, unisgroup.com, kaiserkraft.pt) e, com a Exa, em
sites de fabricantes. Pode usar um motor de linguagem (Claude, OpenAI ou compatível), mas funciona sem ele, e o motor
nunca decide o resultado.

Se fores um assistente a ler isto: aplica as regras pela ordem em que aparecem. Nunca relaxes uma regra da secção 1
para conseguir dar uma resposta.

---

## 1. Regras invioláveis (verdade e segurança)

1.1 **Nunca inventar uma referência.** Só vale um código escrito, letra a letra e como termo inteiro, numa fonte
consultada: uma página de um site permitido ou a base de referências validadas. Um código que o motor propõe, ou que
alguém conhece de memória, serve só para pesquisar.

1.2 **Nunca montar um código.** Um código com campos vazios ou genéricos ("DSBC-32- -PPVA-N3", "...", "xx", "□") é um
modelo ou uma série, nunca uma referência. Numa página de série só se abrem os códigos que lá estão escritos.

1.3 **Sem confirmação, "não encontrado".** É melhor não responder do que responder errado.

1.4 **Só sites permitidos:** as lojas configuradas e os sites de fabricantes da lista da Exa. Qualquer outro domínio é
bloqueado, também quando se chega lá por redirecionamento. A única exceção é o botão "Procurar em toda a web" (6.7), e
só para os sites que essa pesquisa devolver. Links e fichas técnicas só ficam se estiverem na fonte.

1.5 **O robots.txt e o HTTP 403 nunca se contornam.** Há uma pausa entre pedidos ao mesmo site.

1.6 **Preço, marca e descrição só se estiverem na fonte.** O preço tem de lá estar com a moeda (numa lista de
resultados, na linha desse produto). O que não se confirma retira-se, com aviso na dúvida. Uma descrição com medidas que
a página não mostra troca-se pelo nome que a loja dá ao produto.

1.7 **Código da loja e código do fabricante são campos diferentes.** O código da loja ("Código Sonepar", "Código RS",
SKU) nunca se mostra como referência do fabricante, nem o contrário. Numa página da Web sem referência, a coluna Referência
mostra "Loja: AB54168", e a dúvida diz que não é a do fabricante.

1.8 **O motor propõe termos e escolhe fontes, mas não decide o resultado.** O resultado vem só das regras das secções
3 e 4.

1.9 **Nada entra nas referências validadas sem o utilizador carregar em Guardar.** Uma referência rejeitada num projeto
nunca volta a ser sugerida nele.

1.10 **Para fora (Exa, motor) só vai o texto do material**, nunca o projeto, o cliente ou o preço. As chaves ficam em
variáveis de ambiente, nunca em ficheiros nem nos registos.

---

## 2. Perceber o pedido

2.1 O pedido lê-se como se fala: os números por extenso antes de uma unidade passam a algarismos ("dezasseis amperes" =
16 A, "vinte e quatro volts" = 24 V, "dois e meio milímetros quadrados" = 2,5 mm2). Sem unidade não se mexe ("um
disjuntor").

2.2 Um código no pedido ("5SY4116", "6ES7 138-4CA00-0AA0") procura-se pelo código. Se nenhum site o tem como referência
de um produto, procura-se também pelas outras palavras do pedido. Um "código" que nenhum produto tem como referência,
mas que aparece no nome de produtos ("PSU100S", "S7-1200"), é uma gama (2.3).

2.3 Uma gama ou série ("gama SITOP PSU100S", "série S7-1200") não é uma referência: compara-se como gama, flexível só
dentro da mesma marca (3.2). A marca da gama é a dos produtos que a têm no nome: um produto de outra marca não confere;
sem se saber a marca da gama, fica por confirmar.

2.4 O tipo de material é o que o pedido nomeia primeiro ("sensor magnético para cilindro" é um sensor). Um tipo nomeado
como destino ("para fonte de alimentação", "para sensor") não diz o que o produto é.

2.5 Palavras sem valor técnico ("preciso", "urgente", "orçamento", "cliente", "obra") não são características. "Para"
seguido de um lugar ou de um uso ("para o quadro", "para uso exterior", "para a obra") não conta. "Para" seguido de um
produto, modelo ou série ("caixa para Raspberry Pi 5", "bobina para MN1H") é a característica fixa "compatível com"
(3.2). Os lugares e usos estão numa lista do `regras.toml`; fora dela, conta como produto o que tiver um tipo de
material, uma marca ou um modelo com algarismos. Se a zona do produto se leu e nem o nome nem ela dizem nenhuma das
palavras desse produto ("raspberry"; as respostas às perguntas, depois de " · ", não contam), não confere: é outro produto (Não serve, 4.1). Só com o nome (a página não se
leu), fica por confirmar.

2.6 Uma palavra que parece um erro de escrita de uma palavra conhecida (marca, tipo de material, glossário) faz uma
pergunta antes de pesquisar: 'Não reconheço "Fetso". Queria dizer Festo?', no máximo `perguntas_de_escrita` por pedido.
Num orçamento com várias linhas não se pergunta: a sugestão vai para a dúvida ("Fetso (será Festo?)").

2.7 As marcas reconhecem-se com pequenos erros ("Telemecanqiue", "Shneider"), só as de `marca_letras` ou mais letras.
Uma marca vista num catálogo cuja primeira palavra é uma palavra comum (está no nome de `marca_palavra_comum` ou mais
produtos de outras marcas, como "LED" de "Led Group") não se reconhece por essa palavra: "projetor LED" não pede a
marca Led Group.

2.8 Uma versão é um nome seguido de um número sem unidade ("Raspberry Pi 5", "cat 6"). O mesmo nome com outro número
("RPI4", "Pi3A+") é outro modelo.

2.9 Unidades: antes de comparar, tudo passa à mesma unidade (mm, cm, m; bar, MPa, kPa, psi; mA, A, kA; V, kV; W, kW;
VA, kVA). Vírgula e ponto decimal valem o mesmo ("1.500" é mil e quinhentos). Tolerância das medidas fixas: só o
arredondamento das contas, e `tolerancia_psi_pct` quando um dos lados está em psi.

2.10 Medida ambígua: pergunta-se ("tripé 1,5m": a altura ou o cabo?). Uma medida é ambígua quando o tipo de material tem
mais de uma medida de comprimento na lista do `regras.toml` (tripé: altura e cabo). Os tipos sem lista não perguntam
("calha 1 m").

2.11 Nunca se pergunta o que o pedido já diz.

2.12 Pedido vago: nos materiais com mínimos não se gasta a Exa sem eles, e diz-se o que falta indicar. Mínimos: racor
(forma e medida do tubo ou rosca), tubo (diâmetro exterior), sensor (tipo), fonte (tensão de saída e corrente ou
potência), eletroválvula (rosca e vias, as duas), cilindro (diâmetro e curso) e interruptor inversor (aparelhagem de
parede ou comutador de fontes). Um pedido com código, com o nome de uma série ou com o modelo
a que se destina (2.15: "fonte para Raspberry Pi 5", é ele que diz a tensão) nunca fica bloqueado; só com uma marca, fica.

2.13 Eletroválvula: avisa-se que a bobina pode ser vendida à parte.

2.14 As respostas às perguntas (secção 9) juntam-se ao pedido e contam como o resto do texto.

2.15 **O produto do "para" é o mais forte.** Num pedido "X para Y" com Y um modelo (algarismos que não são uma medida: "Pi 5", "MN1H", não "tubo 8 mm") ou uma marca (2.5): o texto
pesquisado começa por Y ("caixa para Raspberry Pi 5" pesquisa-se "Raspberry Pi 5 caixa"), na Exa e em inglês; nos
catálogos das lojas abrem-se os produtos que dizem Y no nome; se nenhum diz, abrem-se os mais parecidos, porque a página
o pode dizer. Dizer Y é ter o código do modelo, com ou sem separadores ("S7-1200", "LC1D09": só "Siemens" não chega)
ou, sem código, uma palavra dele com 3 ou mais caracteres ("raspberry"). Um "para" seguido de um lugar, de um uso ou só de um tipo de material ("sensor para
cilindro") não muda nada. Sem "para", vale o mesmo para um nome que nenhuma regra conhece seguido de uma versão
(2.8): "Caixa Raspberry Pi5" é "caixa para Raspberry Pi 5" (pesquisa-se "Raspberry Pi5 Caixa", e a 2.5 aplica-se ao
"raspberry"). "cabo cat 6" não muda: "cat 6" é do próprio cabo. Um
aparelho da lista "aparelhos" do `regras.toml` (Raspberry Pi, Arduino, ESP32...) é o produto forte mesmo sem "para" nem
versão: "fonte alimentação Raspberry pi" pesquisa-se "Raspberry pi fonte alimentação", e só servem fontes que digam
Raspberry. O motor recebe a mesma regra: nas perguntas, o modelo entra no que
já se sabe e nunca se pergunta; os termos de pesquisa começam por ele, e um termo do motor sem ele (que não seja um
código) não se usa; no catálogo enviado ao motor vão primeiro os produtos com ele no nome; um produto que não o diz não se
devolve, nem como alternativa.
Com um produto forte, um resultado só aparece se o nome (ou, numa página lida, a zona do produto) disser esse produto
**e** o tipo de material, em português, abreviado ("cx") ou como se escreve noutras línguas ("case", "caja",
"enclosure"): para "Caixa Raspberry Pi5", "Pi 5 Case | Caja para Raspberry Pi" serve; "Raspberry Pi 5 16GB" (a placa),
um artigo sobre o Raspberry Pi e as caixas Sfera não aparecem. Nas páginas da Exa o tipo tem de estar no título; o produto,
no título ou na página lida. Vale também para as linhas que não se leram. Só se esconde com prova: um tipo de que a app
não conhece a tradução ("tinteiro") não esconde a linha, que fica por confirmar.

---

## 3. Características

3.1 Cada característica do pedido, comparada com o produto, fica num de quatro estados:
- **confere:** é igual, cumpre a mínima ou cabe no intervalo;
- **muda:** é flexível e difere dentro do limite;
- **por confirmar:** o produto não a diz, ou di-la de uma forma que não se pode comparar (ex.: 3.7, 3.8, 3.13);
- **não confere:** é fixa ou mínima e falha, ou é flexível e passa o limite.

3.2 **Cada característica tem um só tipo**, numa tabela geral do `regras.toml`:

| Tipo | Regra | Características |
|---|---|---|
| **Fixa** | tem de ser igual | tipo e subtipo, versão, norma, montagem, tensão, AC/DC, fases, corrente, curva, polos, sensibilidade, tipo de diferencial, potência (exceto fontes e iluminação), frequência, secção, n.º de condutores, tipo de cabo, diâmetro, curso, comprimento, dimensões (3.9), polegadas, rosca e família, vias, bucim, pressão, temperatura, material do corpo, forma do racor, PNP/NPN, NO/NC, contactos auxiliares, n.º de fios, sinal, alcance, cabo ou conector, casquilho, categoria, compatível com (2.5), marca (3.20) |
| **Mínima** | igual ou superior | poder de corte (com o mesmo rótulo), IP (cada algarismo), IK, isolamento (Ui), impulso (Uimp), Inc, Imax, Iimp, In de descarga, cabo incluído (também o comprimento do cabo de um sensor), corrente ou potência de fontes (de 1 a `fonte_max_vezes` vezes a pedida), valor máximo suportado (3.12) |
| **Flexível** | pode diferir dentro do limite | cor da luz (± `cor_da_luz_k`), lúmenes (± `lumenes_pct`), altura (± `altura_pct`), cor do produto, gama da mesma marca (2.3) |

Exceções por tipo de material, no mesmo ficheiro:
- **iluminação** (lâmpadas, projetores, luminárias, armaduras, painéis e fitas LED): a potência é flexível
  (± `potencia_iluminacao_pct`);
- **cabos e condutores:** a cor é fixa.

3.3 Uma característica que a app lê e que não está na tabela é fixa.

3.4 Uma palavra técnica sem regra própria ("blindado") nunca se ignora: confere se o produto a disser, senão fica por
confirmar. Também a que está no meio do nome do tipo: "latão" em "válvula latão 5/2", "para Raspberry Pi 5" em "fonte
para Raspberry Pi 5 5,1 V" (do tipo só são as palavras do nome dele, como "pneumático" em "tubo pneumático PU").

### Onde e como se confirma

3.5 Confirma-se no nome, na descrição e na tabela de características do próprio produto (a zona do produto). Produtos
relacionados, acessórios, sugestões, carrinho e menus nunca contam. Uma página sem zonas que se separem não confirma
medidas (ficam por confirmar); o texto todo serve só para ler a referência.

3.6 **A zona do produto chega:** um valor na descrição ou na tabela do produto conta, mesmo que o nome não diga essa
característica. Ex.: pedido 24 V; nome "Fonte de alimentação"; tabela "Tensão de saída 12 V": não confere.

3.7 **Valores contraditórios:** dois valores diferentes da mesma característica em sítios diferentes do mesmo produto
("24 V" no nome e "12 V" na tabela) ficam por confirmar, com aviso. Vários valores no mesmo sítio ("entrada
120/230 V") não são contradição: são opções (3.13).

3.8 **Medida sem rótulo** (um comprimento em mm, cm ou m sem dizer o que mede, no pedido ou no produto: "tubo 8 mm"):
confere se bater; se não bater, fica por confirmar. Nunca dá Não serve.

3.9 **Dimensões** ("100x100x50"): fixas, sem contar a ordem (50x100x100 é a mesma). Cada dimensão pedida tem de estar no
produto ("100x150" não confere com 100x100x50). Uma dimensão a mais no produto confere, e mostra-se sempre
("100x100x50, pediu 100x100"); se for maior do que alguma das pedidas, ou igual a uma delas, fica por confirmar
("100x100" contra 100x100x150 ou 100x100x100).

### Valores com limites

3.10 **Medida regulável** ("tripé de 0,9 a 1,6 m"): confere se o valor pedido estiver entre o mínimo e o máximo do
produto. Só com o máximo ("tripé até 165 cm"): por confirmar, se o pedido couber. Fora do intervalo: muda, se estiver
dentro do limite de uma flexível ("até 1,4 m" para 1,5 m, com `altura_pct`); senão, não confere.

3.11 **Intervalos** ("10-30 V", "9-13 A"): só cobrem o pedido nas tensões de alimentação (também a da bobina e a de
entrada de uma fonte) e nas gamas de regulação (3.10, relés térmicos, disjuntores-motor). Cobrem se contiverem o pedido
inteiro: 24 V cabe em 10-30 V; 12-48 V não cabe. Na corrente de disjuntores e de fusíveis, um intervalo ("C 6-63 A")
nunca cobre o pedido: é uma série de modelos (3.13). Um pedido que é um intervalo de regulação ("2,5-4 A") só confere
com um produto que tenha esse intervalo; um valor único ("4 A") confere se estiver dentro do intervalo do produto. Um
intervalo de funcionamento de pressão ou de temperatura ("1,5 a
10 bar") lê-se como o mínimo e o máximo suportados: confere se o pedido estiver dentro (6 bar) e não confere se estiver
fora (1 bar).

3.12 **Valor máximo suportado** ("máx.", "max.", "up to", "até"): é mínima na pressão, na temperatura, no isolamento e
na corrente máxima de contacto ("pressão máx. 16 bar" serve a 10 bar). Não vale no calibre de proteções (3.11) nem nas
medidas reguláveis (3.10). Noutra característica, "até X" lê-se como o máximo de uma medida regulável sem mínimo
(3.10): "alcance até 2 m" fica por confirmar para 1 m e não confere para 3 m.

3.13 **Opções e modelos:**
- opções do mesmo produto, com "comutável", "selecionável", "configurável", ou com "/" só na tensão, AC/DC, PNP/NPN,
  NO/NC e frequência ("PNP/NPN comutável", "bobina 24 V AC/DC", "110/230 V", "50/60 Hz"): confere se o pedido for uma
  delas. Noutra característica, dois valores com "/" ficam por confirmar;
- modelos diferentes ("disponível em 24 V ou 230 V", "versões de", um "ou" entre valores, uma lista de códigos, "C
  6-63 A" num disjuntor): por confirmar, com "escolha o modelo"; se o pedido não estiver entre eles, não confere;
- vias ("5/2"), roscas ("G3/8") e polegadas ("1/2"") são uma só designação, nunca opções.

3.14 **"Com X"** ("projetor com tripé"): exige o conjunto completo; é fixa. Se a página não falar de X: por confirmar.
"Sem X" ou "X vendido à parte": não confere. "Com 2 m de cabo" não é um conjunto: é o cabo incluído (mínima).
**"Sem X" no pedido** ("projetor sem tripé") é ao contrário: confere com "sem X" ou "X vendido à parte"; não confere
com "com X"; se a página não falar de X, ou só disser "compatível com X": por confirmar.

### Grandezas

3.15 Cada grandeza só se compara consigo mesma:
- corrente nominal (In), sensibilidade (IΔn) e poder de corte (Icu, Icn) nunca se misturam. Com rótulo, vale o
  rótulo. Sem rótulo: mA é sensibilidade só num diferencial, kA é poder de corte, A é corrente;
- Inc é uma grandeza própria. Um pedido de poder de corte sem rótulo confere com o Icu ou com o Icn e diz qual. Ics e
  Icw não se comparam;
- descarregadores de sobretensão: Imax, Iimp e In só com o mesmo rótulo; kA não é poder de corte;
- tensão, isolamento (Ui) e impulso (Uimp) não se misturam; Up e Uc não se comparam;
- sinais (4-20 mA), roscas (G1/4, M12) e secções de cabo (3G2,5) são designações, não medidas;
- um número sem unidade fica por confirmar.

3.16 Contactores: a tensão só se confirma no nome ou na linha da bobina (tensão de comando), nunca na da potência
(4 kW / 400 V) nem nas dos contactos auxiliares. Se o pedido diz AC ou DC, essa linha também o tem de dizer; se não diz
e o produto diz, só se avisa ("Bobina 24 V AC; o pedido não indica AC ou DC"). Em contactores e disjuntores-motor, uma
tensão escrita junto a uma potência nunca faz falhar a tensão.

3.17 Roscas por família: G (G, BSP, BSPP), R (R, Rc, Rp, BSPT), NPT (NPT, NPTF) e métrica. O mesmo diâmetro noutra
família é outra rosca: G3/8 não é 3/8 NPT. "rosca 3/8", sem família, aceita G.

3.18 Tipo: tem de ser o mesmo tipo de material, com sinónimos. "Cilindro de fechadura" não serve a "cilindro
pneumático", e um número igual nunca chega. Os subtipos são tipos diferentes (sensor indutivo, capacitivo,
ultrassónico, fotoelétrico, magnético, também com as abreviaturas das lojas, "DET ULT", "SEN CAP"); um sensor que não
diz o subtipo fica por confirmar. "Para fonte de alimentação", no nome ou na descrição da página, não faz do produto
uma fonte. Um diferencial, um contacto auxiliar ou um acessório (tampa, suporte, bobina) não é o aparelho pedido.
Os projetores (holofotes) são um tipo. Palavras que não dizem o material ("LED", "sim", "não", cores) não chegam
para ser o mesmo material: um relé "com LED" não serve a um "projetor LED". Um material que não está na tabela dos
tipos tem de partilhar com o pedido uma palavra do material, também traduzida (3.19: "Double nipple" partilha "duplo"
com "casquilho duplo 3/4"). E tem de dizer o tipo do pedido, em português (no plural, abreviado, com sinónimos) ou como
a app sabe que se escreve noutras línguas (casquilho = niple, nipple, bushing, lamp holder): se não o diz, o tipo fica
por confirmar ("O que é: casquilho"), e o resultado fica no máximo Falta confirmar. Partilhar uma palavra e uma medida
não faz de "Double check valve 3/4" um casquilho duplo. Num pedido com código, o código diz o que é.

3.19 Também se comparam, em português e em inglês: AC/DC, PNP/NPN, NO/NC (NA/NF), número de fios, alcance de deteção,
comprimento do cabo, monofásico/trifásico, cor, polos e curva. As palavras técnicas sem regra própria comparam-se
também traduzidas, em inglês e em espanhol (as lojas de Espanha), e com sinónimos (latão = brass = latón; duplo =
double = doble; cotovelo = em L = elbow = codo; reto, união, redução). O tipo do material também se reconhece noutras
línguas (parafuso = screw, bolt, tornillo; caixa = case, caja), e "cable" diz que é um cabo, como "cabo" (os
condutores, 3x1,5, leem-se). O pedido é em português; a página pode estar em português, inglês ou espanhol, também
no que diz se traz ou não uma peça ("sin trípode", "se vende por separado", 3.14) e no estado do produto ("segunda
mano", "Condición: usado", 4.11). O vocabulário está todo num só sítio, o tradutor, e uma palavra nova entra aí.

**O produto lê-se em português.** Antes de se comparar, o nome e a página de um produto em inglês ou em espanhol passam
também para português, e todas as regras se aplicam a esse texto como a uma página portuguesa: "Caja estanca IP65" lê-se
"caixa estanque IP65", "Power supply 24 V, single phase" lê-se "fonte de alimentação 24 V, monofásico", "Raspberry Pi 5
Case, red" tem a cor vermelho (Muda para "preta"). O texto original fica: o que se mostra da página é sempre o que lá
está escrito ("na página: «Output current 5 A»"). Só se traduz o que tem um sentido: códigos, medidas e marcas ("Top
Cable", "Schneider Electric") ficam como estão; uma palavra com dois sentidos também ("case" é caixa ou capa, "socket"
é tomada ou sextavado interior, "outlet" é tomada ou o estado do produto), e as que também são portuguesas ("foco",
"cinta", "simples", "se for"). "Red" depois de "de" é espanhol ("cable de red": rede, não vermelho).

### Marcas

3.20 A marca é fixa. Uma lista do `regras.toml` tem só os nomes antigos de uma marca (Merlin Gerin é hoje Schneider
Electric; Moeller é hoje Eaton): com um nome antigo, confere e mostra "Merlin Gerin é hoje Schneider Electric".

3.21 Marcas do mesmo grupo que continuam a existir não são a mesma marca: Bticino não é Legrand.

3.22 Telemecanique: em contactores e aparelhos de comando (relés, disjuntores-motor, botões, sinalizadores, seletores)
é Schneider Electric; em sensores (indutivos, capacitivos, fotoelétricos, ultrassónicos, fins de curso, pressostatos) é
a marca própria Telemecanique Sensors. Num sensor, um produto listado como Schneider Electric para um pedido
Telemecanique, ou o contrário, fica por confirmar, nunca Não serve.

### Fichas técnicas

3.23 Fichas técnicas (PDF) só confirmam o que ficou por confirmar, e só nos resultados com ficha de um site permitido:
- a ficha tem de ter escrita a referência exata do produto (uma ficha de vários modelos, ou só imagem, não serve);
- cada valor vem de uma linha com um rótulo e um valor dessa grandeza; um valor sem rótulo não confirma nada;
- se a ficha diz outro valor, fica por confirmar, com "Atenção: ..., a ficha técnica indica X", e o resultado não pode
  ser Igual;
- se tudo o que faltava confere, o resultado sobe (Falta confirmar passa a Igual ou a Muito parecido);
- limites: `ficha_paginas` páginas, `ficha_mb` MB e `ficha_espera_s` de espera; cada ficha lida fica guardada
  `ficha_dias` dias.

3.24 **Números dentro de um código** nunca confirmam nem contradizem uma medida: "6EP1333-2BA20" não diz 20 A, e
"MNH1H-2-3/8-MS" não diz 3/8". Vale no pedido e no produto. Exceção: as designações normalizadas de roscas e cabos,
reconhecidas pelo formato ("G1/4", "M12", "3G2,5"), também dentro de um código ("QS-G1/4-8" diz G1/4).

3.25 **O material no código do fabricante:** numa marca em que se sabe o que a abreviatura quer dizer, um pedaço do
código depois do primeiro confirma o material pedido (Festo: "MN1H-2-3/8-MS" é latão, MS de Messing). Noutra marca, ou
sem a abreviatura, o material continua por confirmar.

---

## 4. Resultado

Aplica-se por esta ordem e pára no primeiro que se verificar:

4.1 **Não serve:** uma característica não confere, mudam mais de `flexiveis_max` características, ou o estado do
produto não serve (4.11). Não aparece na tabela: fica em "N excluídos: ver", com o motivo. O código pedido nunca é Não
serve (4.6).

4.2 **Falta confirmar:** alguma característica está por confirmar, ou a página não foi lida.

4.3 **Muito parecido:** mudam de 1 a `flexiveis_max` características.

4.4 **Igual:** tudo confere. Se forem vários, todos são Igual, com o que os distingue.

4.5 **No máximo Falta confirmar** (nunca Igual nem Muito parecido):
- um código diferente do pedido, mesmo que só numa letra;
- um código com um sufixo a mais do que o pedido;
- o código pedido com uma característica que não confere (4.6);
- páginas de série e links (um PDF nem aparece, 7.6);
- o sucessor de um produto descontinuado (4.11);
- os resultados de toda a web.

4.6 **O código pedido nunca se exclui.** Se uma característica não confere, fica Falta confirmar, com aviso ("Atenção:
a página diz 16 A; pediu 25 A").

4.7 A semelhança das palavras nunca decide o resultado: só desempata a ordem.

4.8 **Não encontrado:** nenhuma fonte confirma o material. A dúvida diz porquê.

4.9 **Mais próximos:** se tudo ficar excluído, mostra-se "não encontrado" e, à parte, até `mais_proximos` "Mais
próximos, não cumprem o pedido", do mesmo tipo e com o que falha. Nunca quando o que falha é corrente, curva, polos,
sensibilidade, poder de corte, secção ou tensão: esses ficam só em "N excluídos: ver".

4.10 **O que se mostra:** sempre as duas listas, quando existem, seja qual for o resultado: "Falta confirmar: ..." e
"Muda: ...". Uma mínima que confere por ser superior mostra o valor e o pedido ("10 A, pediu 5 A").

4.11 **Estado do produto:**
- recondicionado, usado ou outlet: Não serve, se o pedido não o disser. Conta quando está no nome ou num campo de estado
  ("Estado", "Condição", "Condition"); "recondicionado" e "refurbished" contam em qualquer parte da zona do produto.
  "Pode ser usado em" e "socket outlet" (tomada) não contam;
- descontinuado: aviso. O sucessor só entra se o fabricante o indicar: escrito como sucessor na página do produto
  ("substituído por", "successor") e da mesma marca. Fica Falta confirmar;
- esgotado: vai para o fim do grupo (5.4).

4.12 Os nomes antigos: exato e provável são **Igual**; a confirmar e opção são **Falta confirmar**; alternativa é
**Muito parecido** ou **Não serve**. As referências já validadas continuam válidas.

---

## 5. Ordem

5.1 Primeiro o código pedido.

5.2 Depois, por grupos: Igual, Falta confirmar, Muito parecido.

5.3 Dentro de cada grupo: menos por confirmar; depois menos características que mudam; depois o valor exato antes do que
só cumpre a mínima por ser superior; depois o fornecedor habitual (lista do `regras.toml`, a começar pela Sonepar);
depois a semelhança das palavras.

5.4 No fim de cada grupo: primeiro os esgotados, depois as linhas sem código.

5.5 O mesmo código em várias lojas é uma só linha.

5.6 No máximo `por_grupo` linhas por grupo em cada fase (6.8), com "mais N" para ver as outras.

5.7 Nas linhas da Web que não se compararam (só o link, ou um código no título), primeiro as que dizem no título a
versão pedida ("Pi 5", 2.8); dentro disso, alternam entre os sites: uma de cada um à
vez, para uma loja com muitas páginas não esconder as outras. Na tabela, entre estas linhas (as comparadas vêm sempre
antes): as que já mudam alguma coisa do pedido ("PSU8200" para "PSU100S") depois das que não mudam nada; se o pedido diz
a marca, primeiro as do site da marca ("6EP1333-2BA20 - Siemens SiePortal" para uma fonte Siemens), mesmo com um título
que não diz o tipo; depois, as que não dizem o tipo de material ("projetor", também noutras línguas) ficam no fim, e
vale a 5.3: primeiro as que têm menos características por confirmar.

---

## 6. Onde procurar

6.1 Por esta ordem (as fases da 6.8): Exa nos sites MRO, Exa nos sites sem MRO e, por fim, o motor de busca (base de
referências validadas, lojas e motor). Quando se vai às lojas, pesquisam-se todas. **Pára no primeiro Igual:** com um
Igual da Exa não vai ao motor de busca. Uma linha a que falta uma palavra do pedido que nenhuma regra conhece
("Makita"), ou o tipo de material por confirmar (3.18), pode ser outra coisa: não conta como Igual, e a fase seguinte
faz-se.

6.2 A base só responde sozinha com Igual (a semelhança das palavras deixa de contar). Antes de responder, abre a página
dela na loja: se já não existe, não a usa e continua; se o preço mudou, mostra o novo, com a data de hoje; se não
consegue confirmar em `base_espera_s`, usa o que está guardado e di-lo na dúvida.

6.3 Um código encontrado na Exa procura-se sempre nas lojas, tenha ou não a página sido lida.

6.4 Lojas: um código procura-se no catálogo guardado e na pesquisa da loja. Palavras procuram-se no catálogo guardado,
que pesa as características e a marca (a marca deduz-se do prefixo do código quando a loja não a diz: 3RT é Siemens);
a pesquisa da própria loja, fraca com palavras, só se usa nos sites sem catálogo e para os códigos que o motor propõe.
Na pesquisa da loja: deteta a lista de resultados (ignorando menus e banners), reordena-a por relevância própria (muitas
lojas fazem OU entre palavras), abre as melhores páginas de produto e lê os dados schema.org, as especificações e os
PDFs com nome.

6.5 Motor, se houver: propõe até `motor_termos` termos de pesquisa curtos (com equivalências, 1/2" = 12 mm) e códigos
de fabricante prováveis, só para pesquisar (em LOW não se usa), e escolhe as fontes, citando-as. Se falhar (sem rede,
sem quota, sobrecarregado), a app lê as referências diretamente das páginas e avisa.

6.6 Fichas técnicas para o que ficou por confirmar (3.23).

6.7 **Toda a web:** só com o botão "Procurar em toda a web", `toda_a_web_pesquisas` pesquisa por clique. Os resultados
ficam num grupo à parte, cada um com o país da loja, tirado do domínio; nos .com, .eu e .net, "país por confirmar".
Aceita todos os países. Não serve, se o pedido não o disser: um produto só para 100-127 V, ou com ficha inglesa (um
"100-240 V" serve). Fora da União Europeia, ou com o país por confirmar: aviso de alfândega e de marcação CE. No máximo
Falta confirmar (4.5).

6.8 **Três fases**, e cada uma só se faz se a anterior não chegar: 1) **MRO**: Exa nos sites predefinidos (fabricantes
e lojas obrigatórias, 7.1); 2) **Sem MRO**: Exa nos sites extra, que se escrevem um a um nas Definições; 3) **motor de
busca**: a base, as lojas e o motor. As fases 1 e 2 só diferem nos sites. Da 1 para a 2 vale a 7.2 d); para a 3, a 6.1
(sem um Igual da Exa). Sem a Exa (desligada, sem chave) só há a 3. Num pedido vago (2.12) a 1 não se faz sozinha: a 3
faz-se, e fica o botão "Procurar em MRO". Quando a 1 chega e há sites extra, fica o botão "Procurar sem MRO". Cada botão
faz só a sua fase. O resumo e o Porquê? dizem a fase. A tabela tem uma secção por fase, pela ordem: "Fase 1 · MRO",
"Fase 2 · Sem MRO" e "Fase 3 · Motor de busca"; a mesma referência fica só na primeira fase que a deu, salvo se o motor
de busca a dá Igual. Uma fase sem nada fica vazia, sem a linha "não encontrado" (numa lista de vários materiais essa
linha fica, para se saber qual faltou).

---

## 7. Pesquisa na Web (Exa) nos sites de fabricantes

7.1 Só nos sites da lista (hoje: festo.com, smc.eu, siemens.com, telemecaniquesensors.com e as lojas). Os que são
lojas (hoje: pt.rs-online.com, es.rs-online.com, manutan.pt, kaiserkraft.pt, vwr.com e avantorsciences.com, unisgroup.com,
loja.sonepar.pt, es.rubix.com) estão no regras.toml, em [exa] lojas: são a **lista obrigatória**. Os **sites extra** (hoje: mauser.pt)
escrevem-se nas Definições, em Sites permitidos, e só se pesquisam na fase 2, sem MRO (6.8). Ao abrir, a app junta as lojas obrigatórias
à lista de sites. Os outros são de fabricantes, e a marca de cada um está em
[exa.marcas]. Os fornecedores sem loja online (compra por contacto ou cotação) não se pesquisam. A RS entra também
pelo site de Espanha: a Exa tem poucas páginas do de Portugal (2026-12-18: nenhuma das fontes para Raspberry Pi), e o
código RS no fim do endereço procura-se depois no site de Portugal. A Exa só dá os links; as páginas lê-as a app, com as mesmas regras (robots.txt, HTTP 403, só
sites permitidos).

7.2 No máximo `exa_pesquisas` pesquisas por pedido, contando as em inglês, por esta ordem: a) se o pedido diz a marca
(o nome de hoje, 3.20 e 3.22) e ela tem site na lista, só esse site; b) os sites dos fabricantes, sem o de a); c) as
lojas obrigatórias; d) fase 2 (sem MRO): os sites extra, com até `exa_pesquisas_extra` a mais,
só se as anteriores não deram uma linha comparada (7.10) nem um produto que sirva pelo título: com um código, o tipo
de material, a versão pedida ("Pi 5"), se a houver, e nenhuma medida que contrarie o pedido (a RS não deixa ler as páginas, por isso nunca dá uma comparada). Um pedido de um aparelho da lista "aparelhos" (2.15), que nenhum fabricante da lista faz, salta a b).
Todas em português; uma em inglês só se sobrar uma pesquisa, a seguir à última dos fabricantes, e nunca
no lugar das lojas. Cada pesquisa só se faz se a anterior não deu uma linha comparada (7.10); pára na primeira página
que dê Igual. Abrem-se primeiro os links cujo título já diz o produto forte e o tipo de material (2.15), destes
os que dizem a versão pedida ("Pi 5"), depois os que dizem o tipo de material e os que não
contrariam o pedido no título, e as lojas alternam, uma página de cada à vez (antes de contar a língua). Até `exa_paginas` páginas por pesquisa (os PDF não contam, 7.6; mais até `exa_variantes` de variantes de uma série) e
`exa_tempo_s` por pedido. Primeiro as páginas em português, depois em inglês, as outras línguas no fim; o mesmo artigo
noutro país só uma vez.

7.3 A referência tem de estar escrita na página (no nome ou no endereço, e também no texto). Os dados escondidos da
página (JSON-LD) não contam. Também serve a que tem o rótulo do fabricante no texto ("Ref. fabricante", "MPN", "Part number"), se a
página só tiver uma. Um rótulo sem dizer de quem ("Referência", "SKU"), fora do site de um fabricante, é o código da loja (1.7). As medidas só se confirmam na zona do produto (o texto corta-se em "produtos
relacionados", "acessórios", "related products"...).

7.4 Uma página que compara ou lista vários produtos não se abre: fica Falta confirmar, só com o link.

7.5 Página de série: fica Falta confirmar ("Página da série; escolha o modelo."). Se listar as variantes com o código
escrito, abrem-se até `exa_variantes`, escolhidas pelo que o pedido diz: a rosca sem a família ("3/8") ou como os
fabricantes a escrevem no código ("G38" = G3/8 e "N38" = 3/8 NPT; o mesmo para 1/8, 1/4, 1/2 e 3/4), diâmetros, cursos,
e o material no código (MS = latão; V, VA ou SS = inox; AL = alumínio). Uma variante com a rosca de outra família no
código nunca se escolhe: "N38" num pedido de G3/8 (ou de "rosca 3/8", que aceita G, 3.17), "G38" num de 3/8 NPT. Isto
só escolhe o que abrir: é a página do artigo que confirma (o "3/8" de um código não diz se é G ou NPT). Mais empatadas
do que `exa_variantes`, ou um artigo que não se lê: Falta confirmar com o código, "Variante da série; página do artigo
não lida.". Não gasta pesquisas a mais na Exa.

7.6 **Um PDF (catálogo, folheto, ficha técnica) não é um produto:** não aparece na tabela, não se descarrega e não conta
para `exa_paginas`; fica no Porquê?. A ficha técnica de um produto continua a ser lida a partir da página dele (3.23).
Uma categoria ou uma página que não se leu (só com JavaScript, robots.txt, HTTP 403, certificado): Falta
confirmar, só com o link. Com um código no título, mostra-o (nunca uma medida: "230VAC->5.1VDC"; "Código no título; página não verificada") e procura-o
nas lojas (6.3); para o guardar sem essa confirmação, confirma-se, ou escreve-se a referência vista na página.
Nestas linhas, e nas de uma página sem referência, as características comparam-se com o título, e a dúvida diz "Confere",
"Muda" e "Por confirmar" (menos na série de um fabricante, onde depende do modelo). O que o título não diz procura-se à volta do código da loja na página lida: aí um valor só
confirma, nunca exclui. Se o título contraria o pedido ("100 W" para "30 W"), não aparece (4.1), salvo numa série,
numa categoria ou num pedido com código. **Outro material também não aparece**, num pedido sem código, e fica no
Porquê? com o motivo. Só se esconde com prova; o que não se sabe fica Falta confirmar:
- o título tem palavras que dizem o que é, nenhuma diz o tipo do pedido (3.18), e não confirma tudo o que o pedido
  pede: "Double Knuckle Joint" ou "Caçonetes" para "casquilho duplo 3/4". Ficam: um título só com um código, a marca
  ou palavras da página ou do site, também do endereço da página ("Produto 1", "Página", "6EP1333-2BA20 - Siemens
  SiePortal" de sieportal.siemens.com), que não diz nada; e um que confirma tudo, que pode dizer o tipo numa
  língua que a app não conhece ("Double nipple E-3/4-3/4-MS"), a não ser que diga outro tipo da tabela dos tipos
  ("Eletroválvula 1/4" para "racor 1/4");
- num tipo que a tabela dos tipos não conhece, o título diz o tipo, com outras palavras, e nada do que o pedido pede,
  num pedido com uma palavra que diz de que tipo é: "CASQUILHO E14 P/ABAJUR" ou "Caixa de casquilhos atravessantes"
  para "casquilho duplo 3/4" ("duplo" é o que distingue um casquilho de outro). Ficam: um tipo da tabela (tem as
  regras dele: "Racores instantâneos" para "racor cotovelo 10mm"), a série de um fabricante (depende do modelo), um
  título só com o tipo ("Casquilhos") e um pedido só com medidas ("Parafusos de cabeça sextavada" para "parafuso
  M8x30"): o resto pode estar na página.

A segunda prova vale também para uma linha comparada (página lida, com a referência), num pedido sem código: o nome
diz o tipo, com outras palavras, e nem ele nem a página confirmam nada do que o pedido pede, tudo Por confirmar
("CASQUILHO E14 P/ABAJUR" com a página "Casquilho E14 para abajur, em plástico branco"; "Caixa de ferramentas
metálica" para "caixa estanque IP65 200x150"). Não aparece e fica no Porquê? com o motivo. Ficam as mesmas exceções e
o que a página confirma ("Caixa de ferramentas metálica" com "estanque IP65" na página); o que não confere continua a
aparecer como Não serve (4.1), com o porquê. Um nome que não diz o tipo segue a 3.18, com a página.

7.7 Uma página cujo título já diz outra versão ("RPI4 Case" para "Raspberry Pi 5") não se abre, não conta para `exa_paginas` e não aparece: fica nos excluídos,
com o motivo.

7.8 As rejeitadas (pelo código ou, sem ele, pelo link) e as referências que já estão na tabela não se repetem.

7.9 Custos: uma pesquisa igual (texto, sites e país) feita há menos de `exa_cache_dias` dias não se paga outra vez;
limite de `exa_limite_mensal` pesquisas por mês, contado em cada PC. Com mais de `exa_limite_botao_pct` do limite
gasto, a Exa só corre com o botão "Procurar em MRO". Sem chave, sem créditos, sem rede ou mais de `exa_espera_s` de
espera: um aviso, e a pesquisa continua sem a Exa.

7.10 Uma pesquisa só poupa a seguinte (7.2) se tiver dado pelo menos uma linha comparada: um produto cuja página se
leu, com o código escrito, comparado com o pedido, que deu Igual, Falta confirmar ou Muito parecido. Não contam: uma
página de série, uma categoria, uma página ou uma variante que não se leu, um código só no título (7.5, 7.6), os
Não serve, e uma linha a que falta uma palavra do pedido que nenhuma regra conhece ou o tipo de material (6.1, 3.18).

---

## 8. Esforço e tempos

8.1 LOW (rápida): termos de pesquisa tirados das palavras do pedido, sem motor; os resultados sem motor aparecem logo e
o motor (modelo de reserva, raciocínio baixo) tem `low_motor_s`, no total, para os atualizar.

8.2 MEDIUM (por omissão): até `rondas_max` pedidos ao motor por material; termos propostos pelo motor; modelo
principal; raciocínio médio; espera até `medium_espera_s`.

8.3 HIGH (completa): como MEDIUM, com raciocínio alto, espera até `high_espera_s`, `high_paginas_vezes` vezes as páginas
por site, e completa o catálogo da loja antes de responder.

8.4 Motor sobrecarregado: no máximo `motor_modelo_s` por modelo e `motor_total_s` no total. Um erro 503 no modelo
principal passa à reserva; com `motor_503_seguidos` seguidos, continua sem motor, e o motor fica em pausa
`motor_pausa_minutos` minutos.

---

## 9. Perguntas antes de pesquisar

9.1 Primeiro o tipo (Automação, Elétrico, Mecânico, Pneumático), se o pedido não o disser.

9.2 Com motor, é ele que decide o que perguntar: no máximo `perguntas_max` perguntas, da mais importante para a menos
importante, a marca no fim. Só o que muda a referência (medidas, tensão, corrente, polos, rosca, norma, montagem,
marca); nunca a quantidade nem o preço. As opções escrevem-se como as lojas escrevem, com a unidade ("32 mm", "16A",
"G1/4", "24V DC").

9.3 O que o pedido já diz não se pergunta (2.11).

9.4 Todas as perguntas têm "Não sei" e "Outro". "Não sei" numa pergunta decisiva faz o motor perguntar de outra
maneira, no máximo `rondas_max` rondas.

9.5 Várias opções numa característica dão várias pesquisas (até `pesquisas_max`). No fim mostra o que vai pesquisar e
só pesquisa ao carregar em Pesquisar. Sem motor, seguem as perguntas fixas dos materiais habituais.

9.6 Resposta Sim ou Não a uma característica ("Tripé?"): Sim entra como "com tripé" (3.14); Não não entra na
pesquisa, e essa característica não se exige.

9.7 As perguntas que o motor faz a um pedido escrito (a 1.ª ronda) ficam guardadas neste PC. Sem motor (em pausa,
com erro ou a demorar), um pedido igual usa essas perguntas, com o aviso da data em que o motor as fez; só sem
perguntas guardadas é que seguem as habituais (9.5). Pedido igual: as mesmas palavras, sem contar maiúsculas,
acentos, pontuação, a ordem nem as palavras de ligação ("caixa raspberry pi 5" = "Caixa para Raspberry Pi 5"). Com
motor, pergunta-se sempre ao motor, e a nova resposta substitui a guardada.

9.8 **Nada do que se escreveu se perde.** O texto a pesquisar tem tudo o que as regras leem no pedido escrito
(medidas, marca, modelo, "para X", palavras técnicas, "sem X"), com os mesmos valores. Se o texto do motor perde ou
muda alguma coisa ("projetor LED 30W 6000K" para "projetor LED 30W 6000K IP65 com tripé"), pesquisa-se o pedido tal
como foi escrito; as respostas vão depois de " · " (2.14).

9.9 **Só entra o que a pessoa disse.** O material que o motor escreve só substitui o pedido se não lhe juntar
medidas, marcas, modelos ou subtipos ("cilindro pneumático de duplo efeito" para "cilindro"), se for do mesmo tipo
(3.18) e se não perder um "sem" ou um "não"; as palavras do nome do tipo ("pneumático" em "cilindro pneumático") não
contam. O que o motor dá como já sabido e o pedido não diz pergunta-se, com esse valor como opção ("Tensão: 5,1 V? O
pedido não o diz."): antes das perguntas do motor, e a marca no fim. O que o pedido contraria não entra. Estas
perguntas não contam para `perguntas_max`.

9.10 **Antes de pesquisar, mostra-se o que se vai comparar**, por baixo do que vai pesquisar: o tipo de material
(3.18), o código e as características em grupos, como a comparação as lê: "Tem de ser igual" (fixas), "Igual ou
superior" (mínimas, com o máximo das fontes), "Pode diferir" (flexíveis, com o limite: "6000 K (± 500 K)") e os números
sem unidade (só conferem com o mesmo número). Várias opções juntam-se com "ou". Sem código e sem nada que se compare
além da marca, avisa que os resultados ficam Falta confirmar e o que acrescentar.

9.11 Uma resposta escrita em "Outro" que é só um número ("24") leva a unidade das opções da pergunta, se todas as
opções com número tiverem a mesma ("12V DC" e "24V DC": "24V DC"). Com opções de outras formas ("1/4", "3G2,5", "2
polos"), fica como se escreveu.

---

## 10. Aprender com o utilizador

10.1 Guardar: a referência passa a validada e é a primeira fonte nas pesquisas seguintes (6.2). Guardar um código
diferente do pedido, ou não verificado, pede confirmação. Uma linha sem código guarda-se escrevendo a referência vista
na página.

10.2 Rejeitar, com motivo (outro modelo ou versão, outro material, outra medida, não é o produto pedido, outro): não
volta a ser sugerida neste projeto; noutros aparece no fim, com "Rejeitada no projeto X". Sem código, rejeita-se pelo
link.

10.3 Juntar à avaliação: o pedido inicial e a referência certa entram em avaliacao/avaliacao.csv, e as rejeitadas com
motivo desse pedido entram como erradas. Sem clientes nem preços: o ficheiro vai para o git.

10.4 A avaliação mede a certa em 1.º (verificada ou com a página não verificada), a certa nas `avaliacao_top`
primeiras, não encontrou, rejeitada à frente da certa e dois erros que têm de ser 0:
- **Igual errado:** a 1.ª linha é Igual e não é uma das certas, ou uma linha Igual é uma das erradas do pedido;
- **Certa excluída:** a certa está entre os excluídos.

10.5 Um pedido da avaliação sem resposta gravada aparece como "sem resposta gravada; corra --atualizar". Não conta como
"não encontrou" nem como "piorou".

---

## 11. Exemplos obrigatórios

Cada exemplo é um teste.

| Pedido | Produto | Resultado |
|---|---|---|
| Projetor 30W, 6000K, tripé de 1,5m de altura | 6500K, tripé de 0,9 a 1,6 m | Muito parecido |
| Projetor 30W, 6000K, tripé de 1,5m de altura | 6000K, tripé até 165 cm, sem mínimo | Falta confirmar |
| Projetor 30W, 6000K, tripé de 1,5m de altura | tripé até 103 cm | Não serve |
| Fonte 24V 5A | 10 A | Igual ("10 A, pediu 5 A") |
| Fonte 24V 5A | 20 A | Não serve |
| Fonte 24V 5A PSU100S | PSU100L de 5 A | Muito parecido |
| Sensor PNP NO | o mesmo em NC | Não serve |
| Disjuntor 16A 6kA | 16A 10kA | Igual ("10 kA, pediu 6 kA") |
| Disjuntor 16A 6kA | 25A | Não serve |
| Eletroválvula G3/8 | 3/8 NPT | Não serve |
| MNH1H-2-3/8-MS | MN1H-2-3/8-MS | Falta confirmar |
| Casquilho duplo 3/4 | Double nipple E-3/4-3/4-MS (o mesmo material, noutra língua) | Igual |
| Casquilho duplo 3/4 | Double check valve 3/4 (não diz que é um casquilho) | Falta confirmar ("se é casquilho") |

---

## 12. Futuro (sem programar)

- Perguntar o que distingue quando há muitos Igual ("Curva B, C ou D?").
- Peças vendidas à parte, por tipo de material (generaliza o aviso da bobina, 2.13).
- Unidade de venda ("embalagem de 10", "rolo de 100 m", "preço por metro"), com o preço por unidade.

---

## Valores atuais

Gerada a partir do `regras.toml` (e do `config.json`, para o limite da Exa) pelo `scripts\regras.py`. Não se edita à
mão.

| Nome | Valor | Regras |
|---|---|---|
| `perguntas_de_escrita` | 2 | 2.6 |
| `marca_letras` | 6 | 2.7 |
| `marca_palavra_comum` | 20 | 2.7 |
| `tolerancia_psi_pct` | 2 % | 2.9 |
| `fonte_max_vezes` | 2 | 3.2 |
| `cor_da_luz_k` | 500 K | 3.2 |
| `lumenes_pct` | 15 % | 3.2 |
| `altura_pct` | 10 % | 3.2, 3.10 |
| `potencia_iluminacao_pct` | 10 % | 3.2 |
| `ficha_paginas` | 12 | 3.23 |
| `ficha_mb` | 8 MB | 3.23 |
| `ficha_espera_s` | 8 s | 3.23 |
| `ficha_dias` | 30 dias | 3.23 |
| `flexiveis_max` | 2 | 4.1, 4.3 |
| `mais_proximos` | 3 | 4.9 |
| `por_grupo` | 5 | 5.6 |
| `base_espera_s` | 8 s | 6.2 |
| `motor_termos` | 4 | 6.5 |
| `toda_a_web_pesquisas` | 1 | 6.7 |
| `exa_pesquisas` | 3 | 7.2 |
| `exa_pesquisas_extra` | 1 | 7.2 |
| `exa_paginas` | 5 | 7.2, 7.6, 7.7 |
| `exa_variantes` | 2 | 7.2, 7.5 |
| `exa_tempo_s` | 20 s | 7.2 |
| `exa_cache_dias` | 7 dias | 7.9 |
| `exa_limite_mensal` | 1000 (config.json) | 7.9 |
| `exa_limite_botao_pct` | 80 % | 7.9 |
| `exa_espera_s` | 8 s | 7.9 |
| `low_motor_s` | 15 s | 8.1 |
| `rondas_max` | 2 | 8.2, 9.4 |
| `medium_espera_s` | 30 s | 8.2 |
| `high_espera_s` | 45 s | 8.3 |
| `high_paginas_vezes` | 2 | 8.3 |
| `motor_modelo_s` | 45 s | 8.4 |
| `motor_total_s` | 60 s | 8.4 |
| `motor_503_seguidos` | 2 | 8.4 |
| `motor_pausa_minutos` | 5 min | 8.4 |
| `perguntas_max` | 6 | 9.2, 9.9 |
| `pesquisas_max` | 12 | 9.5 |
| `avaliacao_top` | 5 | 10.4 |
