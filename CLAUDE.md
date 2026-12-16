# ArticLab: regras para o Claude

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
- Falha conhecida, a ignorar: `test_avisos_motor__time_limit_covers_the_retries`.
