import logging
from typing import Annotated

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, JsonValue, WithJsonSchema
from sqlalchemy.exc import DataError, StatementError
from starlette.exceptions import HTTPException as StarletteHTTPException

log = logging.getLogger("uniclubs.errors")


class ErrorResponse(BaseModel):
    """İstek doğrulama ve uygulama hatalarının ortak HTTP gövdesi."""

    code: str
    message: str
    details: Annotated[JsonValue, WithJsonSchema({})]


class AppError(Exception):
    def __init__(self, status_code: int, code: str, message: str, details=None):
        self.status_code, self.code, self.message, self.details = (
            status_code,
            code,
            message,
            details,
        )


def conflict(message: str, code: str = "conflict") -> AppError:
    return AppError(409, code, message)


def _body(code: str, message: str, details=None) -> dict:
    return {"code": code, "message": message, "details": details}


def register_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app(_: Request, e: AppError):
        return JSONResponse(_body(e.code, e.message, e.details), e.status_code)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, e: StarletteHTTPException):
        return JSONResponse(_body(f"http_{e.status_code}", str(e.detail)), e.status_code)

    @app.exception_handler(RequestValidationError)
    async def _val(_: Request, e: RequestValidationError):
        details = [{"loc": x["loc"], "msg": x["msg"]} for x in e.errors()]
        return JSONResponse(_body("validation_error", "Geçersiz istek", details), 422)

    @app.exception_handler(StatementError)
    @app.exception_handler(OverflowError)
    async def _data(request: Request, e: Exception):
        # Veritabanının reddettiği değer (sütun sınırı, taşan tamsayı, NUL...) istemci hatasıdır;
        # asıl önlem şema doğrulamasıdır, bu son güvenlik ağıdır (500 yerine kodlu 422).
        # Kısıt ihlali, bağlantı hatası gibi diğer StatementError'lar gerçek sunucu hatasıdır.
        orig = getattr(e, "orig", None)
        if isinstance(e, DataError | OverflowError) or isinstance(orig, OverflowError):
            log.warning(
                "Veritabanı değeri reddetti: %s %s: %s", request.method, request.url.path, e
            )
            return JSONResponse(_body("invalid_value", "Geçersiz veya çok büyük değer"), 422)
        log.error("Veritabanı hatası: %s %s", request.method, request.url.path, exc_info=e)
        return JSONResponse(_body("internal_error", "Beklenmeyen hata"), 500)

    @app.exception_handler(Exception)
    async def _any(request: Request, e: Exception):
        # NFR-13: ayrıntı istemciye gösterilmez ama günlüğe yığın iziyle yazılır
        log.exception("Beklenmeyen hata: %s %s", request.method, request.url.path)
        return JSONResponse(_body("internal_error", "Beklenmeyen hata"), 500)
