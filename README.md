# Enterprise REST API

Repositório sanitizado de desenvolvimento: `Levibdo/enterprise-rest-api-dev`.

**API de pedidos com preços históricos, controle de acesso e repetição segura de vendas.**

Uma venda pode ser confirmada pelo banco segundos antes de o cliente perder a conexão.
Se o vendedor reenviar a solicitação, como evitar um segundo pedido? E se alguém
alterar o preço do catálogo nesse intervalo? Este projeto de estudo resolve os dois
problemas com uma chave por autor e uma cópia do preço em cada item vendido.

A demonstração usa um comércio fictício, uma única moeda (BRL) e três perfis.
No cenário de referência, o primeiro pedido custa **R$ 27,70**. Depois de uma
alteração de preço, repetir a solicitação recupera a mesma venda. Uma nova compra
custa **R$ 31,20**. O histórico soma **R$ 58,90**, inclusive a venda cancelada.

[Contrato](docs/requirements.md) · [Modelo físico](docs/architecture.md) · [Dados fictícios](examples/commerce.json) · [Apresentação e entrevista](docs/portfolio.md) · [Licença MIT](LICENSE)

## Swagger UI

![Visão geral do Swagger com as cinco categorias e autorização Bearer](docs/images/swagger.png)

![Operações de pedidos com listagem, criação, detalhe, itens e cancelamento](docs/images/pedidos.png)

Capturas do Chromium em sessão isolada, sem autenticação. O TestClient forneceu
as respostas de `/docs` e `/openapi.json` da aplicação em memória. As imagens
mostram o contrato. Os testes HTTP com PostgreSQL verificam as operações.

## Arquitetura

```mermaid
flowchart LR
    C[Cliente HTTP ou Swagger] -->|127.0.0.1:8001| A[Uvicorn e FastAPI]
    subgraph Compose
        A --> B[Autenticação e autorização]
        B --> D[Pydantic e rotas]
        D --> E[Serviços comerciais]
        E --> F[Repositório SQLAlchemy]
        B --> F
        F -->|Psycopg| G[(PostgreSQL 16)]
        M[Alembic] -->|Migrações manuais| G
        G --> V[(Volume data)]
    end
```

| Camada | Versões do projeto |
|---|---|
| Execução | Python 3.12.14, Uvicorn 0.40.0, FastAPI 0.128.0, Pydantic 2.14.4 |
| Persistência | PostgreSQL 16.16 Alpine, SQLAlchemy 2.0.46, Psycopg 3.2.13, Alembic 1.18.3 |
| Segurança | argon2-cffi 25.1.0, PyJWT 2.12.1 |
| Verificação | unittest, HTTPX 0.28.1, Docker Compose v2 com --wait, GitHub Actions |

Consulte [dependências fixadas](requirements.txt), [ambiente de testes](requirements-dev.txt),
[Dockerfile](Dockerfile) e [Compose](compose.yaml).

### Modelo entidade-relacionamento

```mermaid
erDiagram
    CUSTOMERS ||--o{ ORDERS : realiza
    USERS ||--o{ ORDERS : registra
    USERS |o--o{ ORDERS : cancela
    ORDERS ||--|{ ORDER_ITEMS : contem
    PRODUCTS ||--o{ ORDER_ITEMS : identifica
    USERS ||--o{ ORDER_REQUESTS : reserva
    ORDERS |o--o| ORDER_REQUESTS : resolve
```

A chave de `order_items` combina pedido e produto. O vínculo com o pedido pode
ficar vazio durante a reserva em `order_requests`. A aplicação o completa antes
do commit. A chave composta por autor e chave de idempotência impede duas reservas
iguais. Consulte o [dicionário de dados](docs/architecture.md#dicionário-físico).

### Estrutura

| Caminho | Responsabilidade |
|---|---|
| [app/](app/) | Fábricas, configuração, rotas, autenticação, esquemas, serviços e persistência |
| [migrations/](migrations/) | Revisões Alembic 0001 (modelo) e 0002 (permissões de usuários) |
| [init.sql](init.sql) | Criação do papel da aplicação em volume vazio |
| [tests/](tests/) | Testes em memória, segurança, integração PostgreSQL e cliente HTTP |
| [examples/](examples/) | Vetores de venda e resultados esperados |
| [docs/](docs/) | Requisitos, decisões técnicas, imagens e material de apresentação |
| [.github/workflows/](.github/workflows/) | Integração e limpeza em caso de falha |

## Operações e matriz de permissões

Base `/api/v1`. Apenas o login é público. Todos os perfis consultam o mesmo conjunto
de dados comerciais. A administração de usuários é exclusiva de admin.

| Método | Recurso | admin | seller | consultant | Sucesso |
|---|---|---|---|---|---|
| POST | `/auth/login` | Sim | Sim | Sim | 200 |
| GET | `/users` | Sim | Não | Não | 200 |
| POST | `/users` | Sim | Não | Não | 201 |
| GET | `/users/{id}` | Sim | Não | Não | 200 |
| PATCH | `/users/{id}` | Sim | Não | Não | 200 |
| GET | `/customers` | Sim | Sim | Sim | 200 |
| POST | `/customers` | Sim | Só ativo | Não | 201 |
| GET | `/customers/{id}` | Sim | Sim | Sim | 200 |
| PATCH | `/customers/{id}` | Sim | Só nome | Não | 200 |
| GET | `/products` | Sim | Sim | Sim | 200 |
| POST | `/products` | Sim | Não | Não | 201 |
| GET | `/products/{id}` | Sim | Sim | Sim | 200 |
| PATCH | `/products/{id}` | Sim | Não | Não | 200 |
| GET | `/orders` | Sim | Sim | Sim | 200 |
| POST | `/orders` | Sim | Sim | Não | 201 ou 200 |
| GET | `/orders/{id}` | Sim | Sim | Sim | 200 |
| GET | `/orders/{id}/items` | Sim | Sim | Sim | 200 |
| POST | `/orders/{id}/cancel` | Sim | Só próprios | Não | 200 |

Listas aceitam `page` e `page_size` (1 a 100). Por exemplo,
`GET /api/v1/orders?status=confirmed&from=2025-01-01&to=2025-12-31&page=1&page_size=10`
combina filtros por interseção e considera dias inclusivos em UTC.

### Autenticação e integridade

O login verifica um hash Argon2id com salt individual e emite JWT Bearer HS256
por 900 segundos. Cada requisição protegida consulta atividade, perfil e versão
da credencial. A troca de senha incrementa essa versão. Uma trava transacional
impede rebaixar ou desativar o último administrador ativo.

Ao criar um pedido, envie `Idempotency-Key` com 8 a 64 caracteres alfanuméricos
ASCII, hífen ou sublinhado. A transação reserva a chave por autor, bloqueia o
cliente e os produtos em ordem estável, captura preços e grava pedido, itens e
vínculo. O servidor calcula valores com Decimal e persiste NUMERIC. Uma falha
antes do commit reverte também a reserva. Se a confirmação for incerta, repita
com o mesmo autor, chave, cliente e itens. A ordem dos itens não importa.
Conteúdo diferente para a mesma chave resulta em 409.

## Exemplos fictícios

Com autorização de administrador, envie JSON em `POST /api/v1/products`.

```json
{"sku":"P001","name":"Caderno Nuvem","price":"10.25"}
```

Resposta ilustrativa 201 com `Location: /api/v1/products/1` em catálogo novo.

```json
{"id":1,"sku":"P001","name":"Caderno Nuvem","price":"10.25","active":true}
```

Para reproduzir a [venda de referência](examples/commerce.json), use os IDs reais
do cliente e dos produtos de preços 10.25, 2.40 e 0.00. Envie
`POST /api/v1/orders` com `Idempotency-Key: venda-demo-01`.

```json
{"customer_id":1,"items":[{"product_id":1,"quantity":2},{"product_id":2,"quantity":3},{"product_id":3,"quantity":1}]}
```

Trecho da resposta 201, também recuperado com 200 na repetição antes do cancelamento.

```json
{"customer_id":1,"status":"confirmed","total":"27.70"}
```

Alterar a quantidade mantendo a chave devolve 409.

```json
{"error":{"code":"conflict","message":"Conflito com o estado atual.","fields":[]}}
```

## Linux Mint 22.2

Use Docker Engine com o plugin Compose v2 (suporte a --wait), Bash e Python 3.12.
Execute na raiz do projeto com um usuário já autorizado a acessar o Docker.

```bash
docker version
docker compose version
python3.12 --version
ss -ltn 'sport = :8001'
```

Se houver um serviço escutando em 8001, adie a demonstração em Compose. Não pare
outros projetos. Para o fluxo completo, siga a [instalação persistente](#instalação-persistente-local).
A execução em memória ao final é opcional e não exige o Docker.

## Instalação persistente local

Reserve o projeto enterprise-rest-api-dev e a porta 8001. Se houver conflito, adie
a inicialização e preserve os serviços existentes. Não reutilize um banco de
outro projeto.

Em instalação anterior, antes de executar os comandos Docker abaixo, mantenha as senhas
do banco e acrescente a chave uma única vez se ainda não existir no arquivo privado.

```bash
test -f .env && ! grep -q '^JWT_SECRET=' .env && python3.12 -c 'import secrets; print("JWT_SECRET="+secrets.token_hex(32))' >> .env
```

Na primeira instalação, crie o arquivo privado com o bloco abaixo. Em atualizações, pule este bloco.

```bash
(
  umask 077
  python3.12 - <<'PY'
from pathlib import Path
from secrets import token_hex
with Path(".env").open("x") as output:
    for key in ("POSTGRES_PASSWORD", "API_DB_PASSWORD", "JWT_SECRET"):
        output.write(key + "=" + token_hex(32) + "\n")
PY
)
```

Para instalar ou atualizar, faça backup do banco existente e execute as migrações antes de iniciar a API.

```bash
docker compose --profile manual config -q
docker compose build migrate api
docker compose up -d --wait db
docker compose run --rm migrate upgrade head
docker compose up -d --wait api
docker compose port api 8001
docker compose ps
```

O mapeamento esperado é `127.0.0.1:8001`. Confira os dois serviços saudáveis.
O banco usa pg_isready, a API consulta /openapi.json pelo loopback interno.
Esse teste HTTP confirma disponibilidade do contrato, sem consultar o banco.
A API roda como UID 10001, sem capabilities e com raiz somente leitura.
O entrypoint oficial do banco prepara o volume e reduz privilégios para postgres.
A rede backend é interna. Somente a API também participa da rede web.
O volume data pertence ao projeto Compose. Não altere o nome do projeto em uma
instalação existente nem troque as senhas do volume apenas editando o .env.

Preserve o arquivo e não imprima a configuração expandida. O banco não publica portas.
A API fica em http://127.0.0.1:8001/docs. Para parar somente essa instalação,
execute `docker compose stop` no diretório do projeto. O início da API não executa
migrações automaticamente. Consulte o [funcionamento das transações](docs/architecture.md).

## Primeiro acesso no Compose

Após migrar, em terminal privado interativo, execute uma vez no banco sem usuários.

```bash
docker compose run --rm --no-deps api python -m app.bootstrap
```

Escolha login de 3 a 40 letras ASCII minúsculas, dígitos ou sublinhados e senha
exclusiva de 12 a 128 caracteres. A senha não aparece no terminal. O comando recusa
argumentos e não recupera contas existentes. Guarde as credenciais em local seguro.

No Swagger local, envie username e password em POST /api/v1/auth/login. Copie apenas
access_token em Authorize e encerre a autorização ao terminar. Evite compartilhar
a tela, histórico ou exemplos gerados com credenciais. Após 15 minutos faça novo login.
Em /users, crie contas com username, password e role. PATCH aceita password, active
e role. Consulte a [matriz de permissões](docs/requirements.md). Vendedores podem
registrar pedidos e cancelar os próprios. Consultores apenas leem dados comerciais.

## Demonstração e encerramento

1. Em [Swagger](http://127.0.0.1:8001/docs), confira as cinco categorias. O contrato
   está em [/openapi.json](http://127.0.0.1:8001/openapi.json). A página usa recursos
   estáticos de CDN. Não envie o contrato ou credenciais a validadores externos.
2. Após autenticar, consulte GET /api/v1/users. Crie um cliente e um produto fictícios
   com os exemplos do Swagger. Use códigos inéditos e copie os IDs retornados.
3. Em POST /api/v1/orders, substitua os IDs do exemplo pelos IDs criados e informe
   uma chave inédita como `venda-demo-01`. Duas unidades a 10.25 produzem 20.50.
   Espere 201 na criação, 200 na repetição idêntica e 409 ao mudar apenas a quantidade
   mantendo a chave. A venda permanece no volume.
4. Saia de Authorize e feche a aba. GET /api/v1/users sem Bearer deve retornar 401.
   Execute `docker compose stop` para parar apenas os serviços deste projeto.
   Para retomar sem alterar o volume use `docker compose up -d --wait db api`.

Mantenha o serviço local. Não há limitação de taxa de login. Requisições já autorizadas
podem terminar durante a revogação. O Swagger pode manter dados na sessão do navegador.

## Testes e evidências

Foram registrados **44/44 testes aprovados no Linux Mint 22.2**, incluindo
integração real e limpeza após falha deliberada.

| Etapa | Casos | Cobertura |
|---|---:|---|
| Suíte principal | 36 | Arquitetura, regras, OpenAPI, JWT e cinco testes PostgreSQL |
| Segurança | 6 | Perfis, senhas, concorrência administrativa e revogação |
| HTTP real | 2 | Fluxo comercial e conferência após recriação |

### Integração real isolada

Com Docker Engine e Compose v2 com suporte a --wait, execute na raiz em Bash.

```bash
bash tests/integration.sh
```

O script gera credenciais, banco, projeto, rede e volume exclusivos. Não depende do
`.env` local. Por padrão, não publica portas e omite as duas fases HTTP externas.
Exercita ida e volta das migrações em banco vazio, autenticação, regras comerciais
e conferência dos dados após recriar o banco. Imagens e volumes consomem disco.

### Evidências da integração HTTP

Com a porta 8001 livre e o Docker local, execute na raiz do projeto.

```bash
CHECK_API_PORT=1 bash tests/integration.sh
```

O script verifica a disponibilidade antes de subir serviços. O projeto aleatório recebe
credenciais efêmeras e um volume próprio. A etapa de segurança cria três contas fictícias.
O [cliente HTTP](tests/e2e.py) autentica os três perfis no Uvicorn em loopback e usa
o PostgreSQL 16 do projeto. A venda tem três itens, seis unidades e total 27.70.
Duas requisições concorrentes retornam 201 e 200 para o mesmo pedido. Após a mudança
de preço, a segunda venda soma 31.20. A soma histórica de 58.90 inclui a cancelada.
A conferência repete login, filtros, paginação, itens e idempotência após recriar
banco e API. Sem CHECK_API_PORT, o script mantém os testes internos sem publicar portas.

- **Real:** chamadas TCP, respostas de erro, conflito 409, reversão de reserva após
  referência inválida e concorrência. O teste interno de rollback injeta uma divisão
  por zero real no PostgreSQL após o primeiro item. Confere pedidos, itens e reservas.
- **Simulado:** a perda de confirmação lança uma exceção após commit real. Não há
  interrupção física da rede. O teste de limpeza força saída 42 após subir o banco.
- **Privacidade e limpeza:** nas duas fases HTTP, os logs da API e do banco passam
  por verificação de segredos de teste, hashes e padrões JWT sem impressão do conteúdo.
  A verificação cobre esses padrões e momentos específicos. A saída normal e falhas
  tratáveis acionam a remoção de redes e contêineres do projeto temporário. O script
  verifica resíduos por rótulo e confirma a permanência do volume. O cenário usa um volume
  adicional para a falha deliberada. SIGKILL ou indisponibilidade do Docker podem
  impedir a limpeza. Confira o nome do projeto exibido pelo script.

### Testes em memória

Esta opção executa 31 testes, pula cinco de banco e omite as etapas separadas de segurança e HTTP.
Na raiz, com Python 3.12 e suporte a venv, use um ambiente novo. A instalação
requer acesso ao índice de pacotes com TLS válido. O arquivo de desenvolvimento
inclui as dependências da aplicação e HTTPX para o TestClient.

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pip check
.venv/bin/python -m unittest discover -s tests -v
```

A demonstração local usa apenas 127.0.0.1 na porta 8001. Se ela estiver ocupada,
adie a demonstração. Não interrompa outros serviços. Execute em primeiro plano.

```bash
API_ENV=local .venv/bin/python -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8001 --no-access-log
```

Abra http://127.0.0.1:8001/docs ou, em outro terminal, confira os contratos
e a recusa de acesso comercial sem identidade.

```bash
curl --noproxy '*' -fsS http://127.0.0.1:8001/openapi.json
curl --noproxy '*' -i http://127.0.0.1:8001/api/v1/products
```

O segundo comando deve retornar 401 e `WWW-Authenticate: Bearer`. Encerre
apenas o seu processo com Ctrl+C. A aplicação padrão não aceita identidades
por cabeçalhos de perfil. `API_ENV=test` também não libera acesso.
Somente os [testes](tests/test_commerce.py) injetam perfis fictícios em instâncias
próprias para exercitar as operações sem abrir portas.

## Limitações e evolução

O MVP atende um comércio local em BRL. Não cobre estoque, pagamentos, impostos
ou múltiplas organizações. Chaves de idempotência e volumes de teste acumulam
dados. Produtos muito disputados podem gerar espera por bloqueios. A versão em
memória não oferece as garantias transacionais do PostgreSQL.

Antes de considerar exposição externa, seria necessário avaliar TLS, limitação
de tentativas de login, gestão de segredos e observabilidade sem dados sensíveis.
Outras evoluções possíveis são testes de carga para produtos concorridos e uma
política de retenção que preserve a possibilidade de reconciliar pedidos antigos.
