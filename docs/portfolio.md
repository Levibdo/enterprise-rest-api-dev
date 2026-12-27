# Enterprise REST API · Material para apresentação

Repositório sanitizado de desenvolvimento: `Levibdo/enterprise-rest-api-dev`.

## Resumo profissional

Projeto de estudo de backend para um comércio fictício. A API registra pedidos,
preserva preços históricos e permite recuperar uma venda quando o cliente perde
a resposta. As 18 operações incluem autenticação, administração de usuários,
clientes, produtos e pedidos. A [demonstração](../README.md#demonstração-e-encerramento)
usa Docker Compose e Swagger em loopback.

## Currículo

**Enterprise REST API | Projeto pessoal de backend**
API REST em Python, FastAPI e PostgreSQL com autorização por perfil, pedidos
transacionais, idempotência e migrações Alembic. Validação com Docker Compose,
GitHub Actions e 44 testes automatizados, incluindo concorrência e persistência.

## Texto para LinkedIn

O que acontece se a conexão cair logo depois de confirmar uma venda?

Essa pergunta orientou meu projeto de estudo com FastAPI e PostgreSQL. A API associa
uma chave a cada tentativa de compra de um vendedor. Na demonstração, repetir o
pedido recupera a venda de R$ 27,70 mesmo depois de mudar o catálogo. Uma compra
nova com os mesmos itens custa R$ 31,20.

O projeto inclui três perfis de acesso, migrações e testes de integração por HTTP.
Também há um teste que provoca um erro no banco após inserir o primeiro item
e verifica se a transação foi desfeita.

Usei ChatGPT e Codex como apoio ao planejamento, à implementação e à revisão.
A demonstração usa dados fictícios e execução local.

## Competências demonstradas

| Competência | Evidência para mostrar |
|---|---|
| Contratos REST e validação | [Esquemas](../app/schemas.py) e [OpenAPI](../app/openapi.py) |
| Modelagem e evolução do banco | [Modelo físico](architecture.md) e [migrações](../migrations/versions/) |
| Transações e concorrência | [Adaptador PostgreSQL](../app/postgres.py) e [testes do banco](../tests/test_postgres.py) |
| Autenticação e autorização | [Autenticação](../app/auth.py) e [testes de segurança](../tests/security.py) |
| Integração e operação local | [Compose](../compose.yaml), [cliente HTTP](../tests/e2e.py) e [CI](../.github/workflows/postgresql.yml) |

## Roteiro de dois minutos

**0–20 s · Problema.** “Imagine que o vendedor enviou uma compra e perdeu a
conexão antes de receber a resposta. O banco pode ter confirmado a venda.
O objetivo da API é permitir uma nova tentativa sem duplicar o pedido.”

**20–45 s · Arquitetura.** Mostre o diagrama no README. “FastAPI recebe a chamada.
O servidor confere a identidade e o perfil, valida o corpo e executa as regras
comerciais. A aplicação e o banco rodam em contêineres separados. Só a API publica
uma porta em loopback.”

**45–80 s · Demonstração.** Mostre a captura da categoria Pedidos e o JSON fictício.
“Envio três itens com uma chave. Duas unidades a 10,25, três a 2,40 e um brinde
somam 27,70. Se eu mudar o primeiro preço para 12 reais e repetir a chave, recupero
o pedido anterior. Uma nova chave cria a segunda compra por 31,20.”

**80–105 s · Evidências.** Mostre o teste HTTP. “Duas chamadas simultâneas com
a mesma chave recebem 201 e 200 para o mesmo pedido. Outro teste força um erro
SQL após o primeiro item e confere se a reserva também foi revertida. A suíte
verifica os dados novamente após recriar os contêineres.”

**105–120 s · Limites.** “É um projeto local com dados fictícios e desenvolvimento
assistido por IA. Antes de expor o serviço eu avaliaria limitação de tentativas
de login e carga concorrente nos produtos mais vendidos.”

## Dez perguntas de entrevista

1. **Por que usar Decimal?** O preço entra como texto com escala validada.
   Decimal evita a aproximação binária de float. NUMERIC mantém a representação
   decimal no banco. Veja [esquemas](../app/schemas.py) e [modelos](../app/models.py).
2. **Como uma repetição é reconhecida?** A chave é única por autor. A API compara
   o cliente e os pares produto/quantidade ordenados. Alterar o conteúdo gera 409.
   Veja [place](../app/services.py).
3. **O que impede duas compras simultâneas iguais?** A chave primária da reserva
   e INSERT ON CONFLICT serializam a disputa. A segunda transação pode recuperar
   o pedido confirmado pela primeira. Veja [reserve](../app/postgres.py).
4. **Por que guardar o preço no item?** O catálogo muda. A venda guarda preço
   unitário e subtotal capturados sob bloqueio. A consulta histórica continua válida
   após uma atualização. Veja [serviço comercial](../app/services.py).
5. **Como comprovar rollback?** O teste provoca uma divisão por zero no PostgreSQL
   após gravar o primeiro item. Compara as contagens de pedidos, itens e reservas e
   reutiliza a chave. Veja [test_rollback_after_first_insert](../tests/test_postgres.py).
6. **O que fazer se o commit for incerto?** Repetir com a mesma identidade, chave
   e conteúdo. Um 503 não prova que houve rollback. O teste simula uma resposta
   perdida após um commit real. Veja [test_simulated_lost_ack](../tests/test_postgres.py).
7. **Como revogar um JWT antes de 15 minutos?** Trocar a senha incrementa a versão
   da credencial. A API compara essa versão com a do token a cada nova requisição.
   Uma requisição já autorizada pode terminar. Veja [current_actor](../app/auth.py).
8. **Qual a diferença entre 401 e 403?** Credencial ausente ou inválida resulta em
   401. Um consultor autenticado tentando criar um pedido recebe 403. Veja
   [rotas](../app/routes.py) e [testes HTTP](../tests/e2e.py).
9. **Como proteger o último administrador?** As escritas de usuários adquirem
   a mesma trava transacional. Se a alteração deixar o sistema sem administrador
   ativo, a transação reverte. Veja [save](../app/auth.py) e [concorrência](../tests/security.py).
10. **O que a recriação dos contêineres comprova?** O teste abre novas conexões,
    autentica novamente e consulta os pedidos no volume preservado. Isso verifica
    persistência, mas não testa restauração de backup. Veja [integração](../tests/integration.sh).

## Participação do mantenedor e da IA

O mantenedor definiu escopo e restrições, revisou entregas e registrou a validação
local no Linux Mint. ChatGPT auxiliou na organização do trabalho
e nas explicações técnicas. Codex produziu e revisou código, testes e documentação,
e executou verificações. A decisão de aprovação é do mantenedor.
Os textos acima descrevem um projeto pessoal. A experiência profissional, a
avaliação individual e os critérios de uma planilha externa não são inferidos
a partir da aprovação dos testes automatizados.
