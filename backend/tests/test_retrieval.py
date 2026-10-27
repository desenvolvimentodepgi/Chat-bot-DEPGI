"""Recuperação pura e RAG com candidatos/LLM simulados: nenhum acesso a serviços."""

from unittest.mock import AsyncMock, MagicMock

import pytest
from tests.attribution_fakes import protocol_response

from app.models.retrieval import RetrievalDiagnostics, RetrievalPlan
from app.models.schemas import ChatQueryResponse
from app.services.rag_service import RagService, UNANSWERED_STANDARD_MESSAGE
from app.services.retrieval import (
    build_retrieval_plan, classify_query, focus_comparison_evidences,
    group_evidences, normalize_candidates, select_context,
)


@pytest.mark.parametrize("query,intent", [
    ("Quais indicadores temos?", "inventory"),
    ("Quais políticas existem?", "inventory"),
    ("Liste os procedimentos disponíveis.", "inventory"),
    ("Qual é a meta do indicador X?", "fact"),
    ("Compare as versões do procedimento.", "comparison"),
    ("Quais as diferenças entre os setores?", "comparison"),
    ("Resuma a política de viagens.", "summary"),
    ("Resumo do documento", "summary"),
    ("Pergunta", "unknown"),
])
def test_intent(query, intent):
    assert classify_query(query) == intent


def record(entity="X", rev=0, value="85%", label="INDICADOR", **metadata):
    sheet = f"REGISTROS - 2026_rev{rev:02}"
    return {
        "id": f"{entity}-{rev}", "document_id": f"doc-{rev}",
        "file_name": f"Documento_rev{rev:02}.xlsx", "sheet_name": sheet,
        "content": f"Arquivo: Documento_rev{rev:02}.xlsx\nAba: {sheet}\nRegistros:\n\n"
                   f"{label}: {entity}\nMETA: {value}\nREAL: 80%\nRESPONSÁVEL: Equipe A\nUNID.: %",
        "similarity": 0.9 - rev * 0.01, **metadata,
    }


def service(chunks, answer="Resposta fundamentada."):
    ingestion = MagicMock()
    ingestion.search_similar_chunks = AsyncMock(return_value=chunks)
    llm = MagicMock(model_name="mock")
    llm.generate = AsyncMock(side_effect=lambda messages, **kwargs: protocol_response(messages, answer))
    rag = RagService(ingestion_service=ingestion, llm_provider=llm)
    # Não depende de .env, e também não altera as configurações compartilhadas.
    rag.settings = MagicMock(LLM_TOP_K=3, LLM_SIMILARITY_THRESHOLD=0.4)
    return rag, ingestion, llm


@pytest.mark.anyio
async def test_inventory_106_candidates_are_grouped_and_bounded():
    chunks = [record(f"Indicador {i}", rev) for i in range(35) for rev in range(3)]
    chunks.append(record("Indicador 35"))
    rag, ingestion, llm = service(chunks)
    result = await rag.answer_query("Quais indicadores temos?")
    ingestion.search_similar_chunks.assert_awaited_once_with(
        query="Quais indicadores temos?", match_count=128, match_threshold=0.4)
    assert result.query_type == "inventory"
    assert result.retrieval.candidates_found == 106
    assert result.retrieval.evidence_groups == 36
    assert result.retrieval.omitted_as_duplicate == 70
    assert result.retrieval.evidences_used == 12
    assert result.retrieval.omitted_by_context_limit == 24
    prompt = llm.generate.call_args_list[0].args[0][1]["content"]
    assert prompt.count("--- FONTE [") == 12
    assert result.retrieval.context_chars <= 9000
    assert len(result.sources) == 12
    assert len(result.sources[0].alternative_sources) == 2
    assert {s.source_document_id for s in [result.sources[0], *result.sources[0].alternative_sources]} == {
        "doc-0", "doc-1", "doc-2"}
    assert not result.conflicts


@pytest.mark.anyio
async def test_fact_keeps_specific_evidence_and_existing_limits():
    rag, ingestion, llm = service([record()])
    result = await rag.answer_query("Qual é a meta do indicador X?")
    assert result.query_type == "fact"
    assert ingestion.search_similar_chunks.call_args.kwargs["match_count"] == 3
    assert ingestion.search_similar_chunks.call_args.kwargs["match_threshold"] == 0.4
    assert "INDICADOR: X\nMETA: 85%" in llm.generate.call_args_list[0].args[0][1]["content"]
    assert result.sources[0].chunk_id == "X-0"


@pytest.mark.parametrize("label,kind", [("INDICADOR", "indicator"), ("POLÍTICA", "policy"),
                                        ("PROCEDIMENTO", "procedure"), ("MÉTRICA", "metric")])
def test_versions_are_deduplicated_generically(label, kind):
    normalized = normalize_candidates([record(rev=rev, label=label) for rev in range(3)])
    groups, conflicts = group_evidences(normalized)
    assert len(groups) == 1
    assert groups[0].entity_type == kind
    assert groups[0].version == "rev00"
    assert [s.version for s in groups[0].alternative_sources] == ["rev01", "rev02"]
    assert conflicts == []


@pytest.mark.anyio
async def test_conflict_is_detected_without_llm_wording():
    rag, _, llm = service([record(value="85%"), record(rev=1, value="90%")])
    result = await rag.answer_query("Quais indicadores temos?")
    assert result.grounding_status == "conflicted"
    assert result.conflicts[0].fields == ["meta"]
    assert len(result.conflicts[0].variants) == 2
    assert len(result.sources) == 2
    prompt = llm.generate.call_args_list[0].args[0][1]["content"]
    assert "META: 85%" in prompt and "META: 90%" in prompt
    assert result.retrieval.omitted_as_duplicate == 0


@pytest.mark.anyio
async def test_unrelated_spreadsheet_conflicts_do_not_block_manual_comparison():
    manual = {
        "id": "manual-page-2", "file_name": "Manual.pdf", "page_number": 2,
        "similarity": 0.85,
        "content": ("IT Instrução de Trabalho começa e termina no mesmo setor. "
                    "POP Procedimento Operacional Padrão recebe ou encaminha a outra área."),
    }
    rag, _, llm = service([manual, record("Prazo", value="85%"),
                           record("Prazo", rev=1, value="90%")])
    result = await rag.answer_query(
        "Qual é a diferença entre uma Instrução de Trabalho (IT) e um "
        "Procedimento Operacional Padrão (POP)?")
    assert result.grounding_status == "answered"
    assert result.attribution.status == "verified"
    assert [source.chunk_id for source in result.consulted_sources] == ["manual-page-2"]
    assert result.conflicts == []
    assert "possíveis divergências" not in result.answer
    prompt = llm.generate.call_args_list[0].args[0][1]["content"]
    assert "Manual.pdf" in prompt and "Documento_rev" not in prompt


def test_relevant_comparison_variants_remain_together():
    question = "Compare Instrução de Trabalho IT e Procedimento Operacional Padrão POP"
    chunks = [
        {"id": "a", "entity_key": "it-pop", "similarity": 0.9,
         "content": "IT Instrução de Trabalho; POP Procedimento Operacional Padrão\nREGRA: setor"},
        {"id": "b", "entity_key": "it-pop", "similarity": 0.8,
         "content": "IT Instrução de Trabalho; POP Procedimento Operacional Padrão\nREGRA: outra área"},
        record("Prazo"),
    ]
    focused = focus_comparison_evidences(question, normalize_candidates(chunks))
    groups, conflicts = group_evidences(focused)
    assert {group.chunk_id for group in groups} == {"a", "b"}
    assert len(conflicts) == 1 and conflicts[0].fields == ["regra"]


@pytest.mark.anyio
async def test_conflict_pair_is_never_silently_cut_by_limits():
    rag, _, llm = service([record(value="85%"), record(rev=1, value="90%")])
    plan = RetrievalPlan(query_type="inventory", candidate_limit=10, evidence_limit=10, context_limit=1)
    result = await rag.answer_query("Quais indicadores temos?", retrieval_plan=plan)
    assert result.grounding_status == "conflicted"
    assert len(result.conflicts[0].variants) == 2
    assert result.sources == []
    assert result.retrieval.omitted_by_context_limit == 2
    llm.generate.assert_not_awaited()


@pytest.mark.anyio
@pytest.mark.parametrize("chunks", [[], [{"content": "  "}], [{"content": None}]])
async def test_absence_of_evidence_abstains(chunks):
    rag, _, llm = service(chunks)
    result = await rag.answer_query("Quais políticas existem?")
    assert result.grounding_status == "unanswered"
    assert result.answer == UNANSWERED_STANDARD_MESSAGE
    assert result.sources == [] and result.conflicts == []
    assert result.retrieval.evidences_used == 0
    llm.generate.assert_not_awaited()


def test_legacy_multi_entity_chunk_keeps_meta_real_and_date_keys():
    chunk = record()
    chunk["content"] += "\nTIPO: META\n2026-01-01 00:00:00: 0.85\n\nINDICADOR: X\nTIPO: REAL\n2026-01-01 00:00:00: 0.80"
    chunk["content"] += "\n\n---\n\nINDICADOR: Y\nMETA: 90%"
    normalized = normalize_candidates([chunk])
    assert len(normalized) == 2
    assert normalized[0].attributes["meta/2026-01-01 00:00:00"] == ["0.85"]
    assert normalized[0].attributes["real/2026-01-01 00:00:00"] == ["0.80"]
    assert "RESPONSÁVEL: Equipe A" in normalized[0].content
    assert "UNID.: %" in normalized[0].content
    assert normalized[0].chunk_id == normalized[1].chunk_id


@pytest.mark.parametrize("extension,location", [
    ("pdf", {"page_number": 3}), ("docx", {"section": "Viagens"}),
    ("pptx", {"slide_number": 2}), ("xlsx", {"sheet_name": "Regras"}),
])
def test_generic_documents_and_nested_metadata(extension, location):
    item = {"content": "POLÍTICA: Viagens\nPRAZO: 15 dias", "document_id": "doc-1",
            "metadata": {"file_name": f"Manual.{extension}", **location}, "similarity": 0.8}
    evidence = normalize_candidates([item])[0]
    assert evidence.file_name == f"Manual.{extension}"
    assert evidence.source_document_id == "doc-1"
    for key, value in location.items():
        assert getattr(evidence, key) == value


def test_three_limits_and_total_character_budget_are_independent():
    groups, conflicts = group_evidences(normalize_candidates([record(str(i)) for i in range(8)]))
    plan = RetrievalPlan(candidate_limit=128, evidence_limit=5, context_limit=4, context_char_limit=500)
    diagnostics = RetrievalDiagnostics()
    selected, context = select_context(groups, conflicts, plan, diagnostics)
    assert len(context) <= 500
    assert 0 < len(selected) < 4
    assert diagnostics.omitted_by_evidence_limit == 3
    assert diagnostics.omitted_by_context_limit == 5 - len(selected)


def test_body_version_and_different_values_are_not_removed():
    a = record()
    b = record(rev=1)
    a["content"] += "\nREGRA: Aplicar rev00"
    b["content"] += "\nREGRA: Aplicar rev01"
    groups, conflicts = group_evidences(normalize_candidates([a, b]))
    assert len(groups) == 2
    assert conflicts[0].fields == ["regra"]


@pytest.mark.anyio
async def test_retrieval_error_and_llm_abstention_have_diagnostics():
    rag, ingestion, _ = service([])
    ingestion.search_similar_chunks.side_effect = RuntimeError("offline")
    result = await rag.answer_query("Quais políticas existem?")
    assert result.grounding_status == "processing_error"
    assert result.query_type == "inventory"
    assert result.retrieval.candidates_found == 0
    rag, _, _ = service([record()], UNANSWERED_STANDARD_MESSAGE)
    result = await rag.answer_query("Quais políticas existem?")
    assert result.grounding_status == "unanswered"
    assert result.retrieval.evidences_used == 1


@pytest.mark.anyio
async def test_chat_response_contract_is_additive_without_calling_endpoint():
    rag, _, _ = service([record()])
    result = await rag.answer_query("Quais indicadores temos?")
    response = ChatQueryResponse(query="Quais indicadores temos?", **result.model_dump())
    assert response.query_type == "inventory"
    assert response.retrieval.evidences_used == 1
    assert response.sources[0]["source_document_id"] == "doc-0"
    legacy = ChatQueryResponse(query="Teste", answer="Sem evidência", grounding_status="unanswered", model_name="mock")
    assert legacy.query_type == "unknown"


def test_explicit_top_k_still_caps_broad_context():
    plan = build_retrieval_plan("Quais políticas existem?", 3, context_limit=2)
    assert plan.candidate_limit == 128 and plan.context_limit == 2


def test_periods_and_sections_are_preserved_without_false_conflict():
    a, b = record(), record(rev=1, value="90%")
    a["content"] += "\nANO: 2025"
    b["content"] += "\nANO: 2026"
    groups, conflicts = group_evidences(normalize_candidates([a, b]))
    assert len(groups) == 2 and conflicts == []
    a, b = record(section="Norte"), record(rev=1, value="90%", section="Sul")
    groups, conflicts = group_evidences(normalize_candidates([a, b]))
    assert len(groups) == 2 and conflicts == []


@pytest.mark.anyio
async def test_defensive_candidate_limit_and_truncation():
    rag, _, llm = service([{"id": str(i), "content": str(i) + " texto" * 1000} for i in range(10)])
    plan = RetrievalPlan(candidate_limit=4, evidence_limit=3, context_limit=2,
                         context_char_limit=400, excerpt_char_limit=100)
    result = await rag.answer_query("Pergunta", retrieval_plan=plan)
    assert result.retrieval.candidates_found == 4
    assert result.retrieval.evidence_groups == 4
    assert result.retrieval.omitted_by_evidence_limit == 1
    assert result.retrieval.evidences_used == 2
    assert result.retrieval.truncated_evidences == 2
    assert result.retrieval.context_chars <= 400
    assert "[...]" in llm.generate.call_args_list[0].args[0][1]["content"]


def test_conflicts_outside_evidence_limit_remain_auditable():
    groups, conflicts = group_evidences(normalize_candidates([record(), record(rev=1, value="90%")]))
    diagnostics = RetrievalDiagnostics()
    selected, context = select_context(groups, conflicts, RetrievalPlan(evidence_limit=1), diagnostics)
    assert selected == [] and context == ""
    assert diagnostics.omitted_by_evidence_limit == 2
    assert len(conflicts[0].variants) == 2


@pytest.mark.anyio
async def test_chat_mapping_preserves_diagnostics_with_all_services_mocked():
    from app.api.v1.chat import query_assistant
    from app.models.schemas import ChatQueryRequest

    rag, _, _ = service([record(), record(rev=1, value="90%")])
    curation = MagicMock()
    curation.create_pending_from_rag = AsyncMock(return_value=None)
    response = await query_assistant(ChatQueryRequest(query="Quais indicadores temos?"),
                                     MagicMock(id="test-user"), rag, curation)
    assert response.grounding_status == "conflicted"
    assert response.query_type == "inventory"
    assert response.retrieval.candidates_found == 2
    assert len(response.conflicts[0].variants) == 2
