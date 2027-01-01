import uuid
from collections.abc import Sequence

from sqlalchemy import ColumnElement, select, update

from components.compressors.models import Compressor
from components.core.repository import BaseRepository


class CompressorRepository(BaseRepository[Compressor]):
    """Queries only; access rules belong to the caller."""

    model = Compressor

    async def list_visible(
        self,
        organization_id: uuid.UUID | None,
        *,
        all_scopes: bool = False,
        include_inactive: bool = False,
    ) -> Sequence[Compressor]:
        """External definitions plus those of ``organization_id``; every
        definition when ``all_scopes``. Ordered by name."""
        query = select(Compressor)
        if not all_scopes:
            visible: ColumnElement[bool] = Compressor.organization_id.is_(None)
            if organization_id is not None:
                visible = visible | (
                    Compressor.organization_id == organization_id
                )
            query = query.where(visible)
        if not include_inactive:
            query = query.where(Compressor.is_active.is_(True))
        result = await self.session.scalars(
            query.order_by(Compressor.name_lower, Compressor.id)
        )
        return result.all()

    async def list_encrypted(self) -> Sequence[tuple[uuid.UUID, str]]:
        """Id and token of every definition with credentials, in every
        scope, including inactive ones."""
        result = await self.session.execute(
            select(Compressor.id, Compressor.encrypted_credentials)
            .where(Compressor.encrypted_credentials.is_not(None))
            .order_by(Compressor.id)
        )
        return [(row[0], row[1]) for row in result.all() if row[1] is not None]

    async def replace_token(
        self, compressor_id: uuid.UUID, old_token: str, new_token: str
    ) -> bool:
        """Swap the token only if it is still ``old_token``; leaves
        ``updated_at`` alone. False when the row changed meanwhile."""
        result = await self.session.execute(
            update(Compressor)
            .where(
                Compressor.id == compressor_id,
                Compressor.encrypted_credentials == old_token,
            )
            .values(
                encrypted_credentials=new_token,
                updated_at=Compressor.updated_at,
            )
            .execution_options(synchronize_session=False)
        )
        return bool(getattr(result, "rowcount", 0))
