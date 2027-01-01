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
from components.compressors.dependencies import build_compressor_service
from components.compressors.exceptions import (
    CompressorAccessDeniedError,
    CompressorInputError,
    CompressorNameConflictError,
    CompressorNotFoundError,
)
from components.compressors.schemas import (
    CompressorCreateSchema,
    CompressorSchema,
    CompressorTestSchema,
    CompressorUpdateSchema,
)
from components.compressors.service import CompressorService
from components.core.config import SettingsSchema
from components.core.exceptions import CredentialDecryptionError
from components.core.schemas import Principal
from components.mcp_servers.exceptions import (
    CredentialEncryptionNotConfiguredError,
)
from components.third_party.mcp.exceptions import (
    PUBLIC_REJECTION_MESSAGE,
    McpUrlRejectedError,
)

router = APIRouter(prefix="/compressors", tags=["compressors"])

# Prefix of the routes whose 422 answers must not echo the request (see
# ``api.app``): bodies carry secrets.
REDACTED_PREFIX = "/api/v1/compressors"


def get_compressor_service(
    session: SessionDep,
    settings: Annotated[SettingsSchema, Depends(get_settings_dependency)],
) -> CompressorService:
    return build_compressor_service(session, settings)


ServiceDep = Annotated[CompressorService, Depends(get_compressor_service)]
PrincipalDep = Annotated[Principal, Depends(get_principal)]

_NOT_FOUND = "Compressor not found"


def _storage_error(exc: Exception) -> HTTPException:
    """Messages are fixed or come from exceptions that never quote values."""
    if isinstance(exc, CompressorNameConflictError):
        return HTTPException(status.HTTP_409_CONFLICT, str(exc))
    if isinstance(exc, McpUrlRejectedError):
        return HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, PUBLIC_REJECTION_MESSAGE
        )
    if isinstance(exc, CompressorInputError):
        return HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc))
    if isinstance(exc, CredentialEncryptionNotConfiguredError):
        return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc))
    if isinstance(exc, CredentialDecryptionError):
        return HTTPException(status.HTTP_409_CONFLICT, str(exc))
    raise exc


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=CompressorSchema,
    summary="Create a compressor",
    description=(
        "`builtin` names an in-process library; `remote` is a service by "
        "URL (protocol `mcp` with a `compress` tool, or `http`). Created in "
        "the caller's organization; a superadmin creates an external one. "
        "Secrets are write-only."
    ),
    responses=errors(401, 409, 503),
)
async def create_compressor(
    body: CompressorCreateSchema, service: ServiceDep, principal: PrincipalDep
) -> CompressorSchema:
    try:
        item = await service.create_compressor(principal, body)
    except (
        CompressorNameConflictError,
        McpUrlRejectedError,
        CredentialEncryptionNotConfiguredError,
    ) as exc:
        raise _storage_error(exc) from None
    return CompressorSchema.model_validate(item)


@router.get(
    "",
    response_model=list[CompressorSchema],
    summary="List compressors",
    description=(
        "Own organization's and external compressors (all for a superadmin)."
    ),
    responses=errors(401),
)
async def list_compressors(
    service: ServiceDep,
    principal: PrincipalDep,
    include_inactive: bool = False,
) -> list[CompressorSchema]:
    items = await service.list_visible(principal, include_inactive)
    return [CompressorSchema.model_validate(i) for i in items]


@router.get(
    "/{compressor_id}",
    response_model=CompressorSchema,
    summary="Get a compressor",
    responses=errors(401, 404),
)
async def get_compressor(
    compressor_id: uuid.UUID, service: ServiceDep, principal: PrincipalDep
) -> CompressorSchema:
    try:
        item = await service.get_visible(principal, compressor_id)
    except CompressorNotFoundError:
        raise not_found(_NOT_FOUND) from None
    return CompressorSchema.model_validate(item)


@router.patch(
    "/{compressor_id}",
    response_model=CompressorSchema,
    summary="Update a compressor",
    description=(
        "Partial update; kind, library and protocol are fixed. Changing "
        "`auth` requires its secret again; `secret_args` replaces the "
        "stored object."
    ),
    responses=errors(401, 403, 404, 409, 503),
)
async def update_compressor(
    compressor_id: uuid.UUID,
    body: CompressorUpdateSchema,
    service: ServiceDep,
    principal: PrincipalDep,
) -> CompressorSchema:
    try:
        item = await service.update_compressor(principal, compressor_id, body)
    except CompressorNotFoundError:
        raise not_found(_NOT_FOUND) from None
    except CompressorAccessDeniedError as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc)) from None
    except (
        CompressorNameConflictError,
        McpUrlRejectedError,
        CompressorInputError,
        CredentialEncryptionNotConfiguredError,
        CredentialDecryptionError,
    ) as exc:
        raise _storage_error(exc) from None
    return CompressorSchema.model_validate(item)


@router.delete(
    "/{compressor_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Deactivate a compressor",
    description="Definitions are never deleted; this sets `is_active` false.",
    responses=errors(401, 403, 404),
)
async def deactivate_compressor(
    compressor_id: uuid.UUID, service: ServiceDep, principal: PrincipalDep
) -> Response:
    try:
        await service.deactivate_compressor(principal, compressor_id)
    except CompressorNotFoundError:
        raise not_found(_NOT_FOUND) from None
    except CompressorAccessDeniedError as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc)) from None
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{compressor_id}/test",
    response_model=CompressorTestSchema,
    summary="Test a compressor",
    description=(
        "Compresses a fixed sample with the stored credentials. A failure "
        "answers 200 with `ok` false and a normalized `error_kind`."
    ),
    responses=errors(401, 404),
)
async def test_compressor(
    compressor_id: uuid.UUID, service: ServiceDep, principal: PrincipalDep
) -> CompressorTestSchema:
    try:
        return await service.test_compressor(principal, compressor_id)
    except CompressorNotFoundError:
        raise not_found(_NOT_FOUND) from None
