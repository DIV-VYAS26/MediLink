"""
FHIR-style error responses.

Routes under /fhir return a FHIR OperationOutcome at the top level of the body
(Content-Type application/fhir+json) instead of FastAPI's {"detail": ...}.
All other routes keep the default JSON error shape.
"""
from __future__ import annotations

import json
from typing import Any, Dict, List

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

FHIR_PREFIX = "/fhir"
FHIR_JSON = "application/fhir+json"
ERROR_CODE_SYSTEM = "http://namaste.ayush.gov.in/fhir/CodeSystem/error-code"
ERROR_EXTENSION_URL = "http://namaste.ayush.gov.in/fhir/StructureDefinition/error-detail"

_ISSUE_CODE_BY_STATUS = {
    400: "invalid",
    401: "login",
    403: "forbidden",
    404: "not-found",
    405: "not-supported",
    409: "conflict",
    413: "too-costly",
    422: "invalid",
    429: "throttled",
    503: "transient",
}


def is_fhir_path(path: str) -> bool:
    return path == FHIR_PREFIX or path.startswith(FHIR_PREFIX + "/")


def operation_outcome(issues: List[Dict[str, Any]]) -> Dict[str, Any]:
    return {"resourceType": "OperationOutcome", "issue": issues}


def _issue(status_code: int, diagnostics: str, severity: str = "error", **extra: Any) -> Dict[str, Any]:
    issue = {
        "severity": severity,
        "code": _ISSUE_CODE_BY_STATUS.get(status_code, "exception" if status_code >= 500 else "processing"),
        "diagnostics": diagnostics,
    }
    issue.update(extra)
    return issue


def _http_exception_body(exc: StarletteHTTPException) -> Dict[str, Any]:
    detail = exc.detail
    if isinstance(detail, dict) and detail.get("resourceType") == "OperationOutcome":
        return detail
    if isinstance(detail, dict):
        message = detail.get("message") or detail.get("error") or str(detail)
        issue = _issue(exc.status_code, str(message))
        if detail.get("error"):  # machine-readable error code in the standard issue.details element
            issue["details"] = {"coding": [{"system": f"{ERROR_CODE_SYSTEM}", "code": str(detail["error"])}]}
        outcome = operation_outcome([issue])
        extras = {k: v for k, v in detail.items() if k not in ("error", "message")}
        if extras:  # anything else (e.g. candidate lists) goes in a proper extension, not an unknown field
            outcome["extension"] = [{"url": f"{ERROR_EXTENSION_URL}", "valueString": json.dumps(extras, default=str)}]
        return outcome
    return operation_outcome([_issue(exc.status_code, str(detail))])


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(StarletteHTTPException)
    async def _http_exc(request: Request, exc: StarletteHTTPException):
        if is_fhir_path(request.url.path):
            return JSONResponse(
                status_code=exc.status_code,
                content=_http_exception_body(exc),
                headers=getattr(exc, "headers", None),
                media_type=FHIR_JSON,
            )
        body: Dict[str, Any] = {"detail": exc.detail}
        return JSONResponse(status_code=exc.status_code, content=body, headers=getattr(exc, "headers", None))

    @app.exception_handler(RequestValidationError)
    async def _validation_exc(request: Request, exc: RequestValidationError):
        if is_fhir_path(request.url.path):
            issues = [
                _issue(
                    422,
                    err.get("msg", "invalid request"),
                    expression=[".".join(str(p) for p in err.get("loc", []))],
                )
                for err in exc.errors()
            ]
            return JSONResponse(status_code=422, content=operation_outcome(issues), media_type=FHIR_JSON)
        if request.url.path.startswith("/api/auth/"):
            # Never echo passwords (including rejected input) in validation responses.
            issues = [{"field": ".".join(str(v) for v in e.get("loc", [])[1:]),
                       "message": e.get("msg", "Invalid value")} for e in exc.errors()]
            return JSONResponse(status_code=422, content={"detail": {"message": "Please check the form fields.", "fields": issues}})
        from fastapi.encoders import jsonable_encoder

        return JSONResponse(status_code=422, content={"detail": jsonable_encoder(exc.errors())})
