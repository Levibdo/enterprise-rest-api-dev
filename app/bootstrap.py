"""Provisionamento único pelo terminal privado do operador."""
import sys
import warnings
from getpass import GetPassWarning, getpass

from fastapi import HTTPException
from pydantic import ValidationError

from app.auth import save
from app.postgres import PostgresRepository, make_engine
from app.schemas import UserCreate


def main():
    if not sys.stdin.isatty() or len(sys.argv) != 1:
        raise SystemExit("Use um terminal interativo sem argumentos.")
    warnings.simplefilter("error", GetPassWarning)
    try:
        username = input("Login do primeiro administrador: ")
        password = getpass("Senha: ")
        if password != getpass("Confirme a senha: "):
            raise SystemExit("Senhas diferentes.")
        data = UserCreate(username=username, password=password, role="admin")
        engine = make_engine()
        try:
            save(PostgresRepository(engine), data, bootstrap=True)
        finally:
            engine.dispose()
    except (ValidationError, GetPassWarning, EOFError, ValueError, HTTPException):
        raise SystemExit("Confira os campos, o terminal e se o banco está disponível e vazio.") from None
    print("Administrador criado.")


if __name__ == "__main__":
    main()
