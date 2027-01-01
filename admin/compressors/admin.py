"""External compressors: managed by superadmins only.

Same write-only secret handling as the MCP server panel: ``secret`` and
``secret_args`` are form-only inputs, never returned; every write goes
through ``CompressorService``, which validates and encrypts.
"""

import uuid
from typing import Any

from fastadmin import AdminApiException, register
from fastadmin.models.schemas import ModelFieldWidgetSchema
from pydantic import ValidationError

from admin.core import ReadOnlyScopedAdmin, forbidden, principal_of
from admin.mcp_servers.admin import (
    FORM_ONLY_FIELDS,
    SECRET_ARGS_FIELD,
    SECRET_FIELD,
    SERVER_SET_FIELDS,
    McpServerAdmin,
    auth_input,
    error_fields,
    invalid,
    json_object,
    non_empty_text,
)
from components.compressors.dependencies import build_compressor_service
from components.compressors.exceptions import (
    CompressorInputError,
    CompressorNameConflictError,
    CompressorNotFoundError,
)
from components.compressors.models import Compressor
from components.compressors.schemas import (
    CompressorCreateSchema,
    CompressorUpdateSchema,
)
from components.core.config import get_settings
from components.core.database import session_scope
from components.core.enums import Role
from components.core.exceptions import CredentialDecryptionError
from components.mcp_servers.enums import McpAuthType
from components.mcp_servers.exceptions import (
    CredentialEncryptionNotConfiguredError,
)

_CREATE_KEYS = ("name", "kind", "builtin_name", "protocol", "url", "transport")


@register(Compressor)
class CompressorAdmin(ReadOnlyScopedAdmin):
    exclude = ("encrypted_credentials", "name_lower")
    list_display = ("name", "kind", "protocol", "url", "is_active")
    search_fields = ("name", "url")
    ordering = ("name",)
    readonly_fields = tuple(sorted(SERVER_SET_FIELDS - {"id"}))
    form_only_fields = FORM_ONLY_FIELDS

    def _is_superadmin(self) -> bool:
        principal = principal_of(self.user)
        return principal is not None and principal.role is Role.SUPERADMIN

    async def has_add_permission(self, user_id: Any = None) -> bool:
        return self._is_superadmin()

    async def has_change_permission(self, user_id: Any = None) -> bool:
        return self._is_superadmin()

    # The form fields are those of the MCP server panel.
    get_model_fields_with_widget_types = (
        McpServerAdmin.get_model_fields_with_widget_types
    )
    get_fields_for_serialize = McpServerAdmin.get_fields_for_serialize
    get_writable_field_names = McpServerAdmin.get_writable_field_names

    async def serialize_obj_attributes(
        self,
        obj: Any,
        attributes_to_serizalize: list[ModelFieldWidgetSchema],
        list_view: bool = False,
    ) -> dict[str, Any]:
        data: dict[str, Any] = await super().serialize_obj_attributes(
            obj,
            [
                f
                for f in attributes_to_serizalize
                if f.name not in FORM_ONLY_FIELDS
                and f.name != "encrypted_credentials"
            ],
            list_view=list_view,
        )
        return data

    async def save_model(
        self, id: Any, payload: dict[str, Any]
    ) -> dict[str, Any] | None:
        caller = self.caller()
        if not self._is_superadmin():
            raise forbidden()
        try:
            if id is None:
                item_id: uuid.UUID | None = await self._create(
                    caller.user_id, payload
                )
            else:
                item_id = await self._change(id, payload)
        except CompressorNameConflictError as exc:
            raise AdminApiException(409, detail=str(exc)) from None
        except CredentialEncryptionNotConfiguredError as exc:
            raise AdminApiException(409, detail=str(exc)) from None
        except CredentialDecryptionError:
            raise AdminApiException(
                409, detail="Stored credentials cannot be read."
            ) from None
        except CompressorInputError as exc:
            raise AdminApiException(422, detail=str(exc)) from None
        except CompressorNotFoundError:
            return None
        if item_id is None:
            return None
        result: dict[str, Any] | None = await self.orm_serialize_obj_by_id(
            item_id
        )
        return result

    async def _create(
        self, owner_id: uuid.UUID, payload: dict[str, Any]
    ) -> uuid.UUID:
        body: dict[str, Any] = {
            key: payload[key]
            for key in _CREATE_KEYS
            if payload.get(key) not in (None, "")
        }
        auth_type = payload.get("auth_type") or McpAuthType.NONE.value
        body["auth"] = auth_input(
            str(auth_type),
            json_object(payload, "auth_params") or {},
            non_empty_text(payload, SECRET_FIELD),
        )
        additional = json_object(payload, "additional_args")
        if additional is not None:
            body["additional_args"] = additional
        secret_args = json_object(payload, SECRET_ARGS_FIELD)
        if secret_args is not None:
            body["secret_args"] = secret_args
        try:
            data = CompressorCreateSchema.model_validate(body)
        except ValidationError as exc:
            raise invalid(error_fields(exc)) from None
        async with session_scope() as session:
            service = build_compressor_service(session, get_settings())
            if data.url is not None:
                await service._check_url(data.url)
            # External compressor: no organization, whatever the payload says.
            item = await service.create(None, owner_id, data)
            return item.id

    async def _change(
        self, id: Any, payload: dict[str, Any]
    ) -> uuid.UUID | None:
        try:
            item_id = id if isinstance(id, uuid.UUID) else uuid.UUID(str(id))
        except ValueError:
            return None
        current = await self.orm_get_obj(item_id)
        if current is None:
            return None
        is_active = payload.get("is_active")
        if "is_active" in payload and not isinstance(is_active, bool):
            raise AdminApiException(422, detail="is_active must be a boolean.")
        if is_active is True and not current.is_active:
            raise AdminApiException(
                422, detail="A deactivated compressor cannot be reactivated."
            )
        body: dict[str, Any] = {
            key: payload[key]
            for key in ("name", "url", "transport")
            if payload.get(key) not in (None, "")
            and payload[key] != getattr(current, key)
        }
        additional = payload.get("additional_args")
        if additional is not None and additional != "":
            body["additional_args"] = (
                json_object(payload, "additional_args") or {}
            )
        secret = non_empty_text(payload, SECRET_FIELD)
        secret_args = json_object(payload, SECRET_ARGS_FIELD)
        if secret_args is not None:
            body["secret_args"] = secret_args
        auth_type = str(payload.get("auth_type") or current.auth_type)
        params = json_object(payload, "auth_params")
        if params is None:
            params = dict(current.auth_params)
        if (
            secret is not None
            or auth_type != current.auth_type
            or params != current.auth_params
        ):
            body["auth"] = auth_input(auth_type, params, secret)
        try:
            data = CompressorUpdateSchema.model_validate(body)
        except ValidationError as exc:
            raise invalid(error_fields(exc)) from None
        async with session_scope() as session:
            service = build_compressor_service(session, get_settings())
            if data.url is not None:
                await service._check_url(data.url)
            if data.model_fields_set:
                await service.update(item_id, data)
            if is_active is False and current.is_active:
                await service.deactivate(item_id)
        return item_id
