# ArticLab: regras para o Claude

## Correções (regra fixa)

- Corrigir sempre a regra geral, nunca um produto. Um teste por regra nova. Cada caso novo entra na avaliação.
- As regras de pesquisa estão no `REGRAS.md` e os números no `regras.toml`. Uma regra nova ou mudada entra no
  `REGRAS.md` na mesma mudança, e o teste dela cita o número ("(regra 3.2)").

## Testes (regra fixa)

- Os testes estão todos em `scripts/testes/test_articlab.py`, com o nome `test_<área>__…`. Testes novos usam excertos de
  texto (de fichas, páginas) e sites falsos, sem acesso à internet.
- Em cada fase, criar os testes dessa fase (e os de regras que ainda não os tenham).
- Não correr a bateria nem testes isolados: quem os corre é o utilizador.
- No fim, dar um só comando para o terminal, com saída curta (só as falhas e o total), e dizer quantos testes novos
  foram criados. O comando corre só o que a mudança pode afetar, com `scripts\correr_testes.bat <grupos e áreas>`
  (grupos: `regras`, `pesquisa`, `interface`, `dados`; área = `test_<área>__`), e diz-se porquê. A bateria tem três
  níveis: 1 `rapida` (só as regras da pesquisa), 2 um grupo, 3 todos:
  - uma regra da pesquisa (`REGRAS.md`, `regras.toml`) a meio do trabalho: `rapida` e as áreas novas (no fim da
    mudança, a bateria completa);
  - só interface (`app/ui`): as áreas dos testes novos e o grupo `interface`;
  - serviços, sites, Exa, motor (`servicos`, `fontes`, `llm`, `extracao`, `infra`): as áreas novas e `pesquisa`;
  - projetos, cópias, sync, registos (`dados`, `sync`): as áreas novas e `dados`;
  - regras do domínio (`app/dominio`), uma mudança grande ou antes de um commit: a bateria completa.
- Parar e esperar pelo resultado. Não dizer que funciona nem fazer commit antes de o utilizador o colar.
- Se houver falhas, corrigir só essas e dar o comando `scripts\correr_testes.bat falhados` (só o que falhou da última
  vez). Antes do commit, a bateria completa.
- Uma área de testes nova entra num grupo do `.bat` (o teste `test_dependencias__cada_area_num_so_grupo` confirma) e,
  se só testar regras sem janelas, também em `N_RAPIDA`. Um grupo com mais de 400 testes divide-se em dois
  (`test_dependencias__tres_niveis_de_bateria`).
- Não mudar o que um teste existente espera sem dizer porquê.
- Teste instável, a ignorar se falhar: `test_avisos_motor__time_limit_covers_the_retries` (mede tempos reais; cada
  pedido ao motor abre uma ligação nova, cerca de 0,35 s, que às vezes passa o limite do teste).
