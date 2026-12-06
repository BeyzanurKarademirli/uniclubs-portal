"""Describe the existing authentication dependencies without running them."""

from collections.abc import Iterator
from copy import deepcopy
from typing import Any

from fastapi.dependencies.models import Dependant

from app.core.deps import SAFE_METHODS, current_user, oauth2, optional_user
from app.core.security import ACCESS_COOKIE, CSRF_COOKIE, CSRF_HEADER
from app.modules.chat.csrf import VISITOR_CSRF_COOKIE

BEARER: dict[str, list[str]] = {oauth2.scheme_name: []}
SESSION: dict[str, list[str]] = {"SessionCookie": []}
SESSION_CSRF: dict[str, list[str]] = {"SessionCsrfCookie": [], "CsrfHeader": []}
VISITOR_CSRF: dict[str, list[str]] = {"VisitorChatCsrfCookie": [], "CsrfHeader": []}

_SCHEMES = {
    "SessionCookie": {
        "type": "apiKey",
        "in": "cookie",
        "name": ACCESS_COOKIE,
        "description": "Giriş yanıtında ayarlanan HttpOnly oturum çerezi.",
    },
    "SessionCsrfCookie": {
        "type": "apiKey",
        "in": "cookie",
        "name": CSRF_COOKIE,
        "description": "Oturum CSRF çerezi. Değeri X-CSRF-Token başlığıyla eşleşmelidir.",
    },
    "VisitorChatCsrfCookie": {
        "type": "apiKey",
        "in": "cookie",
        "name": VISITOR_CSRF_COOKIE,
        "description": "Sohbet CSRF ucunun verdiği imzalı ve süreli ziyaretçi çerezi.",
    },
    "CsrfHeader": {
        "type": "apiKey",
        "in": "header",
        "name": CSRF_HEADER,
        "description": "İlgili oturum veya sohbet ziyaretçi çerezindeki CSRF değerinin aynısı.",
    },
}


def _dependencies(dependant: Dependant) -> Iterator[Dependant]:
    for dependency in dependant.dependencies:
        yield dependency
        yield from _dependencies(dependency)


def document_security(
    document: dict[str, Any],
    operation: dict[str, Any],
    dependant: Dependant,
    method: str,
    extra: dict[str, Any],
) -> list[dict[str, str]]:
    dependencies = [dependency.call for dependency in _dependencies(dependant)]
    required = current_user in dependencies
    optional = optional_user in dependencies
    write = method.upper() not in SAFE_METHODS

    if "security" in extra:
        # Explicit alternatives describe the whole operation, including exceptional CSRF flows.
        operation["security"] = deepcopy(extra["security"])
    elif required or optional:
        session = {**SESSION, **SESSION_CSRF} if write else SESSION
        alternatives = [*operation.get("security", []), deepcopy(session)]
        if optional and not required:
            alternatives.append({})
        operation["security"] = alternatives

    for alternative in operation.get("security", []):
        for name in alternative:
            if name in _SCHEMES:
                schemes = document.setdefault("components", {}).setdefault("securitySchemes", {})
                schemes.setdefault(name, dict(_SCHEMES[name]))

    responses = operation["responses"]
    if required:
        responses.setdefault("401", {"description": "Geçerli oturum gerekli."})
    if ((required or optional) and write) or any(
        getattr(dependency, "required_roles", None) is not None for dependency in dependencies
    ):
        responses.setdefault("403", {"description": "Yetki veya CSRF doğrulaması başarısız."})

    # A description-only error uses the shared body. Explicit content or references win.
    references: list[dict[str, str]] = []
    for status in ("401", "403", "413", "503"):
        response = responses.get(status)
        if response is not None and "content" not in response and "$ref" not in response:
            schema: dict[str, str] = {}
            response["content"] = {"application/json": {"schema": schema}}
            references.append(schema)
    return references
