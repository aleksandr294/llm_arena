"""External MCP servers: managed by superadmins only.

The panel shows servers without an organization. Secrets are write-only:
``encrypted_credentials`` is never serialized and the two form-only inputs
``secret`` and ``secret_args`` are accepted on write and never returned; a
read shows only ``has_secret`` and ``secret_args_keys``. Every write goes
through ``McpServerService``, which validates and encrypts.
"""

import json
import uuid
from typing import Any

from fastadmin import AdminApiException, register
from fastadmin.models.schemas import ModelFieldWidgetSchema, WidgetType
from pydantic import ValidationError

from admin.core import ReadOnlyScopedAdmin, forbidden, principal_of
from components.core.config import get_settings
from components.core.database import session_scope
from components.core.enums import Role
from components.core.exceptions import CredentialDecryptionError
from components.mcp_servers.dependencies import build_mcp_server_service
from components.mcp_servers.enums import McpAuthType
from components.mcp_servers.exceptions import (
    CredentialEncryptionNotConfiguredError,
    McpServerInputError,
    McpServerNameConflictError,
    McpServerNotFoundError,
)
from components.mcp_servers.models import McpServer
from components.mcp_servers.schemas import (
    McpServerCreateSchema,
    McpServerUpdateSchema,
)

SECRET_FIELD = "secret"  # noqa: S105 - a form field name, not a secret
SECRET_ARGS_FIELD = "secret_args"  # noqa: S105 - a form field name
FORM_ONLY_FIELDS = frozenset({SECRET_FIELD, SECRET_ARGS_FIELD})
# Set by the server, never taken from a payload.
SERVER_SET_FIELDS = frozenset(
    {
        "id",
        "organization_id",
        "owner_id",
        "has_secret",
        "secret_args_keys",
        "created_at",
        "updated_at",
    }
)


def invalid(fields: list[str]) -> AdminApiException:
    # Pydantic messages quote the input (secrets included): name fields only.
    return AdminApiException(
        422, detail=f"Invalid value for: {', '.join(sorted(set(fields)))}."
    )


def json_object(payload: dict[str, Any], key: str) -> dict[str, Any] | None:
    """The object under ``key``, or None when absent or empty. A string is
    parsed as JSON (the panel's text inputs)."""
    value = payload.get(key)
    if value is None or value == "" or value == {}:
        return None
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            raise invalid([key]) from None
    if not isinstance(value, dict):
        raise invalid([key])
    return value or None


def non_empty_text(payload: dict[str, Any], key: str) -> str | None:
    value = payload.get(key)
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise invalid([key])
    return value


def auth_input(
    auth_type: str, params: dict[str, Any], secret: str | None
) -> dict[str, Any]:
    """The ``auth`` object for the schemas, from the flat panel inputs."""
    auth: dict[str, Any] = {"type": auth_type}
    if auth_type == McpAuthType.NONE.value:
        return auth
    if auth_type == McpAuthType.API_KEY_HEADER.value:
        auth["header_name"] = params.get("header_name")
    if auth_type == McpAuthType.BASIC.value:
        auth["username"] = params.get("username")
        auth["password"] = secret
    else:
        auth["secret"] = secret
    return auth


class SecretFormMixin(ReadOnlyScopedAdmin):
    """Write-only secret inputs shared by the MCP server and compressor
    panels. Not registered itself."""

    # --- form ---------------------------------------------------------------

    def get_model_fields_with_widget_types(
        self, with_m2m: bool | None = None
    ) -> list[ModelFieldWidgetSchema]:
        fields: list[ModelFieldWidgetSchema] = (
            super().get_model_fields_with_widget_types(with_m2m=with_m2m)
        )
        if with_m2m:
            return fields
        for field in fields:
            if field.name in SERVER_SET_FIELDS | {"is_active"}:
                field.form_widget_props = {
                    **field.form_widget_props,
                    "required": False,
                }
        return [
            *fields,
            ModelFieldWidgetSchema(
                name=SECRET_FIELD,
                column_name=SECRET_FIELD,
                is_m2m=False,
                is_pk=False,
                is_immutable=False,
                form_widget_type=WidgetType.PasswordInput,
                form_widget_props={
                    "required": False,
                    "label": "Secret (token, key or password; replaces)",
                },
                filter_widget_type=WidgetType.Input,
                filter_widget_props={"required": False},
            ),
            ModelFieldWidgetSchema(
                name=SECRET_ARGS_FIELD,
                column_name=SECRET_ARGS_FIELD,
                is_m2m=False,
                is_pk=False,
                is_immutable=False,
                form_widget_type=WidgetType.PasswordInput,
                form_widget_props={
                    "required": False,
                    "label": "Secret arguments (JSON object; replaces)",
                },
                filter_widget_type=WidgetType.Input,
                filter_widget_props={"required": False},
            ),
        ]

    def get_fields_for_serialize(self) -> set[str]:
        names: set[str] = super().get_fields_for_serialize()
        return names | FORM_ONLY_FIELDS

    def get_writable_field_names(self) -> set[str]:
        names: set[str] = super().get_writable_field_names()
        return names - FORM_ONLY_FIELDS - SERVER_SET_FIELDS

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

    # --- writes -------------------------------------------------------------


@register(McpServer)
class McpServerAdmin(SecretFormMixin):
    exclude = ("encrypted_credentials", "name_lower")
    list_display = ("name", "url", "transport", "auth_type", "is_active")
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

    async def save_model(
        self, id: Any, payload: dict[str, Any]
    ) -> dict[str, Any] | None:
        """Create (``id`` is None) or change. Only whitelisted keys are read
        from the payload; ownership and scope are never taken from it."""
        caller = self.caller()
        if not self._is_superadmin():
            raise forbidden()
        try:
            if id is None:
                server_id: uuid.UUID | None = await self._create(
                    caller.user_id, payload
                )
            else:
                server_id = await self._change(id, payload)
        except McpServerNameConflictError as exc:
            raise AdminApiException(409, detail=str(exc)) from None
        except CredentialEncryptionNotConfiguredError as exc:
            raise AdminApiException(409, detail=str(exc)) from None
        except CredentialDecryptionError:
            raise AdminApiException(
                409, detail="Stored credentials cannot be read."
            ) from None
        except McpServerInputError as exc:
            raise AdminApiException(422, detail=str(exc)) from None
        except McpServerNotFoundError:
            return None
        if server_id is None:
            return None
        result: dict[str, Any] | None = await self.orm_serialize_obj_by_id(
            server_id
        )
        return result

    async def _create(
        self, owner_id: uuid.UUID, payload: dict[str, Any]
    ) -> uuid.UUID:
        auth_type = payload.get("auth_type") or McpAuthType.NONE.value
        body: dict[str, Any] = {
            "name": payload.get("name"),
            "url": payload.get("url"),
            "transport": payload.get("transport"),
            "auth": auth_input(
                str(auth_type),
                json_object(payload, "auth_params") or {},
                non_empty_text(payload, SECRET_FIELD),
            ),
        }
        additional = json_object(payload, "additional_args")
        if additional is not None:
            body["additional_args"] = additional
        secret_args = json_object(payload, SECRET_ARGS_FIELD)
        if secret_args is not None:
            body["secret_args"] = secret_args
        try:
            data = McpServerCreateSchema.model_validate(body)
        except ValidationError as exc:
            raise invalid(error_fields(exc)) from None
        async with session_scope() as session:
            service = build_mcp_server_service(session, get_settings())
            # External server: no organization, whatever the payload says.
            server = await service.create(None, owner_id, data)
            return server.id

    async def _change(
        self, id: Any, payload: dict[str, Any]
    ) -> uuid.UUID | None:
        try:
            server_id = id if isinstance(id, uuid.UUID) else uuid.UUID(str(id))
        except ValueError:
            return None
        # The scoped read is the visibility check and tells what is stored.
        current = await self.orm_get_obj(server_id)
        if current is None:
            return None
        is_active = payload.get("is_active")
        if "is_active" in payload and not isinstance(is_active, bool):
            raise AdminApiException(422, detail="is_active must be a boolean.")
        if is_active is True and not current.is_active:
            raise AdminApiException(
                422, detail="A deactivated server cannot be reactivated."
            )

        body: dict[str, Any] = {
            key: payload[key]
            for key in ("name", "url", "transport")
            if payload.get(key) is not None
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
        # The form sends the whole row back: auth is replaced only when the
        # type or its parameters differ, or a new secret is given.
        if (
            secret is not None
            or auth_type != current.auth_type
            or params != current.auth_params
        ):
            body["auth"] = auth_input(auth_type, params, secret)
        try:
            data = McpServerUpdateSchema.model_validate(body)
        except ValidationError as exc:
            raise invalid(error_fields(exc)) from None
        async with session_scope() as session:
            service = build_mcp_server_service(session, get_settings())
            if data.model_fields_set:
                await service.update(server_id, data)
            if is_active is False and current.is_active:
                await service.deactivate(server_id)
        return server_id


def error_fields(exc: ValidationError) -> list[str]:
    fields = [str(e["loc"][0]) for e in exc.errors() if e["loc"]]
    return fields or ["arguments"]
