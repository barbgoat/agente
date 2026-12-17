# Regras de pesquisa do ArticLab

Versão 2, de 17/12/2026. **É a fonte única das regras de pesquisa**: se outro texto (README, comentários no código,
versões anteriores) disser outra coisa, vale este. As regras estão por ordem de prioridade: quando duas chocam, vale a
que está mais acima.

## Objetivo

A partir de uma descrição, devolver um produto **igual ou muito parecido**, e dizer sempre o que falta confirmar ou o
que muda.

O ArticLab recebe um pedido de material elétrico, de automação ou pneumático (ex.: "disjuntor 1P 16A curva C",
"eletroválvula Festo 2/2 vias G3/8 latão", ou só um código, "5SY4116-7") e devolve a referência do fabricante, o código
da loja, a marca, o fornecedor, a descrição, o preço, a ficha técnica, o link e o resultado: **Igual**, **Falta
confirmar** ou **Muito parecido**. Procura na base de referências validadas, nas lojas configuradas (loja.sonepar.pt,
unisgroup.com, kaiserkraft.pt) e, com a Exa, em sites de fabricantes. Pode usar um motor de linguagem (Claude, OpenAI ou
compatível), mas funciona sem ele, e o motor nunca decide o resultado.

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
SKU) nunca se mostra como referência do fabricante, nem o contrário.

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
de um produto (ex.: "S7-1200" é uma gama), procura-se também pelas outras palavras do pedido.

2.3 Uma gama ou série ("gama SITOP PSU100S", "série S7-1200") não é uma referência: compara-se como gama.

2.4 O tipo de material é o que o pedido nomeia primeiro ("sensor magnético para cilindro" é um sensor). Um tipo nomeado
como destino ("para fonte de alimentação", "para sensor") não diz o que o produto é.

2.5 Palavras sem valor técnico ("preciso", "urgente", "orçamento", "cliente", "obra") e o destino ("para o quadro
elétrico") não são características.

2.6 Uma palavra que parece um erro de escrita de uma palavra conhecida (marca, tipo de material, glossário) faz uma
pergunta antes de pesquisar: 'Não reconheço "Fetso". Queria dizer Festo?', no máximo duas por pedido. Num orçamento com
várias linhas não se pergunta: a sugestão vai para a dúvida ("Fetso (será Festo?)").

2.7 As marcas reconhecem-se com pequenos erros ("Telemecanqiue", "Shneider"), só as de 6 ou mais letras.

2.8 Uma versão é um nome seguido de um número sem unidade ("Raspberry Pi 5", "cat 6"). O mesmo nome com outro número
("RPI4", "Pi3A+") é outro modelo.

2.9 Unidades: antes de comparar, tudo passa à mesma unidade (mm, cm, m; bar, MPa, kPa, psi; mA, A, kA; V, kV; W, kW;
VA, kVA). Vírgula e ponto decimal valem o mesmo ("1.500" é mil e quinhentos). Tolerância das medidas fixas: só o
arredondamento das contas, e 2% quando um dos lados está em psi.

2.10 Medida ambígua: pergunta-se. "tripé 1,5m" é a altura ou o cabo?

2.11 Nunca se pergunta o que o pedido já diz.

2.12 Pedido vago: nos materiais com mínimos não se gasta a Exa sem eles, e diz-se o que falta indicar. Mínimos: racor
(forma e medida do tubo ou rosca), tubo (diâmetro exterior), sensor (tipo), fonte (tensão de saída e corrente ou
potência), eletroválvula (rosca e vias), cilindro (diâmetro e curso) e interruptor inversor (aparelhagem de parede ou
comutador de fontes). Um pedido com código ou com o nome de uma série nunca fica bloqueado.

2.13 Eletroválvula: avisa-se que a bobina pode ser vendida à parte.

---

## 3. Características

3.1 **Cada característica tem um só tipo**, definido num único ficheiro editável:

| Tipo | Regra | Características |
|---|---|---|
| **Fixa** | tem de ser igual | tipo e subtipo, versão, norma, montagem, tensão, AC/DC, fases, corrente, curva, polos, sensibilidade, tipo de diferencial, potência (exceto fontes), secção, n.º de condutores, diâmetro, curso, rosca e família, vias, pressão, material do corpo, PNP/NPN, NO/NC, n.º de fios, alcance, cabo ou conector, marca |
| **Mínima** | igual ou superior | poder de corte (com o mesmo rótulo), IP (cada algarismo), cabo incluído, corrente ou potência de fontes (de 1 a 2 vezes a pedida) |
| **Flexível** | pode diferir dentro do limite | cor da luz (±500 K), lúmenes (±15%), altura (±10%), cor do produto, gama da mesma marca |

3.2 Uma característica que a app lê e que não está na lista é **fixa**.

3.3 Uma palavra técnica sem regra própria ("blindado") nunca se ignora: confere se o produto a disser, senão fica por
confirmar.

3.4 **Medida regulável:** confere se o valor pedido estiver entre o mínimo e o máximo do produto. Sem mínimo, fica por
confirmar.

3.5 **"Com X"** ("projetor com tripé"): exige o conjunto completo. É fixa.

3.6 **Valores contraditórios na página** para a mesma característica: por confirmar, com aviso.

3.7 Onde se confirma: no nome, na descrição e na tabela de características do próprio produto. Produtos relacionados,
acessórios, sugestões, carrinho e menus nunca contam. Uma página sem zonas que se separem não confirma medidas (ficam
por confirmar); o texto todo serve só para ler a referência.

3.8 Cada grandeza só se compara consigo mesma:
- corrente nominal (In), sensibilidade (IΔn) e poder de corte (Icu, Icn) nunca se misturam. Com rótulo, vale o
  rótulo. Sem rótulo: mA é sensibilidade só num diferencial, kA é poder de corte, A é corrente;
- Inc é uma grandeza própria. Um pedido de poder de corte sem rótulo confere com o Icu ou com o Icn e diz qual. Ics e
  Icw não se comparam;
- descarregadores de sobretensão: Imax, Iimp e In só com o mesmo rótulo; kA não é poder de corte;
- tensão, isolamento (Ui) e impulso (Uimp) não se misturam; Up e Uc não se comparam;
- sinais (4-20 mA), roscas (G1/4, M12) e secções de cabo (3G2,5) são designações, não medidas;
- um número sem unidade fica por confirmar.

3.9 Contactores: a tensão só se confirma no nome ou na linha da bobina (tensão de comando), nunca na da potência
(4 kW / 400 V) nem nas dos contactos auxiliares. Se o pedido diz AC ou DC, essa linha também o tem de dizer; se não diz
e o produto diz, só se avisa ("Bobina 24 V AC; o pedido não indica AC ou DC"). Em contactores e disjuntores-motor, uma
tensão escrita junto a uma potência nunca faz falhar a tensão.

3.10 Roscas por família: G (G, BSP, BSPP), R (R, Rc, Rp, BSPT), NPT (NPT, NPTF) e métrica. O mesmo diâmetro noutra
família é outra rosca: G3/8 não é 3/8 NPT. "rosca 3/8", sem família, aceita G.

3.11 Tipo: tem de ser o mesmo tipo de material, com sinónimos. "Cilindro de fechadura" não serve a "cilindro
pneumático", e um número igual nunca chega. Os subtipos são tipos diferentes (sensor indutivo, capacitivo,
ultrassónico, fotoelétrico, magnético, também com as abreviaturas das lojas, "DET ULT", "SEN CAP"); um sensor que não
diz o subtipo fica por confirmar. "Para fonte de alimentação", no nome ou na descrição da página, não faz do produto
uma fonte. Um diferencial, um contacto auxiliar ou um acessório (tampa, suporte, bobina) não é o aparelho pedido.

3.12 Também se comparam, em português e em inglês: AC/DC, PNP/NPN, NO/NC (NA/NF), número de fios, alcance de deteção,
comprimento do cabo, monofásico/trifásico, cor, polos e curva. As palavras técnicas sem regra própria comparam-se
também traduzidas e com sinónimos (latão = brass; cotovelo = em L; reto, em T, união, redução).

3.13 Fichas técnicas (PDF) só confirmam o que ficou por confirmar, e só nos resultados com ficha de um site permitido:
- a ficha tem de ter escrita a referência exata do produto (uma ficha de vários modelos, ou só imagem, não serve);
- cada valor vem de uma linha com um rótulo e um valor dessa grandeza; um valor sem rótulo não confirma nada;
- se a ficha diz outro valor, fica por confirmar, com "Atenção: ..., a ficha técnica indica X", e o resultado não pode
  ser Igual;
- se tudo o que faltava confere, o resultado sobe (Falta confirmar passa a Igual ou a Muito parecido);
- limites: 12 páginas, 8 MB e 8 s de espera; cada ficha lida fica guardada 30 dias.

---

## 4. Resultado

Aplica-se por esta ordem e pára no primeiro que se verificar:

4.1 **Não serve:** uma característica fixa ou mínima falha, uma flexível passa o limite, ou há mais de 2 flexíveis
diferentes. Não aparece na tabela: fica em "N excluídos: ver", com o motivo.

4.2 **Falta confirmar:** alguma característica está por confirmar, ou a página não foi lida. Diz o quê.

4.3 **Muito parecido:** 1 ou 2 flexíveis diferentes. Diz o que muda.

4.4 **Igual:** tudo confere. Se forem vários, todos são Igual, com o que os distingue.

4.5 **No máximo Falta confirmar** (nunca Igual nem Muito parecido):
- um código diferente do pedido, mesmo que só numa letra;
- um código com um sufixo a mais do que o pedido;
- o código pedido, com uma medida do pedido que o contradiz;
- páginas de série, PDF e links;
- os resultados de toda a web.

4.6 A semelhança das palavras nunca decide o resultado: só desempata a ordem.

4.7 **Não encontrado:** nenhuma fonte confirma o material. A dúvida diz porquê.

4.8 Os nomes antigos: exato e provável são **Igual**; a confirmar e opção são **Falta confirmar**; alternativa é
**Muito parecido** ou **Não serve**. As referências já validadas continuam válidas.

---

## 5. Ordem

5.1 Primeiro o código pedido.

5.2 Depois, por grupos: Igual, Falta confirmar, Muito parecido.

5.3 Dentro de cada grupo: menos por confirmar, depois menos diferenças, depois o fornecedor habitual (lista editável, a
começar pela Sonepar), depois a semelhança das palavras.

5.4 Linhas sem código no fim.

5.5 O mesmo código em várias lojas é uma só linha.

---

## 6. Onde procurar

6.1 Por esta ordem: base de referências validadas, lojas, Exa nos sites de fabricantes. **Pára no primeiro Igual.**

6.2 A base só responde sozinha com Igual (a semelhança de 75% deixa de contar). Antes de responder, abre a página dela
na loja: se já não existe, não a usa e continua; se o preço mudou, mostra o novo, com a data de hoje; se não consegue
confirmar em 8 s, usa o que está guardado e di-lo na dúvida.

6.3 Um código cuja página não se lê procura-se nas lojas, para confirmar.

6.4 Lojas: um código procura-se no catálogo guardado e na pesquisa da loja. Palavras procuram-se no catálogo guardado,
que pesa as características e a marca (a marca deduz-se do prefixo do código quando a loja não a diz: 3RT é Siemens);
a pesquisa da própria loja, fraca com palavras, só se usa nos sites sem catálogo e para os códigos que o motor propõe.
Na pesquisa da loja: deteta a lista de resultados (ignorando menus e banners), reordena-a por relevância própria (muitas
lojas fazem OU entre palavras), abre as melhores páginas de produto e lê os dados schema.org, as especificações e os
PDFs com nome.

6.5 Motor, se houver: propõe até 4 termos de pesquisa curtos (com equivalências, 1/2" = 12 mm) e códigos de fabricante
prováveis, só para pesquisar (em LOW não se usa), e escolhe as fontes, citando-as. Se falhar (sem rede, sem quota,
sobrecarregado), a app lê as referências diretamente das páginas e avisa.

6.6 Fichas técnicas para o que ficou por confirmar (3.13).

6.7 **Toda a web:** só com o botão "Procurar em toda a web", 1 pesquisa por clique. Os resultados ficam num grupo à
parte, cada um com o país da loja. Aceita todos os países. 110 V ou ficha inglesa, se o pedido não os disser: Não
serve. Fora da União Europeia: aviso de alfândega e de marcação CE. No máximo Falta confirmar (4.5).

---

## 7. Pesquisa na Web (Exa) nos sites de fabricantes

7.1 Só nos sites da lista (hoje: festo.com, smc.eu, siemens.com, telemecaniquesensors.com, pt.rs-online.com). A Exa só
dá os links; as páginas lê-as a app, com as mesmas regras (robots.txt, HTTP 403, só sites permitidos).

7.2 No máximo 2 pesquisas por pedido: em português e, só se essa não der nada, em inglês. Até 4 páginas por pesquisa
(mais até 2 de variantes de uma série) e 20 s por pedido; pára na primeira página que dê Igual. Primeiro as páginas em
português, depois em inglês, as outras línguas no fim; o mesmo artigo noutro país só uma vez.

7.3 A referência tem de estar escrita na página (no nome ou no endereço, e também no texto). Os dados escondidos da
página (JSON-LD) não contam. As medidas só se confirmam na zona do produto (o texto corta-se em "produtos
relacionados", "acessórios", "related products"...).

7.4 Uma página que compara ou lista vários produtos não se abre: fica Falta confirmar, só com o link.

7.5 Página de série: fica Falta confirmar ("Página da série; escolha o modelo."). Se listar as variantes com o código
escrito, abrem-se até 2, escolhidas pelo que o pedido diz: a rosca sem a família ("3/8"), diâmetros, cursos, e o
material no código (MS = latão; V, VA ou SS = inox; AL = alumínio). Isto só escolhe o que abrir: é a página do artigo
que confirma (o "3/8" de um código não diz se é G ou NPT). Mais de 2 empatadas, ou um artigo que não se lê: Falta
confirmar com o código, "Variante da série; página do artigo não lida.". Não gasta pesquisas a mais na Exa.

7.6 Um PDF, uma categoria ou uma página que não se leu (só com JavaScript, robots.txt, HTTP 403, certificado): Falta
confirmar, só com o link. Com um código no título, mostra-o ("Código no título; página não verificada") e procura-o
nas lojas (6.3); para o guardar sem essa confirmação, confirma-se, ou escreve-se a referência vista na página.

7.7 Uma página cujo título já diz outra versão ("RPI4 Case" para "Raspberry Pi 5") não aparece: fica nos excluídos,
com o motivo.

7.8 As rejeitadas (pelo código ou, sem ele, pelo link) e as referências que já estão na tabela não se repetem.

7.9 Custos: uma pesquisa igual (texto, sites e país) feita há menos de 7 dias não se paga outra vez; limite de 1000 por
mês, contado em cada PC. Sem chave, sem créditos, sem rede ou mais de 8 s: um aviso, e a pesquisa continua sem a Exa.

---

## 8. Esforço e tempos

8.1 LOW (rápida): termos de pesquisa tirados das palavras do pedido, sem motor; os resultados sem motor aparecem logo e
o motor (modelo de reserva, raciocínio baixo) tem 15 s, no total, para os atualizar.

8.2 MEDIUM (por omissão): 2 pedidos ao motor por material; termos propostos pelo motor; modelo principal; raciocínio
médio; espera até 30 s.

8.3 HIGH (completa): como MEDIUM, com raciocínio alto, espera até 45 s, o dobro das páginas por site, e completa o
catálogo da loja antes de responder.

8.4 Motor sobrecarregado: no máximo 45 s por modelo e 60 s no total. Um erro 503 no modelo principal passa à reserva;
dois seguidos, continua sem motor, e o motor fica em pausa 5 minutos.

---

## 9. Perguntas antes de pesquisar

9.1 Primeiro o tipo (Automação, Elétrico, Mecânico, Pneumático), se o pedido não o disser.

9.2 Com motor, é ele que decide o que perguntar: no máximo 6 perguntas, da mais importante para a menos importante, a
marca no fim. Só o que muda a referência (medidas, tensão, corrente, polos, rosca, norma, montagem, marca); nunca a
quantidade nem o preço. As opções escrevem-se como as lojas escrevem, com a unidade ("32 mm", "16A", "G1/4",
"24V DC").

9.3 O que o pedido já diz não se pergunta (2.11).

9.4 Todas as perguntas têm "Não sei" e "Outro". "Não sei" numa pergunta decisiva faz o motor perguntar de outra
maneira, no máximo 2 rondas.

9.5 Várias opções numa característica dão várias pesquisas (até 12). No fim mostra o que vai pesquisar e só pesquisa ao
carregar em Pesquisar. Sem motor, seguem as perguntas fixas dos materiais habituais.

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

10.4 A avaliação mede: a certa em 1.º (verificada ou com a página não verificada), a certa nas 5 primeiras, não
encontrou, um Igual que não é o certo (tem de ser 0) e rejeitada à frente da certa.

---

## 11. Exemplos obrigatórios

Cada exemplo é um teste.

| Pedido | Produto | Resultado |
|---|---|---|
| Projetor 30W, 6000K, tripé de 1,5m de altura | 6500K, tripé de 0,9 a 1,6 m | Muito parecido |
| Projetor 30W, 6000K, tripé de 1,5m de altura | 6000K, tripé de 165 cm sem mínimo | Falta confirmar |
| Projetor 30W, 6000K, tripé de 1,5m de altura | tripé até 103 cm | Não serve |
| Fonte 24V 5A | 10 A | Igual |
| Fonte 24V 5A | 20 A | Não serve |
| Fonte 24V 5A PSU100S | PSU100L de 5 A | Muito parecido |
| Sensor PNP NO | o mesmo em NC | Não serve |
| Disjuntor 16A 6kA | 16A 10kA | Igual |
| Disjuntor 16A 6kA | 25A | Não serve |
| Eletroválvula G3/8 | 3/8 NPT | Não serve |
| MNH1H-2-3/8-MS | MN1H-2-3/8-MS | Falta confirmar |
