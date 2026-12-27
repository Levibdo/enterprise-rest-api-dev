# Contrato do MVP comercial · API REST v1

## Finalidade e limites

Uma equipe comercial fictícia precisa registrar pedidos sem perder o preço da venda quando o catálogo muda ou duplicar uma compra após falha de conexão. Administradores gerenciam cadastros e acessos, vendedores registram vendas e consultores conferem resultados. Todos pertencem a um único comércio local e enxergam os mesmos registros comerciais.

Este documento especifica comportamento futuro. A entrega atual consiste no contrato, nas [diretrizes](../AGENTS.md) e na [amostra fictícia](../examples/commerce.json). O MVP cobre clientes, catálogo, usuários, pedidos e cancelamento. Ficam fora estoque, pagamento, impostos, frete, descontos, integração externa, cadastro público e múltiplas moedas.

## Dados e invariantes

Campos de criação são obrigatórios salvo indicação explícita. Recusar nulos, campos desconhecidos e coerção de tipos. IDs são inteiros positivos de 64 bits gerados pelo servidor, imutáveis e nunca reutilizados. Cada entidade com `id` tem sua própria sequência. Referências usam o mesmo tipo. Strings de cadastro perdem espaços ASCII nas extremidades. Nomes preservam caixa e espaços internos, exigem 1 a 120 caracteres visíveis ou espaços e pelo menos um caractere não branco. Recusar controles. Não normalizar senhas.

| Recurso | Campo | Tipo e regra |
|---|---|---|
| Cliente | `id`, `code`, `name` | ID, código textual único imutável e nome |
| Produto | `id`, `sku`, `name` | ID, SKU textual único imutável e nome |
| Produto | `price` | Preço de catálogo em BRL, inclusive zero |
| Usuário | `id`, `username` | ID e login único imutável, 3–40 caracteres ASCII minúsculos, dígitos ou sublinhado |
| Usuário | `role` | Um de `admin`, `seller`, `consultant` |
| Usuário | `password` / `password_hash` | Entrada de 12 a 128 caracteres / verificador interno persistido, ambos omitidos na saída |
| Cliente, produto, usuário | `active` | Booleano, opcional na criação, padrão verdadeiro |
| Pedido | `id`, `customer_id`, `user_id` | ID, cliente informado e autor derivado da autenticação |
| Pedido | `created_at`, `status` | Instante UTC RFC 3339 e estado inicial `confirmed`, ambos do servidor |
| Pedido | `cancelled_at`, `cancelled_by` | Nulos até cancelar, depois instante UTC e ID do responsável |
| Pedido | `total` | Soma dos subtotais, calculada pelo servidor |
| Item | `order_id`, `product_id` | Chave composta, pedido atribuído pelo servidor e produto informado |
| Item | `quantity` | Inteiro JSON de 1 a 9.999, recusar booleanos, strings e frações |
| Item | `unit_price`, `subtotal` | Preço capturado e valor da linha calculado pelo servidor |

Código e SKU seguem `^[A-Z0-9][A-Z0-9_-]{0,31}$`, sem conversão numérica. Unicidade por recurso inclusive para inativos. Nomes podem repetir. Cada cliente e cada autor podem ter zero ou muitos pedidos. Cada pedido exige exatamente um cliente e um autor, além de 1 a 100 itens. Cada produto participa de zero ou muitos pedidos, uma vez por pedido. Proibir remoção física e exclusão em cascata. Desativar impede novas operações com o cadastro, preservando consulta histórica.

### Dinheiro

Transportar BRL em strings decimais com ponto. Entrada de preço com 1 a 10 dígitos ASCII inteiros e, opcionalmente, uma ou duas casas. Recusar sinal, expoente, vírgula, valores não finitos e escala excedente antes de converter. Normalizar `2.4` para `2.40`. Saída sempre com duas casas. Usar Decimal diretamente do texto, precisão de ao menos 28 dígitos, e NUMERIC exato no PostgreSQL.

Preços em NUMERIC(12,2) de 0 a 9.999.999.999,99. Subtotal = quantidade × preço capturado, NUMERIC(16,2). Total = soma dos subtotais, NUMERIC(18,2). Os limites de quantidade e itens cabem nesses tipos. Produtos e somas são exatos. Se necessária quantização de valor derivado, usar duas casas e empate afastado de zero (ROUND_HALF_UP), nunca arredondar entrada inválida. Rejeitar estouro com 422. O cliente não pode enviar preço, subtotal, total, autor ou estado no pedido.

## Contrato HTTP e autorização

Base `/api/v1`. JSON UTF-8. A tabela indica os perfis permitidos. A representa administrador, V vendedor e C consultor somente leitura comercial. Negar por padrão. Verificar autenticação e autorização antes de revelar existência de registros protegidos.

| Método e caminho relativo | Perfis | Corpo ou filtro específico | Sucesso |
|---|---|---|---|
| POST `/auth/login` | Público | `username`, `password` | 200 |
| GET `/customers`, `/customers/{id}` | A V C | Lista por `active`, `code` | 200 |
| POST `/customers` | A V | `code`, `name`, `active` opcional | 201 |
| PATCH `/customers/{id}` | A V | `name`. Só A altera `active` ou cria inativo | 200 |
| GET `/products`, `/products/{id}` | A V C | Lista por `active`, `sku` | 200 |
| POST `/products` | A | `sku`, `name`, `price`, `active` opcional | 201 |
| PATCH `/products/{id}` | A | `name`, `price`, `active` | 200 |
| GET `/users`, `/users/{id}` | A | Lista por `active`, `role` | 200 |
| POST `/users` | A | `username`, `password`, `role`, `active` opcional | 201 |
| PATCH `/users/{id}` | A | `password`, `role`, `active` | 200 |
| POST `/orders` | A V | `customer_id`, `items` de pares `product_id`, `quantity` e cabeçalho obrigatório `Idempotency-Key` | 201 ou 200 na repetição |
| GET `/orders`, `/orders/{id}` | A V C | Lista por `customer_id`, `status`, `from`, `to` | 200 |
| GET `/orders/{id}/items` | A V C | Lista dos itens em ordem de `product_id` | 200 |
| POST `/orders/{id}/cancel` | A V | Sem corpo. V apenas para pedido próprio | 200 |

PATCH exige pelo menos um campo permitido. Responder com o recurso atualizado. Criação devolve recurso e `Location` do detalhe. Pedido individual, criação e cancelamento incluem itens. Listagem de pedidos omite itens. Não oferecer escrita avulsa de itens ou DELETE. Impedir desativação ou rebaixamento do último administrador ativo, inclusive sob concorrência (409).

Listas usam `page` a partir de 1 e `page_size` de 1 a 100, padrões 1 e 20. Ordenar por ID crescente salvo itens. Envelope `{"items":[],"page":1,"page_size":20,"total":0}` com total após filtros e antes da paginação. Página além do fim retorna 200 e lista vazia. Combinar filtros por interseção, igualdade exata e booleanos `true` ou `false`. Datas ISO AAAA-MM-DD inclusivas sobre `created_at` em UTC. Rejeitar parâmetros desconhecidos, repetidos, período invertido ou limites inválidos com 422.

### Autenticação e proteção

Provisionar o primeiro administrador por operação local controlada, com segredo externo. Senhas com Argon2id, salt individual e biblioteca mantida. Login válido devolve apenas `access_token`, `token_type` igual a `Bearer` e `expires_in` igual a 900 segundos. Exigir `Authorization: Bearer <token>` nas demais rotas. Usar JWT assinado com algoritmo fixado pelo servidor, chave externa, validação de assinatura, emissor, audiência, sujeito, emissão e expiração. Sem renovação no MVP. Revalidar atividade e perfil atuais a cada requisição. Trocar senha invalida tokens anteriores mediante versão interna de credencial. Login inválido e conta inativa recebem a mesma mensagem genérica.

Executar localmente em Linux Mint 22.2 com Python 3.12 isolado, FastAPI e PostgreSQL dedicado em Docker Compose. API em 127.0.0.1, banco sem porta publicada. Consultas parametrizadas. Credenciais externas ao repositório e à imagem. Somente dados fictícios. Logs limitados a identificador de requisição, método, padrão de rota, status e duração. Omitir conteúdo de entrada, tokens, hashes, segredos e detalhes internos de exceções.

### Falhas

Formato comum de erro, com código estável, mensagem em português e campos inválidos sem reproduzir valores.

```json
{"error":{"code":"invalid_quantity","message":"Quantidade fora do intervalo.","fields":["items[0].quantity"]}}
```

| HTTP | Aplicação |
|---|---|
| 400 | JSON malformado |
| 401 | Login inválido, token ausente, inválido, expirado ou usuário inativo. Em rota protegida incluir `WWW-Authenticate: Bearer` |
| 403 | Perfil autenticado sem permissão, inclusive cancelamento de outro vendedor |
| 404 | Recurso ou referência inexistente |
| 405 | Método não permitido em rota conhecida |
| 409 | Unicidade, cadastro comercial inativo, último administrador ou conflito de idempotência |
| 415 | Corpo com tipo de mídia diferente de JSON |
| 422 | Estrutura ou valor inválido, item repetido, chave ausente ou inválida |
| 500 / 503 | Falha interna inesperada / indisponibilidade ou confirmação incerta |

## Pedido, transação e repetição

1. Validar estrutura e `Idempotency-Key` opaca de 8–64 caracteres ASCII alfanuméricos, hífen ou sublinhado. A chave distingue caixa. Escopo permanente por autor e criação de pedido. Comparar conteúdo canônico pelo cliente e pares produto/quantidade ordenados por produto. Não incluir preços de catálogo.
2. Serializar tentativas da mesma chave com restrição única no banco. Se já confirmada, conteúdo igual retorna 200 e o mesmo pedido no estado atual, sem recalcular preços nem revalidar cadastros comerciais. Conteúdo diferente retorna 409. Chaves diferentes permitem compras iguais.
3. Para uma venda nova, em uma transação reservar a chave, bloquear o cliente e os produtos em ordem estável de ID, conferir existência e atividade e capturar preços sob bloqueio. Calcular valores, inserir pedido e itens, associar a chave e confirmar tudo junto. Só então retornar 201. Uma alteração posterior de catálogo não muda itens antigos.
4. Falha antes do commit desfaz tudo, inclusive a reserva. Com duas requisições iguais concorrentes e bem-sucedidas, uma cria e a outra recupera. Se a primeira reverter, a outra pode criar. Em confirmação incerta, retornar 503 se possível e repetir com a mesma chave para reconciliar.
5. Única transição permitida, `confirmed` → `cancelled`. Em transação, bloquear o pedido e registrar uma vez o instante e o responsável. Repetir cancelamento autorizado retorna 200 sem alterar a auditoria. Cancelamento é terminal. Preservar valores e itens consultáveis. Não reabrir nem editar pedidos.

## Amostra e critérios mensuráveis

O [JSON](../examples/commerce.json) descreve o estado inicial e vetores de teste, sem senhas ou tokens. Os usuários são projeções públicas para o administrador. Somente `sale.body` vai no corpo do POST. Usar o usuário indicado e enviar a chave no cabeçalho. `expected` é uma projeção parcial da resposta. Cada caso negativo parte da venda original já confirmada, em cenário independente, com chave nova exceto nos testes de repetição e conflito. Substituir o primeiro produto ou quantidade quando indicado. Para duplicidade de item, acrescentar o produto 2 com uma unidade. Os dois últimos casos são criação de produto com SKU repetido e alteração de preço do produto 1, por administrador.

| Aceite futuro | Resultado observável |
|---|---|
| CA01 · Venda | 201, um pedido confirmado, três linhas e seis unidades. Em centavos, 2 × 1025 + 3 × 240 + 1 × 0 = 2770. Total `27.70` |
| CA02 · Repetição | Mesmo corpo, inclusive em outra ordem, 200 e mesmo ID. Mudar a primeira quantidade para 1 com a mesma chave dá 409. Permanecem um pedido e três itens |
| CA03 · Histórico | Administrador muda P001 para `12.00`. Repetição retorna `27.70`. Nova chave cria outro pedido de 2 × 1200 + 720 = 3120 centavos. Dois pedidos, seis linhas, soma `58.90` |
| CA04 · Validação | Nos dez vetores `cases`, conferir cada HTTP previsto. Nenhum novo pedido ou item. SKU duplicado dá 409 e preço `1.005` dá 422 sem mudar catálogo |
| CA05 · Limites | Lista vazia ou 101 itens, quantidades 0 e 10000, preço negativo e total enviado dão 422. Um item gratuito com quantidade 9999 dá 201 e total `0.00` |
| CA06 · Atomicidade | Simular erro SQL após inserir o primeiro item. Zero novos pedidos, itens e chaves confirmadas. Repetição corrigida pode criar. Duas chamadas concorrentes iguais produzem um único pedido |
| CA07 · Cancelamento | Duas chamadas autorizadas dão 200, mesmo instante, mesmo responsável, três linhas e total original. Consulta por `status=confirmed` exclui o cancelado |
| CA08 · Segurança | Token expirado dá 401. Consultor criando pedido e vendedor alterando preço recebem 403. Nenhuma resposta expõe senha ou hash. Logs sem credenciais |
| CA09 · Paginação | Quatro produtos com `page_size=2` dão duas páginas de dois IDs distintos cada. Terceira vazia com total 4. Filtro `active=true` retorna três produtos |
| CA10 · Erros | JSON truncado dá 400, SKU ausente dá 422, pedido inexistente dá 404 e DELETE de pedido existente dá 405. Todos no envelope documentado |

Nesta etapa validar os arquivos, a sintaxe JSON, as referências e os cálculos. Os testes HTTP, de banco e de concorrência dependem da implementação posterior.
