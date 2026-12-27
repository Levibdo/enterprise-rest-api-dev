from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

ERRORS = {
    400: ("invalid_json", "JSON malformado."),
    401: ("unauthorized", "Autenticação necessária."),
    403: ("forbidden", "Acesso negado."),
    404: ("not_found", "Recurso não encontrado."),
    405: ("method_not_allowed", "Método não permitido."),
    409: ("conflict", "Conflito com o estado atual."),
    415: ("unsupported_media_type", "Envie conteúdo JSON."),
    422: ("invalid_request", "Verifique os campos informados."),
    500: ("internal_error", "Erro interno."),
    503: ("unavailable", "Serviço indisponível ou confirmação incerta. Repita o pedido com a mesma chave."),
}


def error(status, fields=(), headers=None):
    code, message = ERRORS.get(status, ERRORS[500])
    if status == 401:
        headers = {"WWW-Authenticate": "Bearer"}
    if status == 422 and any(f.endswith(".quantity") for f in fields):
        code, message = "invalid_quantity", "Quantidade fora do intervalo."
    return JSONResponse({"error": {"code": code, "message": message, "fields": list(fields)}},
                        status_code=status, headers=headers)


def install_errors(app: FastAPI):
    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        return error(exc.status_code, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError):
        fields = []
        for issue in exc.errors():
            if issue["type"] == "json_invalid":
                return error(400)
            # Não refletir chaves desconhecidas enviadas no corpo.
            if issue["type"] == "extra_forbidden":
                continue
            field = ""
            for part in issue["loc"][1:]:
                field += f"[{part}]" if isinstance(part, int) else ("." if field else "") + part
            if field:
                fields.append(field)
        return error(422, fields)

    @app.exception_handler(Exception)
    async def unexpected(request: Request, exc: Exception):
        return error(500)
