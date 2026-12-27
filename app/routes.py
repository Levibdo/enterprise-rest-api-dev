import re
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Path, Query, Request, Response
from fastapi.routing import APIRoute
from pydantic import BeforeValidator

from fastapi.security import HTTPBearer
from starlette.concurrency import run_in_threadpool

from app import auth, services
from app.schemas import Login, Role, Token, User, UserCreate, UserPatch
from app.errors import error
from app.openapi import operation
from app.repository import Repository
from app.schemas import (
    Actor, Customer, CustomerCreate, CustomerPatch, Item, Order, OrderCreate,
    Page, Product, ProductCreate, ProductPatch, Status, Summary,
)


class CommercialRoute(APIRoute):
    """Autorizar antes de ler o corpo."""

    def get_route_handler(self):
        handle = super().get_route_handler()
        allowed = {p.alias for p in self.dependant.query_params}
        seller_writes = {"add_customer", "edit_customer", "add_order", "cancel_order"}

        reads = {"customers", "customer", "products", "product", "orders", "order", "items"}
        admin_only = {"add_product", "edit_product", "users", "user", "add_user", "edit_user"}

        async def guarded(request: Request):
            if self.name != "login":
                resolve = request.app.dependency_overrides.get(auth.current_actor, auth.current_actor)
                actor = await run_in_threadpool(resolve, request)
                if not isinstance(actor, Actor):
                    return error(401)
                if not (self.name in reads
                        or self.name in seller_writes and actor.role in {"admin", "seller"}
                        or self.name in admin_only and actor.role == "admin"):
                    return error(403)
                request.state.actor = actor
            params = request.query_params
            if set(params) - allowed or len(params.multi_items()) != len(params):
                return error(422)
            body = await request.body()
            if body:
                media = request.headers.get("content-type", "").split(";")[0].strip().lower()
                if media != "application/json":
                    return error(415)
                if not self.body_field:
                    return error(422)
                # FastAPI reutiliza o JSON armazenado na requisição.
                try:
                    body.decode("utf-8")
                    await request.json()
                except (ValueError, RecursionError):
                    return error(400)
            return await handle(request)

        return guarded


public = APIRouter(prefix="/api/v1", route_class=CommercialRoute)
router = APIRouter(prefix="/api/v1", route_class=CommercialRoute,
                   dependencies=[Depends(HTTPBearer(auto_error=False, bearerFormat="JWT"))])


def repository(request: Request) -> Repository:
    return request.app.state.repository


def integer(value):
    if isinstance(value, str) and re.fullmatch(r"[0-9]+", value):
        return int(value)
    if type(value) is int:
        return value
    raise ValueError("Inteiro esperado")


def iso(value):
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("Data inválida")
    return date.fromisoformat(value)


Repo = Annotated[Repository, Depends(repository)]
Identifier = Annotated[int, BeforeValidator(integer), Path(gt=0, le=2**63 - 1)]
Number = Annotated[int, BeforeValidator(integer), Query(gt=0, le=2**63 - 1)]
Size = Annotated[int, BeforeValidator(integer), Query(gt=0, le=100)]
Day = Annotated[date, BeforeValidator(iso)]
Active = Literal["true", "false"]
CodeFilter = Annotated[str, Query(pattern=r"^[A-Z0-9][A-Z0-9_-]{0,31}$")]
Key = Annotated[str, Header(alias="Idempotency-Key", pattern=r"^[A-Za-z0-9_-]{8,64}$")]


def paginate(rows, page, size):
    start = (page - 1) * size
    return dict(items=rows[start:start + size], page=page, page_size=size, total=len(rows))


@router.get("/customers", **operation("Clientes", "Listar clientes",
    "admin, seller e consultant."))
def customers(repo: Repo, page: Number = 1, page_size: Size = 20,
              active: Active | None = None, code: CodeFilter | None = None) -> Page[Customer]:
    with repo.transaction() as db:
        return db.page("customers", page, page_size, code=code,
                       active=None if active is None else active == "true")


@router.get("/customers/{id}", **operation("Clientes", "Consultar cliente",
    "admin, seller e consultant.", 404))
def customer(id: Identifier, repo: Repo) -> Customer:
    with repo.transaction() as db:
        return db.get("customers", id)


@router.post("/customers", status_code=201, **operation("Clientes", "Cadastrar cliente",
    "admin e seller. Somente admin pode criar cliente inativo. Código único.", 403, 409, 400))
def add_customer(data: CustomerCreate, request: Request, response: Response, repo: Repo) -> Customer:
    if not data.active and request.state.actor.role != "admin":
        raise HTTPException(403)
    with repo.transaction() as db:
        row = db.register("customers", data)
        response.headers["Location"] = f"/api/v1/customers/{row.id}"
        return row


@router.patch("/customers/{id}", **operation("Clientes", "Atualizar cliente",
    "admin e seller. Somente admin pode alterar active.", 403, 404, 400))
def edit_customer(id: Identifier, data: CustomerPatch, request: Request, repo: Repo) -> Customer:
    if data.active is not None and request.state.actor.role != "admin":
        raise HTTPException(403)
    with repo.transaction() as db:
        return db.update("customers", id, data.model_dump(exclude_unset=True))


@router.get("/products", **operation("Produtos", "Listar produtos",
    "admin, seller e consultant."))
def products(repo: Repo, page: Number = 1, page_size: Size = 20,
             active: Active | None = None, sku: CodeFilter | None = None) -> Page[Product]:
    with repo.transaction() as db:
        return db.page("products", page, page_size, sku=sku,
                       active=None if active is None else active == "true")


@router.get("/products/{id}", **operation("Produtos", "Consultar produto",
    "admin, seller e consultant.", 404))
def product(id: Identifier, repo: Repo) -> Product:
    with repo.transaction() as db:
        return db.get("products", id)


@router.post("/products", status_code=201, **operation("Produtos", "Cadastrar produto",
    "admin. SKU único. Preço não negativo com até duas casas decimais.", 403, 409, 400))
def add_product(data: ProductCreate, response: Response, repo: Repo) -> Product:
    with repo.transaction() as db:
        row = db.register("products", data)
        response.headers["Location"] = f"/api/v1/products/{row.id}"
        return row


@router.patch("/products/{id}", **operation("Produtos", "Atualizar produto",
    "admin. Alterar preço preserva pedidos anteriores.", 403, 404, 400))
def edit_product(id: Identifier, data: ProductPatch, repo: Repo) -> Product:
    with repo.transaction() as db:
        return db.update("products", id, data.model_dump(exclude_unset=True))


@router.get("/orders", **operation("Pedidos", "Listar pedidos",
    "admin, seller e consultant."))
def orders(repo: Repo, page: Number = 1, page_size: Size = 20,
           customer_id: Annotated[int | None, BeforeValidator(integer),
                                  Query(gt=0, le=2**63 - 1)] = None,
           status: Status | None = None, start: Annotated[Day | None, Query(alias="from")] = None,
           to: Day | None = None) -> Page[Summary]:
    if start and to and start > to:
        raise HTTPException(422)
    with repo.transaction() as db:
        return db.page("orders", page, page_size, customer_id=customer_id,
                       status=status, start=start, to=to)


@router.get("/orders/{id}", **operation("Pedidos", "Consultar pedido com itens",
    "admin, seller e consultant.", 404))
def order(id: Identifier, repo: Repo) -> Order:
    with repo.transaction() as db:
        return db.get("orders", id)


@router.get("/orders/{id}/items", **operation("Pedidos", "Listar itens do pedido em ordem de produto",
    "admin, seller e consultant.", 404))
def items(id: Identifier, repo: Repo, page: Number = 1, page_size: Size = 20) -> Page[Item]:
    with repo.transaction() as db:
        return paginate(list(db.get("orders", id).items), page, page_size)


def order_creation():
    metadata = operation("Pedidos", "Criar ou recuperar pedido",
        "admin e seller. De 1 a 100 produtos distintos, quantidades de 1 a 9999. Cliente ou produto inativo gera 409. Mesma chave e conteúdo recuperam o pedido, divergência gera 409.", 400, 403, 404, 409)
    metadata["responses"][200] = {"model": Order, "description": "Pedido recuperado pela chave."}
    return metadata


@router.post("/orders", status_code=201, **order_creation())
def add_order(data: OrderCreate, key: Key, request: Request, response: Response, repo: Repo) -> Order:
    if len(request.headers.getlist("idempotency-key")) != 1:
        raise HTTPException(422)
    with repo.transaction() as db:
        row, created = services.place(db, request.state.actor, key, data)
        if created:
            response.headers["Location"] = f"/api/v1/orders/{row.id}"
        else:
            response.status_code = 200
        return row


@router.post("/orders/{id}/cancel", **operation("Pedidos", "Cancelar pedido",
    "admin ou seller autor da venda. Sem corpo. Repetir preserva a auditoria.", 403, 404))
def cancel_order(id: Identifier, request: Request, repo: Repo) -> Order:
    with repo.transaction() as db:
        return services.cancel(db, request.state.actor, id)


@public.post("/auth/login", **operation("Autenticação", "Obter token de acesso",
    "Público. Credenciais inválidas ou conta inativa retornam 401. JWT Bearer por 15 minutos.", 400))
def login(data: Login, request: Request, response: Response, repo: Repo) -> Token:
    response.headers["Cache-Control"] = "no-store"
    return auth.login(repo, request.app.state.signing_key, data)


@router.get("/users", **operation("Usuários", "Listar usuários",
    "admin.", 403))
def users(repo: Repo, page: Number = 1, page_size: Size = 20,
          active: Active | None = None, role: Role | None = None) -> Page[User]:
    with repo.transaction() as db:
        return db.page("users", page, page_size, role=role,
                       active=None if active is None else active == "true")


@router.get("/users/{id}", **operation("Usuários", "Consultar usuário",
    "admin.", 403, 404))
def user(id: Identifier, repo: Repo) -> User:
    with repo.transaction() as db:
        return auth.user(db.session, id)


@router.post("/users", status_code=201, **operation("Usuários", "Cadastrar usuário",
    "admin. Login único e senha de 12 a 128 caracteres.", 403, 409, 400))
def add_user(data: UserCreate, response: Response, repo: Repo) -> User:
    result = auth.save(repo, data)
    response.headers["Location"] = f"/api/v1/users/{result.id}"
    return result


@router.patch("/users/{id}", **operation("Usuários", "Atualizar usuário",
    "admin. Trocar a senha revoga tokens anteriores. O último admin ativo não pode ser desativado ou rebaixado (409).", 403, 404, 409, 400))
def edit_user(id: Identifier, data: UserPatch, repo: Repo) -> User:
    return auth.save(repo, data, identifier=id)
