# Arquitetura e persistência

## Fronteiras e convenções

- [app/main.py](../app/main.py) cria uma instância FastAPI por chamada. As rotas de clientes, produtos e pedidos estão sob `/api/v1`.
- [app/config.py](../app/config.py) lê `API_ENV` a cada criação, aceita `local` (padrão) e `test`, rejeita outros valores sem reproduzi-los. Depuração desativada. Nenhum ambiente seleciona um banco implicitamente.
- [app/models.py](../app/models.py) declara tabelas no mesmo `Base.metadata`. Nomes em inglês, tabelas no plural, colunas em snake_case e restrições com nomes determinísticos. A implementação PostgreSQL usa essas tabelas via SQLAlchemy Core em uma Session por operação.
- [requirements.in](../requirements.in) lista dependências diretas. [requirements.txt](../requirements.txt) fixa também as transitivas para o ambiente testado. Os testes usam unittest e o dialeto PostgreSQL do SQLAlchemy, com Psycopg na integração.

## Camada HTTP e testes em memória

[Rotas](../app/routes.py) verificam o perfil antes da leitura do corpo. A identidade fica em request.state. Somente os testes comerciais antigos substituem o resolvedor por um ator fictício.
O [envelope de erros](../app/errors.py) omite valores recebidos e detalhes de exceções.

Os [esquemas](../app/schemas.py) validam os campos e limitam a saída pública.
Os [serviços](../app/services.py) trabalham sobre os registros do [repositório](../app/repository.py)
obtido por dependência. A implementação em memória usa dicionários e uma trava por instância.
As chaves inteiras crescentes seguem a ordem de inserção, sem remoções. Itens seguem o ID do produto.

A trava serializa a verificação da chave, a leitura de preços e a gravação. O serviço monta
o pedido inteiro antes de gravar. A chave por autor aponta para o pedido, cujos itens imutáveis
permitem comparar cliente, produtos e quantidades sem incluir preço ou ordem de entrada.
Uma repetição após cancelamento devolve o estado atual. A versão em memória perde tudo
ao reiniciar e não compartilha dados entre processos. Não há rollback transacional,
garantia contra interrupção entre gravações ou prova de concorrência em PostgreSQL.

## Diagrama entidade-relacionamento

```mermaid
erDiagram
    CUSTOMERS ||--o{ ORDERS : realiza
    USERS ||--o{ ORDERS : registra
    USERS |o--o{ ORDERS : cancela
    ORDERS ||--|{ ORDER_ITEMS : contem
    PRODUCTS ||--o{ ORDER_ITEMS : identifica
    USERS ||--o{ ORDER_REQUESTS : reserva
    ORDERS |o--o| ORDER_REQUESTS : resolve
    CUSTOMERS {
        bigint id PK
        varchar code UK
    }
    PRODUCTS {
        bigint id PK
        varchar sku UK
        numeric price
    }
    USERS {
        bigint id PK
        varchar username UK
        integer credential_version
    }
    ORDERS {
        bigint id PK
        bigint customer_id FK
        bigint user_id FK
        bigint cancelled_by FK
        numeric total
    }
    ORDER_ITEMS {
        bigint order_id PK,FK
        bigint product_id PK,FK
        numeric unit_price
        numeric subtotal
    }
    ORDER_REQUESTS {
        bigint user_id PK,FK
        varchar idempotency_key PK
        jsonb canonical_body
        bigint order_id FK,UK
    }
```

Um cliente ou autor pode ter muitos pedidos. Cada pedido tem um cliente, um autor
e no máximo um responsável pelo cancelamento. Cada item liga um produto a um pedido.
O diagrama mostra a cardinalidade de negócio dos itens e a associação opcional durante
a reserva. Ao confirmar a venda, o serviço deverá garantir de 1 a 100 itens e uma reserva vinculada.

## Dicionário físico

Todos os campos são obrigatórios exceto os três explicitamente anuláveis.
As referências usam BIGINT, sem exclusão em cascata.

| Tabela | Campo e tipo | Garantia do modelo |
|---|---|---|
| customers, products, users, orders | id BIGINT | PK positiva, identidade própria GENERATED ALWAYS |
| customers, products, users | active BOOLEAN | Padrão verdadeiro |
| customers, products | name VARCHAR(120) | Sem controles, espaços externos ou conteúdo só branco |
| customers / products | code / sku VARCHAR(32) | Único por tabela, formato ASCII do contrato, inclusive inativos |
| products | price NUMERIC(12,2) | Preço atual entre zero e 9.999.999.999,99 |
| users | username VARCHAR(40), role VARCHAR(10) | Login único de 3 a 40 caracteres permitidos, perfil admin, seller ou consultant |
| users | password_hash TEXT, credential_version INTEGER | Verificador não vazio com leitura adiada, versão positiva inicialmente 1 |
| orders | customer_id, user_id | FKs para cliente e autor |
| orders | created_at TIMESTAMPTZ, status VARCHAR(9) | Instante da transação e estado inicial confirmed |
| orders | cancelled_at TIMESTAMPTZ, cancelled_by BIGINT | Ambos anuláveis, obrigatórios apenas em cancelled, instante não anterior à criação e FK para usuário |
| orders | total NUMERIC(18,2) | Valor finito de zero a 9.999.999.999.999.999,99 |
| order_items | order_id, product_id | FKs e PK composta, produto único por pedido |
| order_items | quantity INTEGER, unit_price NUMERIC(12,2) | 1 a 9.999 unidades e preço histórico no mesmo intervalo do catálogo |
| order_items | subtotal NUMERIC(16,2) | Igual à quantidade vezes o preço histórico |
| order_requests | user_id, idempotency_key VARCHAR(64) | FK para autor e PK composta, chave sensível à caixa com 8 a 64 caracteres |
| order_requests | canonical_body JSONB | Objeto para comparação de conteúdo, sem tokens ou credenciais |
| order_requests | order_id BIGINT | Anulável durante a reserva, único quando preenchido |

### Índices e idempotência

PKs e unicidades criam índices no PostgreSQL. Índices adicionais em pedidos por
cliente, autor e data apoiam filtros e consultas históricas. A PK de itens começa
pelo pedido. Um índice separado por produto permite a consulta inversa.

A unicidade de `(orders.id, orders.user_id)` permite referenciar esse par por
FK composta em `order_requests`. Uma reserva não pode apontar para o pedido de
outro autor. A FK direta para o usuário continua válida com `order_id` nulo.
A PK da reserva permite a mesma chave para autores distintos.

## Garantias e limites da integração PostgreSQL

- Validar tipo e escala antes da conversão para Decimal. PostgreSQL pode arredondar ao gravar NUMERIC. Capturar preços sob bloqueio, calcular subtotais e somar o pedido no servidor. A restrição de linha não verifica o agregado.
- Na mesma transação reservar a chave, bloquear cliente e produtos ativos em ordem estável, inserir venda e itens e vincular a reserva antes do commit. Falhas exigem rollback integral. O banco permite reserva nula transitória e não impede sozinho sua confirmação incompleta.
- Comparar cliente e pares produto/quantidade ordenados, sem preço de catálogo. JSONB não ordena listas. Conteúdo igual recupera o pedido atual, divergência retorna 409. Manter o vínculo após cancelamento e reconciliar confirmação incerta pela chave.
- A restrição de estado confere a linha atual. Impedir reabertura, alteração da auditoria, edição de preços históricos, exclusão física e reutilização de identificadores exige políticas de escrita. Serializar mudanças do último administrador ativo e incrementar a versão ao trocar senha. Carregamento adiado do hash não substitui controle de acesso nem esquema de resposta.
- Usar UTC na API. O banco é exclusivo do Compose, sem porta publicada. Os [testes](../tests/test_architecture.py) compilam DDL em memória. Os [testes PostgreSQL](../tests/test_postgres.py) usam o projeto isolado de integração.

## Unidade de trabalho

A fábrica create_postgres_app usa o [adaptador SQLAlchemy](../app/postgres.py).
A URL é construída com os campos separados, host interno db e credenciais do ambiente.
O pool valida conexões reutilizadas. A saída do contexto confirma a transação antes
de retornar da rota, ou reverte diante de exceção e fecha a sessão. O encerramento
da aplicação libera o pool. A API não recebe a senha de migração. O papel commerce_app
não pode excluir linhas ou editar os itens históricos. As permissões
de UPDATE nos pedidos ainda exigem a política de escrita da aplicação.

A reserva usa INSERT ON CONFLICT DO NOTHING e a PK por autor e chave. No isolamento
READ COMMITTED, a instrução aguarda uma transação concorrente na mesma chave.
Se houver vencedor, a consulta seguinte vê o vínculo confirmado. Se ele reverter,
a outra tentativa pode reservar a chave. O corpo JSONB contém cliente e itens
ordenados, sem preços. A chave não expira. O serviço bloqueia primeiro o cliente
e depois os produtos por ID crescente com FOR UPDATE. Isso serializa vendas que
compartilham essas linhas e pode limitar vazão. Cancelar bloqueia o pedido.
As listas usam filtros, contagem e paginação no PostgreSQL, e o detalhe carrega
no máximo os 100 itens permitidos por pedido na aplicação.

Conflito de unicidade retorna 409. Erro de integridade inesperado retorna 500.
Em indisponibilidade, timeout ou confirmação incerta, a resposta é 503.
Se a conexão cair durante o commit, repita a criação com a mesma identidade,
mesma chave e mesmo conteúdo. A repetição devolve 200 se já houver confirmação
ou 201 se a operação anterior foi desfeita. Não se deve inferir rollback pelo 503.
O teste de perda de resposta lança uma exceção após commit real, sem derrubar a rede.

A revisão Alembic 0001 congela o DDL e as permissões. O downgrade descarta as seis
tabelas e só é exercitado antes de inserir dados no banco efêmero. O SQL de
inicialização cria o papel apenas em volumes vazios. Alterar o ambiente não troca
as credenciais de um volume já inicializado.

## Autenticação e autorização

A [revisão 0002](../migrations/versions/0002_auth.py) amplia os privilégios por coluna
em users. A aplicação lê o verificador no login e escreve o hash Argon2id com salt
aleatório individual. Listas e detalhes projetam apenas id, username, role e active.
As escritas de usuários passam pela mesma trava consultiva transacional PostgreSQL
antes de verificar a tabela vazia ou conferir o administrador ativo após a alteração.
Um conflito reverte a transação. Essa proteção depende de todas as escritas seguirem
o protocolo da aplicação.

O [módulo de autenticação](../app/auth.py) assina JWT com HS256 e chave aleatória
externa de 32 bytes. Confere emissor, audiência, sujeito, versão, emissão e validade
de 900 segundos. A cada requisição consulta perfil, atividade e versão no banco.
A troca de senha incrementa a versão na mesma transação. Desativar bloqueia enquanto
a conta estiver inativa. Para revogar também após reativação, troque a senha.
Requisições já autorizadas podem terminar. Rotacionar a chave e recriar a API
invalida todos os tokens. Não há refresh, recuperação pública nem controle de taxa.
Use apenas em loopback. O Swagger e o cliente podem manter segredos na sessão.
