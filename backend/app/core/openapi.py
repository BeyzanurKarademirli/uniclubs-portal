"""FastAPI'nin ürettiği güvenlik ve hata sözleşmelerini tamamlar."""

from threading import Lock
from typing import Any

from fastapi import FastAPI
from fastapi.openapi.utils import validation_error_definition, validation_error_response_definition
from fastapi.routing import APIRoute, iter_route_contexts

from app.core.errors import ErrorResponse
from app.core.openapi_security import document_security

_SCHEMA_PREFIX = "#/components/schemas/"
_DEFAULT_422 = {
    "description": "Validation Error",
    "content": {"application/json": {"schema": {"$ref": _SCHEMA_PREFIX + "HTTPValidationError"}}},
}


def _uses_schema(value: object, reference: str) -> bool:
    if isinstance(value, dict):
        return any(_uses_schema(item, reference) for item in value.values())
    if isinstance(value, list):
        return any(_uses_schema(item, reference) for item in value)
    return isinstance(value, str) and (value == reference or value.startswith(reference + "/"))


class ErrorContractFastAPI(FastAPI):
    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._error_schema_lock = Lock()

    def openapi(self) -> dict[str, Any]:
        with self._error_schema_lock:
            cached = self.openapi_schema
            document = super().openapi()
            if document is not cached:
                self._apply_contracts(document)
            return document

    def _apply_contracts(self, document: dict[str, Any]) -> None:
        references: list[dict[str, str]] = []
        for section, routes in (("paths", self.routes), ("webhooks", self.webhooks.routes)):
            # FastAPI'nin de kullandığı rota bağlamı iç içe router öneklerini ve yanıtlarını içerir.
            operations = {}
            for route in iter_route_contexts(routes):
                if isinstance(route.original_route, APIRoute) and route.include_in_schema:
                    for method in route.methods or ():
                        operations[route.path_format, method.lower()] = route

            for (path, method), route in operations.items():
                extra = route.openapi_extra or {}
                operation = document[section][path][method]
                references.extend(
                    document_security(document, operation, route.dependant, method, extra)
                )
                extra_responses = extra.get("responses", {})
                if (
                    route.status_code == 422
                    or any(str(status) == "422" for status in route.responses)
                    or any(str(status) == "422" for status in extra_responses)
                ):
                    continue
                responses = operation["responses"]
                if responses.get("422") == _DEFAULT_422:
                    references.append(responses["422"]["content"]["application/json"]["schema"])

        if not references:
            return

        schemas = document.setdefault("components", {}).setdefault("schemas", {})
        error_name = ErrorResponse.__name__
        error_schema = ErrorResponse.model_json_schema()
        # Mevcut bir bileşen aynı adı taşıyorsa onun şemasını ve referanslarını koru.
        while error_name in schemas and schemas[error_name] != error_schema:
            error_name += "_"
        schemas.setdefault(error_name, error_schema)
        for reference in references:
            reference["$ref"] = _SCHEMA_PREFIX + error_name

        for name, definition in (
            ("HTTPValidationError", validation_error_response_definition),
            ("ValidationError", validation_error_definition),
        ):
            schema_ref = _SCHEMA_PREFIX + name
            if schemas.get(name) == definition and not _uses_schema(document, schema_ref):
                del schemas[name]
