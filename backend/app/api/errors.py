from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler, request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from app.services.errors import ParkingError

WORKFLOW_PREFIXES = ("/api/v1/entry", "/api/v1/exit", "/api/v1/parking", "/api/v1/simulate", "/api/v1/admin", "/api/v1/gates", "/api/v1/auth", "/api/v1/cameras", "/api/v1/mqtt")


def is_workflow(request):
    return any(request.url.path == prefix or request.url.path.startswith(prefix + "/")
               for prefix in WORKFLOW_PREFIXES)


def register_error_handlers(app: FastAPI):
    @app.exception_handler(Exception)
    async def unexpected_error_handler(request: Request, error: Exception):
        # Starlette still propagates unexpected exceptions to server logging.
        # Do not leak database internals or plate data in the HTTP response.
        return JSONResponse(status_code=500, content={
            "error": {"code": "INTERNAL_ERROR", "message": "Unexpected server error", "details": None}
        })

    @app.exception_handler(ParkingError)
    async def parking_error_handler(request: Request, error: ParkingError):
        return JSONResponse(status_code=error.status_code, content={
            "error": {"code": error.code, "message": error.message, "details": None}
        }, headers={"Retry-After": "1"} if error.status_code == 503 else
           {"WWW-Authenticate": "Bearer"} if error.status_code == 401 else None)

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(request: Request, error: RequestValidationError):
        if not is_workflow(request):
            return await request_validation_exception_handler(request, error)
        details = [{"loc": list(item["loc"]), "type": item["type"], "msg": item["msg"]}
                   for item in error.errors()]
        return JSONResponse(status_code=422, content={
            "error": {"code": "VALIDATION_ERROR", "message": "Invalid request", "details": details}
        })

    @app.exception_handler(HTTPException)
    async def workflow_http_error_handler(request: Request, error: HTTPException):
        if not is_workflow(request):
            return await http_exception_handler(request, error)
        return JSONResponse(status_code=error.status_code, content={
            "error": {"code": "HTTP_" + str(error.status_code), "message": str(error.detail), "details": None}
        }, headers=error.headers)
