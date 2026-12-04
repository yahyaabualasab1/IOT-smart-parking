from dataclasses import dataclass
import hashlib
import hmac

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import Role, Settings
from app.services.errors import ParkingError

bearer = HTTPBearer(auto_error=False, description="Opaque bearer token provisioned through environment configuration")


@dataclass(frozen=True)
class Principal:
    name: str
    role: Role


def authenticate_token(settings: Settings, token: str) -> Principal:
    if len(token) < 32 or len(token) > 1024:
        raise ParkingError("UNAUTHENTICATED", "Valid bearer credentials required", 401)
    digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
    matched = None
    for configured in settings.auth_principals:
        if hmac.compare_digest(digest, configured.token_sha256.get_secret_value()):
            matched = Principal(configured.name, configured.role)
    if matched is None:
        raise ParkingError("UNAUTHENTICATED", "Valid bearer credentials required", 401)
    return matched


def get_principal(request: Request, credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
    return authenticate_token(request.app.state.settings, credentials.credentials if credentials else "")


def require_roles(*roles: Role):
    def authorized(principal: Principal = Depends(get_principal)):
        if principal.role not in roles:
            raise ParkingError("FORBIDDEN", "Insufficient permissions", 403)
        return principal
    return authorized


READ_ROLES = (Role.ADMIN, Role.OPERATOR, Role.VIEWER)
read_access = require_roles(*READ_ROLES)
operator_access = require_roles(Role.ADMIN, Role.OPERATOR)
passage_access = require_roles(Role.ADMIN, Role.DEVICE)
admin_access = require_roles(Role.ADMIN)
device_access = require_roles(Role.ADMIN, Role.DEVICE)
