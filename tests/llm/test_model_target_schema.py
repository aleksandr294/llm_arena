import pytest
from pydantic import ValidationError

from components.third_party.llm.enums import ProviderName
from components.third_party.llm.schemas import ModelTargetSchema
from tests.security.helpers import NUL_TEXT


@pytest.mark.parametrize(
    "model", ["", "a" * 201, "a" * 300, "gpt\x00x", NUL_TEXT]
)
def test_rejects_hostile_model_name(model: str) -> None:
    with pytest.raises(ValidationError):
        ModelTargetSchema(provider=ProviderName.OPENAI, model=model)


def test_accepts_max_length_model_name() -> None:
    target = ModelTargetSchema(provider=ProviderName.OPENAI, model="a" * 200)
    assert len(target.model) == 200
