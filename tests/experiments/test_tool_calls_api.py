"""Integration tests: need PostgreSQL (``DATABASE_URL``). Reading the
tool-call trace of a result through the API."""

import uuid

from sqlalchemy import select

from components.experiments.models import ExperimentResult, ExperimentToolCall
from tests.access import Actors
from tests.experiments.helpers import Factory, make_experiment

URL = "/api/v1/experiments"


async def _result_id(factory: Factory, experiment_id: uuid.UUID) -> uuid.UUID:
    async with factory() as s:
        result_id = await s.scalar(
            select(ExperimentResult.id)
            .where(ExperimentResult.experiment_id == experiment_id)
            .limit(1)
        )
        assert result_id is not None
        return result_id


async def add_trace(
    factory: Factory,
    result_id: uuid.UUID,
    entries: list[tuple[int, int, str, bool]],
) -> None:
    """``(round, position, output, is_error)`` per call, inserted out of
    order to prove the API sorts."""
    async with factory() as s:
        s.add_all(
            [
                ExperimentToolCall(
                    result_id=result_id,
                    round=r,
                    position=p,
                    tool="read",
                    arguments={"q": output},
                    output=output,
                    is_error=is_error,
                    latency_ms=2.5,
                )
                for r, p, output, is_error in reversed(entries)
            ]
        )
        await s.commit()


async def test_trace_is_returned_in_call_order(
    actors: Actors, session_factory: Factory
) -> None:
    experiment_id = await make_experiment(
        session_factory, cases=1, owner=actors.principal("staff_a")
    )
    result_id = await _result_id(session_factory, experiment_id)
    await add_trace(
        session_factory,
        result_id,
        [(1, 0, "a", False), (1, 1, "b", True), (2, 0, "c", False)],
    )
    client = await actors.client("staff_a")

    page = await client.get(
        f"{URL}/{experiment_id}/results/{result_id}/tool-calls"
    )

    assert page.status_code == 200
    body = page.json()
    assert body["total"] == 3
    items = body["items"]
    assert [(i["round"], i["position"]) for i in items] == [
        (1, 0),
        (1, 1),
        (2, 0),
    ]
    assert [i["output"] for i in items] == ["a", "b", "c"]
    assert [i["is_error"] for i in items] == [False, True, False]
    assert items[0]["arguments"] == {"q": "a"}
    assert items[0]["latency_ms"] == 2.5
    assert items[0]["output_truncated"] is False
    assert items[0]["result_id"] == str(result_id)

    second = await client.get(
        f"{URL}/{experiment_id}/results/{result_id}/tool-calls",
        params={"limit": 1, "offset": 1},
    )
    assert [i["output"] for i in second.json()["items"]] == ["b"]


async def test_result_without_trace_is_an_empty_page(
    actors: Actors, session_factory: Factory
) -> None:
    experiment_id = await make_experiment(
        session_factory, cases=1, owner=actors.principal("staff_a")
    )
    result_id = await _result_id(session_factory, experiment_id)
    client = await actors.client("staff_a")
    page = await client.get(
        f"{URL}/{experiment_id}/results/{result_id}/tool-calls"
    )
    assert page.status_code == 200
    assert page.json()["items"] == []
    assert page.json()["total"] == 0


async def test_trace_is_scoped_like_the_experiment(
    actors: Actors, session_factory: Factory
) -> None:
    experiment_id = await make_experiment(
        session_factory, cases=1, owner=actors.principal("staff_a")
    )
    result_id = await _result_id(session_factory, experiment_id)
    await add_trace(session_factory, result_id, [(1, 0, "secret", False)])
    outsider = await actors.client("admin_other")

    response = await outsider.get(
        f"{URL}/{experiment_id}/results/{result_id}/tool-calls"
    )

    assert response.status_code == 404
    assert "secret" not in response.text


async def test_result_of_another_experiment_is_404(
    actors: Actors, session_factory: Factory
) -> None:
    owner = actors.principal("staff_a")
    first = await make_experiment(session_factory, cases=1, owner=owner)
    second = await make_experiment(session_factory, cases=1, owner=owner)
    foreign = await _result_id(session_factory, second)
    await add_trace(session_factory, foreign, [(1, 0, "x", False)])
    client = await actors.client("staff_a")

    mixed = await client.get(f"{URL}/{first}/results/{foreign}/tool-calls")
    unknown = await client.get(
        f"{URL}/{first}/results/{uuid.uuid4()}/tool-calls"
    )

    assert mixed.status_code == 404
    assert mixed.json()["detail"] == "Result not found"
    assert unknown.status_code == 404


async def test_bad_pagination_is_422(
    actors: Actors, session_factory: Factory
) -> None:
    client = await actors.client("staff_a")
    response = await client.get(
        f"{URL}/{uuid.uuid4()}/results/{uuid.uuid4()}/tool-calls",
        params={"limit": 0},
    )
    assert response.status_code == 422
