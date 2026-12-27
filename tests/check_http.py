"""Smoke HTTP no loopback do projeto de integração, sem enviar credenciais."""
import json
from http.client import HTTPConnection


def check(path, status):
    connection = HTTPConnection("127.0.0.1", 8001, timeout=5)
    try:
        connection.request("GET", path)
        response = connection.getresponse()
        if response.status != status:
            raise AssertionError(f"HTTP inesperado em {path}")
        return response.read()
    finally:
        connection.close()


if __name__ == "__main__":
    if b"SwaggerUIBundle" not in check("/docs", 200):
        raise AssertionError("Swagger indisponível")
    if "/api/v1/auth/login" not in json.loads(check("/openapi.json", 200))["paths"]:
        raise AssertionError("Contrato incompleto")
    if json.loads(check("/api/v1/users", 401))["error"]["code"] != "unauthorized":
        raise AssertionError("Falha no bloqueio anônimo")
    print("Loopback, Swagger, OpenAPI e bloqueio anônimo confirmados.")
