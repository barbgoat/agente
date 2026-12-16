# ArticLab: regras para o Claude

## Correções (regra fixa)

- Corrigir sempre a regra geral, nunca um produto. Um teste por regra nova. Cada caso novo entra na avaliação.

## Testes (regra fixa)

- Os testes estão todos em `scripts/testes/test_articlab.py`, com o nome `test_<área>__…`. Testes novos usam excertos de
  texto (de fichas, páginas) e sites falsos, sem acesso à internet.
- Em cada fase, criar os testes dessa fase (e os de regras que ainda não os tenham).
- Não correr a bateria nem testes isolados: quem os corre é o utilizador.
- No fim, dar um só comando para o terminal, com saída curta (só as falhas e o total), e dizer quantos testes novos
  foram criados.
- Parar e esperar pelo resultado. Não dizer que funciona nem fazer commit antes de o utilizador o colar.
- Se houver falhas, corrigir só essas e dar o comando só para esses testes. A bateria completa corre outra vez no fim.
- Não mudar o que um teste existente espera sem dizer porquê.
- Teste instável, a ignorar se falhar: `test_avisos_motor__time_limit_covers_the_retries` (mede tempos reais; cada
  pedido ao motor abre uma ligação nova, cerca de 0,35 s, que às vezes passa o limite do teste).
