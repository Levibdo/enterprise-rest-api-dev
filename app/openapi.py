"""Metadados do contrato HTTP, sem alterar o processamento das requisições."""
from pydantic import BaseModel

from app.errors import ERRORS

TAGS = [
    {"name": "Autenticação", "description": "Login público. Use apenas o access_token em Authorize."},
    {"name": "Usuários", "description": "Administração de contas e perfis."},
    {"name": "Clientes", "description": "Cadastro e consulta de clientes."},
    {"name": "Produtos", "description": "Catálogo com preços em BRL, enviados como texto decimal."},
    {"name": "Pedidos", "description": "Vendas com preços históricos e cancelamento terminal."},
]
DESCRIPTION = """
Apenas o login é público entre as operações comerciais. Informe o JWT em Authorize
para enviar Authorization: Bearer nas demais chamadas. Validade de 900 segundos.
Use dados fictícios e não compartilhe o conteúdo do Swagger.

Listas em ordem crescente de ID, filtros exatos combinados e paginação a partir de 1.
Parâmetros desconhecidos ou repetidos retornam 422. PATCH exige pelo menos um campo
permitido, sem nulos. Envie corpos em JSON UTF-8. Método não permitido em rota
conhecida retorna 405 com código method_not_allowed no envelope de erro.
"""
PARAMETERS = {
    "id": "Identificador positivo do recurso no caminho.",
    "page": "Página solicitada, começando em 1.",
    "page_size": "Registros por página, de 1 a 100.",
    "active": "Filtrar pelo estado atual (true ou false).",
    "role": "Perfil atual do usuário.",
    "sku": "SKU exato do produto.",
    "code": "Código exato do cliente.",
    "customer_id": "Identificador do cliente do pedido.",
    "status": "Estado atual do pedido.",
    "from": "Primeiro dia de criação, inclusive, em UTC (AAAA-MM-DD).",
    "to": "Último dia de criação, inclusive, em UTC (AAAA-MM-DD).",
    "Idempotency-Key": "Chave por autor, 8 a 64 caracteres. Repita a mesma chave após 503.",
}
EXAMPLES = {
    "Login": {"username": "admin_demo", "password": ""},
    "UserCreate": {"username": "vendas_demo", "role": "seller", "password": ""},
    "UserPatch": {"active": False},
    "CustomerCreate": {"code": "C001", "name": "Loja Fictícia"},
    "CustomerPatch": {"name": "Loja Modelo"},
    "ProductCreate": {"sku": "P001", "name": "Caderno", "price": "10.25"},
    "ProductPatch": {"price": "12.00"},
    "OrderCreate": {"customer_id": 1, "items": [{"product_id": 1, "quantity": 2}]},
}


class ErrorDetail(BaseModel):
    code: str
    message: str
    fields: list[str]


class ErrorEnvelope(BaseModel):
    error: ErrorDetail


def operation(tag, summary, permissions, *extra):
    responses = {}
    for status in (401, 415, 422, 500, 503, *extra):
        code, message = ERRORS[status]
        response = {
            "model": ErrorEnvelope,
            "description": message,
            "content": {"application/json": {"example": {
                "error": {"code": code, "message": message, "fields": []}
            }}},
        }
        if status == 401:
            response["headers"] = {"WWW-Authenticate": {"schema": {"const": "Bearer"}}}
        responses[status] = response
    return dict(tags=[tag], summary=summary, description=permissions, responses=responses)


def customize(app):
    """Complementa o esquema gerado pelo FastAPI uma vez por instância."""
    generate = app.openapi

    def schema():
        if app.openapi_schema:
            return app.openapi_schema
        document = generate()
        components = document["components"]["schemas"]
        for name, example in EXAMPLES.items():
            model = components[name]
            model["examples"] = [example]
            if "password" in example:
                model["description"] = "Preencha a senha localmente. O exemplo deixa esse campo vazio."
            if name.endswith("Patch"):
                model["minProperties"] = 1
                for field in model["properties"].values():
                    # Campos opcionais no PATCH, mas o validador rejeita null explícito.
                    field.update(field.pop("anyOf")[0])
        for methods in document["paths"].values():
            for op in methods.values():
                for param in op.get("parameters", []):
                    param["description"] = PARAMETERS[param["name"]]
                    if param["name"] == "Idempotency-Key":
                        param["example"] = "venda-demo-01"
                if "201" in op["responses"]:
                    op["responses"]["201"]["headers"] = {
                        "Location": {"description": "Caminho do recurso criado.",
                                     "schema": {"type": "string"}}
                    }
        return document

    app.openapi = schema
