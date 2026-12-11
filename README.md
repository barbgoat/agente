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

Primeira utilização: **Definições**
1. **Motores de IA**: escolha o motor padrão e cole a chave de cada motor (fica encriptada com a conta do
   Windows, em `data\chave_*.bin`; a app nunca volta a mostrar a chave, só "guardada").
   - *Claude*: crie a chave em <https://platform.claude.com/keys/api-keys> (Claude Console). É uma conta
     separada da subscrição do claude.ai, paga por uso, e precisa de créditos. A chave (`sk-ant-…`) só é
     mostrada uma vez, quando é criada.
   - *Compatível OpenAI*: OpenRouter, Together, Groq (chave da conta de cada serviço) ou um Ollama remoto
     (`http://SERVIDOR:11434/v1`, sem chave).
   - Use **Testar ligação** para confirmar.
   - Sem nenhuma chave, a app pesquisa na base local e nos sites e lê a referência tal como a loja a
     escreve ("Ref. fabricante", dados schema.org), sem interpretar o pedido. Com chave, os resultados são
     mais certeiros (termos de pesquisa melhores e escolha do produto certo).
2. **Sites permitidos**: um domínio por linha. Deixe o URL de pesquisa vazio para detetar sozinho, ou
   indique-o com `{q}` (ex: `https://www.efapel.pt/pesquisa?q={q}`). Use **Testar site selecionado**.
3. **Rede local** (opcional): ligue e ponha o mesmo token em todos os PCs.

## Como funciona uma pesquisa

1. **Base de dados local primeiro** (FTS5 + semelhança por n-gramas, sem IA). Se houver uma referência
   validada parecida (≥ `limiar_local`), responde logo, sem IA e sem web.
2. O motor de IA gera até 4 termos de pesquisa curtos (ex: 1/2" → 12 mm) e, se souber, códigos de fabricante
   prováveis. Estes códigos servem só para pesquisar: só são aceites se o site os mostrar.
3. **A app** pesquisa em cada site permitido:
   - deteta a lista de resultados (o bloco cujos itens partilham termos com a pesquisa, ignorando menus e banners);
   - reordena-a por relevância própria, porque muitas lojas fazem "OU" entre palavras;
   - abre as melhores páginas de produto e lê os dados schema.org, as especificações e os PDFs com nome
     (ex: "Ficha técnica").
   Qualquer outro domínio é bloqueado, incluindo redirecionamentos. O robots.txt é respeitado e há uma pausa
   entre pedidos.
4. O motor escolhe as referências e tem de **citar a fonte** de cada uma.
5. Validação automática:
   - **Um código que não está escrito, como termo inteiro, numa página consultada é descartado**: nunca se
     inventam códigos. Se nada se confirma, aparece "não encontrado".
   - Links e datasheets só ficam se forem de domínios permitidos e estiverem na fonte.
   - As rejeitadas nunca voltam, e há no máximo 3 alternativas.

Resultados por material, em ordem fixa: referência · marca · fornecedor · descrição · preço (com data) ·
datasheet · página de origem · confiança (exato / provável / alternativa / não encontrado).

## Funcionalidades

| | |
|---|---|
| Projetos | "Caixas" à esquerda, cada uma com o seu chat e a sua base `data\projetos\<id>\projeto.db` |
| Motor | Seletor sempre visível na barra superior. Fallback opcional para o outro motor, com aviso no chat |
| Comparação | Marque *Modo comparação*: os dois motores correm lado a lado, com tempo e custo. O registo e a taxa de acerto ficam no separador **Comparações** |
| Validação | Checkbox por linha → **Gravar marcadas**. **Rejeitar selecionadas** (ou botão direito) impede que voltem a ser sugeridas |
| orçamento.txt | Uma linha por material. Quantidade opcional: `10 x tubo 12 mm`, `disjuntor 16A ; 4`, `tubo - 3 un` |
| Fotos | Último recurso: só fica ativo depois de uma pesquisa falhar e se o motor tiver visão. A descrição da foto volta à pesquisa normal |
| Pedidos | Separador **Pedidos a fornecedores**: um rascunho de email por fornecedor para os itens validados sem preço. Só copiar, nunca enviar |
| Exportação | Excel, CSV (`;`, abre no Excel PT) e PDF |
| Rede local | Descoberta mDNS e sincronização por timestamp (last-writer-wins). Pedidos autenticados por HMAC. Sem servidor nem cloud |

Os prompts estão em `prompts\*.txt` e são iguais para os dois motores. Pode editá-los.

## Módulos (arquitetura)

Cada parte é um módulo independente; a pesquisa só os coordena.

| Módulo | Faz |
|---|---|
| `app/fontes/` | **Um módulo por site.** `base.py` define o contrato (pesquisar, ler produto, catálogo, listagens de categoria) e a `Fonte` genérica, que serve qualquer site; `sonepar.py` só tem o que é da Sonepar. Novo site com regras próprias = novo ficheiro + 1 linha em `MODULOS` (`fontes/__init__.py`). |
| `app/catalogo/` | **Índice local do catálogo de cada site** (`data/catalogos/<domínio>.db`): encontra o artigo a partir de palavras, com medidas (16a, 30ma, 2p, 2,5 mm2), secções e tipos de cabo (3G2,5, H07V-K), curvas e abreviaturas das lojas. Atualiza sozinho uma vez por semana. |
| `app/web.py` | Acesso à internet: só domínios permitidos, robots.txt, pausas, repetições, memória de páginas. |
| `app/extrator.py` | Lê referência de fabricante, marca e datasheet das páginas, sem IA, e ordena os candidatos. Se a página não mostrar a referência, procura-a na ficha técnica (só com rótulo, ou se for o mesmo código do nome/endereço). |
| `app/pdf_texto.py` | Texto das fichas técnicas em PDF, só com o Python base (usa o `pypdf` se estiver instalado). |
| `app/llm/` | Motores (Claude, compatível OpenAI). |
| `app/search.py` | Coordena: base local → catálogo/site → (motor) → resultados. |
| `app/db.py`, `sync.py`, `export.py`, `emails.py`, `orcamento.py` | Projetos, rede local, exportação, rascunhos, orçamento.txt. |
| `app/ui/` | Interface. |

Sonepar: o catálogo vem do mapa do site público (cerca de 124 mil produtos, ~15 s na 1.ª vez). O mapa abrevia os nomes
e ainda lista produtos que já não existem; por isso, em cada pesquisa, a app lê também as listagens das categorias
dos melhores candidatos (até 8 s por pesquisa, 3 páginas de cada vez). As listagens trazem o nome completo, a marca
e a referência do fabricante. Uma categoria lida até ao fim fica válida uma semana, e os produtos que não aparecem
nela deixam de ser sugeridos. Com o uso, o índice fica completo nas categorias que interessam.

## Testes

```powershell
scripts\correr_testes.bat            # todos
scripts\correr_testes.bat ui         # só os que têm "ui" no nome
scripts\correr_testes.bat -x         # para no primeiro erro (aceita opções do pytest)
```

89 testes em `scripts\testes`: um ficheiro por fase (`test_fase1…6_*.py`), avisos e motores, robustez (`test_robustez.py`), catálogo e fontes (`test_catalogo_fontes.py`)
(`test_avisos_motor.py`) e a interface (`test_ui.py`).
Usam sites e motores simulados, por isso não gastam créditos nem precisam de rede.

## Sites testados

| Site | Estado |
|---|---|
| loja.sonepar.pt | ✔ Pesquisa e páginas de produto (ref. fabricante, GTIN, especificações, ficha técnica). **Preços só com login**: os itens validados sem preço entram nos rascunhos de email. A pesquisa do site faz "OU" entre palavras e não ordena por relevância, por isso funciona melhor por código ou com termos curtos |
| efapel.pt, legrand.pt | ✔ Sites de fabricante |
| mauser.pt, pt.rs-online.com, leroymerlin.pt | ✖ Recusam pedidos automáticos (HTTP 403) |

## Limitações conhecidas

- **Sites com proteção anti-robô** (Cloudflare, etc.) ou que só mostram produtos com JavaScript **não podem
  ser pesquisados**. Exemplos testados: mauser.pt, pt.rs-online.com e leroymerlin.pt devolvem HTTP 403.
  Sites de fabricantes como efapel.pt e legrand.pt funcionam. A app mostra um aviso por site quando é
  recusada.
- A pesquisa local por semelhança é lexical (n-gramas), não semântica: "disjuntor" não encontra "MCB".
- O custo do Claude é estimado pelos tokens e pelos preços nas Definições. No OpenRouter é usado o custo
  real devolvido pela API.
- Para Claude Opus 5.5 / Sonnet 5.5 a app pede à API o *fallback* automático de modelo em caso de recusa
  por política (`fallbacks: "default"`).
