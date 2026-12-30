import uuid

import pytest
from pydantic import BaseModel

from app.services.agents.executor import AgentExecutor
from app.services.agents.models import (
    AgentContext,
    AgentRequest,
    AgentState,
    AgentStatus,
    AgentTask,
    ToolResult,
    ToolStatus,
)
from app.services.agents.planner import build_plan
from app.services.agents.registry import RegisteredTool, ToolRegistry
from app.services.legal.bundled import AILA_FOLDER, read_documents
from scripts.build_aila_corpus import split_passages


class AnyInput(BaseModel):
    model_config = {"extra": "allow"}


def test_passages_keep_all_words_and_stay_short():
    text = "First line.\n" + "A sentence about notice. " * 200 + "\n" + "x" * 4000
    passages = split_passages(text, 1500)
    assert max(map(len, passages)) <= 1500
    assert "".join("".join(passages).split()) == "".join(text.split())


def test_choosing_a_legal_source_adds_legal_search():
    ids = {"document_version_id": uuid.uuid4(), "corpus_version_id": uuid.uuid4()}
    both = build_plan(AgentRequest(query="Can the supplier end this early?", **ids))
    assert [step.tool_name for step in both.steps] == ["contract_search", "legal_search"]
    alone = build_plan(AgentRequest(query="What is breach of trust?", corpus_version_id=ids["corpus_version_id"]))
    assert alone.task == AgentTask.LEGAL_CONTEXT


@pytest.mark.asyncio
@pytest.mark.parametrize("contract_found", [True, False])
async def test_missing_legal_source_only_stops_when_contract_has_no_answer(contract_found):
    async def contract(*_):
        if contract_found:
            return ToolResult(status=ToolStatus.SUCCESS, evidence_ids=["E1"], evidence_domain="contract")
        return ToolResult(status=ToolStatus.INSUFFICIENT_EVIDENCE, evidence_domain="contract")

    async def legal(*_):
        return ToolResult(status=ToolStatus.INSUFFICIENT_EVIDENCE, evidence_domain="legal")

    registry = ToolRegistry()
    registry.register(RegisteredTool("contract_search", AnyInput, contract, "contract"))
    registry.register(RegisteredTool("legal_search", AnyInput, legal, "legal"))
    plan = build_plan(AgentRequest(query="q", document_version_id=uuid.uuid4(), corpus_version_id=uuid.uuid4()))
    state = await AgentExecutor(registry).execute(AgentState(
        request_id=uuid.uuid4(), context=AgentContext(tenant_id=uuid.uuid4()), task=plan.task, plan=plan))
    assert state.status == (AgentStatus.COMPLETED if contract_found else AgentStatus.INSUFFICIENT_EVIDENCE)
    assert bool(state.errors) == contract_found


def test_bundled_vectors_match_passages():
    import numpy as np

    vectors = np.load(AILA_FOLDER / "vectors.npy", mmap_mode="r", allow_pickle=False)
    assert vectors.shape == (sum(len(item["passages"]) for item in read_documents()), 384)
