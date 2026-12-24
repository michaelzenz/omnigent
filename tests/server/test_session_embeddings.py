import json

import pytest

from omnigent.server.schemas import SessionListItem
from omnigent.server.session_discovery import discover
from omnigent.server.session_embeddings import SessionEmbeddings, pack_vector, unpack_vector
from omnigent.stores.conversation_store.sqlalchemy_store import SqlAlchemyConversationStore


@pytest.mark.parametrize("values", [[], [0.0], [float("nan")], [float("inf")], [1.0] * 3073])
def test_reject_unusable_embeddings(values: list[float]) -> None:
    with pytest.raises(ValueError):
        pack_vector(values)


def test_vector_length_and_direction() -> None:
    assert unpack_vector(pack_vector([3, 4])) == pytest.approx((0.6, 0.8))


@pytest.mark.asyncio
async def test_session_similarity_reuses_unchanged_work_and_respects_endpoint(db_uri: str) -> None:
    calls: list[str] = []

    class ExampleEmbeddings(SessionEmbeddings):
        async def embed(self, text: str) -> str:
            calls.append(text)
            return pack_vector([1, 0])

    store = SqlAlchemyConversationStore(db_uri)
    session = store.create_conversation(kind="default", title="Release")
    embeddings = ExampleEmbeddings("first")
    record = await embeddings.index("Release", {})
    assert await embeddings.index("Release", record) == record
    assert calls == ["Release"]
    store.save_discovery_record(session.id, 1, json.dumps({"position": 1, **record}))
    rows = [
        SessionListItem(
            id=session.id, agent_id="agent", created_at=1, updated_at=2, status="idle", title="Release"
        )
    ]
    assert await discover(store, rows, "deployment", ExampleEmbeddings("second")) == []
    matches = await discover(store, rows, "deployment", embeddings)
    assert calls == ["Release", "deployment"]
    assert matches[0]["session_id"] == session.id
    assert matches[0]["similarity"] == 1.0
    assert "vector" not in matches[0]
