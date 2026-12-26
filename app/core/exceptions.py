"""Every error leaves the API as {"error": {"code", "message", "details"}}."""
import logging

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

log = logging.getLogger("tomato")


class AppError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def _body(status, code, message, details=None):
    headers = {"WWW-Authenticate": "Bearer"} if status == 401 else None
    return JSONResponse({"error": {"code": code, "message": message, "details": details}},
                        status_code=status, headers=headers)


def register(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    def app_error(_: Request, e: AppError):
        return _body(e.status, e.code, e.message)

    @app.exception_handler(RequestValidationError)
    def invalid(_: Request, e: RequestValidationError):
        details = [{"field": ".".join(map(str, x["loc"])), "message": x["msg"]}
                   for x in e.errors()]
        return _body(422, "VALIDATION_ERROR", "Invalid request", jsonable_encoder(details))

    @app.exception_handler(HTTPException)
    def http_error(_: Request, e: HTTPException):
        return _body(e.status_code, "HTTP_ERROR", str(e.detail))

    @app.exception_handler(Exception)
    def unexpected(request: Request, e: Exception):
        log.exception("Unhandled error on %s", request.url.path)
        return _body(500, "INTERNAL_ERROR", "Something went wrong")
