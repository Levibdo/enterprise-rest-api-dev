from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import (
    AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field, SecretStr, model_validator,
)


def trim(value):
    return value.strip(" ") if isinstance(value, str) else value


def visible(value: str) -> str:
    if not value.isprintable() or not value.strip():
        raise ValueError("Nome inválido")
    return value


def money(value: str) -> str:
    return format(Decimal(value), ".2f")


Id = Annotated[int, Field(gt=0, le=2**63 - 1)]
Code = Annotated[str, Field(pattern=r"^[A-Z0-9][A-Z0-9_-]{0,31}$"), BeforeValidator(trim)]
Name = Annotated[str, Field(min_length=1, max_length=120), BeforeValidator(trim),
                 AfterValidator(visible)]
Price = Annotated[str, Field(pattern=r"^[0-9]{1,10}(\.[0-9]{1,2})?$"), AfterValidator(money)]
Status = Literal["confirmed", "cancelled"]


class Schema(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)


Role = Literal["admin", "seller", "consultant"]


class Actor(Schema):
    id: Id
    role: Role


class CustomerCreate(Schema):
    code: Code
    name: Name
    active: bool = True


class Customer(CustomerCreate):
    id: Id


class ProductCreate(Schema):
    sku: Code
    name: Name
    price: Price
    active: bool = True


class Product(ProductCreate):
    id: Id


class CustomerPatch(Schema):
    name: Name | None = None
    active: bool | None = None

    @model_validator(mode="after")
    def nonempty(self):
        if not self.model_fields_set or any(getattr(self, k) is None for k in self.model_fields_set):
            raise ValueError("Informe alterações não nulas")
        return self


class ProductPatch(CustomerPatch):
    price: Price | None = None


class Line(Schema):
    product_id: Id
    quantity: int = Field(ge=1, le=9999)


class OrderCreate(Schema):
    customer_id: Id
    items: list[Line] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def distinct_products(self):
        if len({i.product_id for i in self.items}) != len(self.items):
            raise ValueError("Produto repetido")
        return self


class Item(Line):
    order_id: Id
    unit_price: Price
    subtotal: str


class Summary(Schema):
    id: Id
    customer_id: Id
    user_id: Id
    status: Status = "confirmed"
    created_at: datetime
    cancelled_at: datetime | None = None
    cancelled_by: Id | None = None
    total: str


class Order(Summary):
    items: tuple[Item, ...]


class Page[T](Schema):
    items: list[T]
    total: int
    page: int
    page_size: int


Username = Annotated[str, Field(pattern=r"^[a-z0-9_]{3,40}$"), BeforeValidator(trim)]
Password = Annotated[SecretStr, Field(min_length=12, max_length=128)]


class Login(Schema):
    username: Annotated[str, BeforeValidator(trim)]
    password: SecretStr


class Token(Schema):
    access_token: str = Field(repr=False)
    token_type: Literal["Bearer"] = "Bearer"
    expires_in: int = 900


class User(Actor):
    username: Username
    active: bool


class UserCreate(Schema):
    username: Username
    role: Role
    active: bool = True
    password: Password


class UserPatch(Schema):
    password: Password | None = None
    role: Role | None = None
    active: bool | None = None

    @model_validator(mode="after")
    def nonempty(self):
        if not self.model_fields_set or any(getattr(self, k) is None for k in self.model_fields_set):
            raise ValueError("Informe alterações não nulas")
        return self
