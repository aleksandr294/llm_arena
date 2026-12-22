import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status

from api.v1.docs import errors
from api.v1.utils import (
    SessionDep,
    get_principal,
    get_settings_dependency,
    not_found,
)
from components.core.config import SettingsSchema
from components.core.exceptions import CredentialDecryptionError
from components.core.schemas import Principal
from components.mcp_servers.dependencies import build_mcp_server_service
from components.mcp_servers.exceptions import (
    CredentialEncryptionNotConfiguredError,
    McpServerAccessDeniedError,
    McpServerInputError,
    McpServerNameConflictError,
    McpServerNotFoundError,
)
from components.mcp_servers.schemas import (
    McpServerCreateSchema,
    McpServerSchema,
    McpServerTestSchema,
    McpServerUpdateSchema,
)
from components.mcp_servers.service import McpServerService
from components.third_party.mcp.exceptions import (
    PUBLIC_REJECTION_MESSAGE,
    McpUrlRejectedError,
)

router = APIRouter(prefix="/mcp-servers", tags=["mcp-servers"])

# Prefix of the routes whose 422 answers must not echo the request (see
# ``api.app``): bodies carry secrets.
REDACTED_PREFIX = "/api/v1/mcp-servers"


def get_mcp_server_service(
    session: SessionDep,
    settings: Annotated[SettingsSchema, Depends(get_settings_dependency)],
) -> McpServerService:
    return build_mcp_server_service(session, settings)


ServiceDep = Annotated[McpServerService, Depends(get_mcp_server_service)]
PrincipalDep = Annotated[Principal, Depends(get_principal)]

_NOT_FOUND = "MCP server not found"


def _unprocessable(detail: str) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail)


def _storage_error(exc: Exception) -> HTTPException:
    """Mapping shared by create and update. Messages are fixed or come from
    exceptions that never quote values."""
    if isinstance(exc, McpServerNameConflictError):
        return HTTPException(status.HTTP_409_CONFLICT, str(exc))
    if isinstance(exc, McpUrlRejectedError):
        return _unprocessable(PUBLIC_REJECTION_MESSAGE)
    if isinstance(exc, McpServerInputError):
        return _unprocessable(str(exc))
    if isinstance(exc, CredentialEncryptionNotConfiguredError):
        return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc))
    if isinstance(exc, CredentialDecryptionError):
        return HTTPException(status.HTTP_409_CONFLICT, str(exc))
    raise exc


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=McpServerSchema,
    summary="Create an MCP server",
    description=(
        "Created in the caller's organization; a superadmin creates an "
        "external server visible to everyone. Secrets are write-only."
    ),
    responses=errors(401, 409, 503),
)
async def create_mcp_server(
    body: McpServerCreateSchema, service: ServiceDep, principal: PrincipalDep
) -> McpServerSchema:
    try:
        server = await service.create_server(principal, body)
    except (
        McpServerNameConflictError,
        McpUrlRejectedError,
        CredentialEncryptionNotConfiguredError,
    ) as exc:
        raise _storage_error(exc) from None
    return McpServerSchema.model_validate(server)


@router.get(
    "",
    response_model=list[McpServerSchema],
    summary="List MCP servers",
    description=(
        "Own organization's and external servers (all for a superadmin)."
    ),
    responses=errors(401),
)
async def list_mcp_servers(
    service: ServiceDep,
    principal: PrincipalDep,
    include_inactive: bool = False,
) -> list[McpServerSchema]:
    servers = await service.list_visible(principal, include_inactive)
    return [McpServerSchema.model_validate(s) for s in servers]


@router.get(
    "/{server_id}",
    response_model=McpServerSchema,
    summary="Get an MCP server",
    responses=errors(401, 404),
)
async def get_mcp_server(
    server_id: uuid.UUID, service: ServiceDep, principal: PrincipalDep
) -> McpServerSchema:
    try:
        server = await service.get_visible(principal, server_id)
    except McpServerNotFoundError:
        raise not_found(_NOT_FOUND) from None
    return McpServerSchema.model_validate(server)


@router.patch(
    "/{server_id}",
    response_model=McpServerSchema,
    summary="Update an MCP server",
    description=(
        "Partial update. Changing `auth` requires its secret again; "
        "`secret_args` replaces the stored object."
    ),
    responses=errors(401, 403, 404, 409, 503),
)
async def update_mcp_server(
    server_id: uuid.UUID,
    body: McpServerUpdateSchema,
    service: ServiceDep,
    principal: PrincipalDep,
) -> McpServerSchema:
    try:
        server = await service.update_server(principal, server_id, body)
    except McpServerNotFoundError:
        raise not_found(_NOT_FOUND) from None
    except McpServerAccessDeniedError as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc)) from None
    except (
        McpServerNameConflictError,
        McpUrlRejectedError,
        McpServerInputError,
        CredentialEncryptionNotConfiguredError,
        CredentialDecryptionError,
    ) as exc:
        raise _storage_error(exc) from None
    return McpServerSchema.model_validate(server)


@router.delete(
    "/{server_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Deactivate an MCP server",
    description="Definitions are never deleted; this sets `is_active` false.",
    responses=errors(401, 403, 404),
)
async def deactivate_mcp_server(
    server_id: uuid.UUID, service: ServiceDep, principal: PrincipalDep
) -> Response:
    try:
        await service.deactivate_server(principal, server_id)
    except McpServerNotFoundError:
        raise not_found(_NOT_FOUND) from None
    except McpServerAccessDeniedError as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc)) from None
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{server_id}/test",
    response_model=McpServerTestSchema,
    summary="Test an MCP server",
    description=(
        "Connects with the stored credentials and lists the tools. A failed "
        "connection answers 200 with `ok` false and a normalized "
        "`error_kind`; tool names and descriptions are untrusted text."
    ),
    responses=errors(401, 404),
)
async def test_mcp_server(
    server_id: uuid.UUID, service: ServiceDep, principal: PrincipalDep
) -> McpServerTestSchema:
    try:
        return await service.test_connection(principal, server_id)
    except McpServerNotFoundError:
        raise not_found(_NOT_FOUND) from None
