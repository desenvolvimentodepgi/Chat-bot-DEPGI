"""Regressões de autoria: todas as chamadas externas são simuladas."""

import json
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.models.retrieval import RetrievalPlan
from app.services.llm_provider import LLMTimeoutError
from app.services.rag_service import RagService, UNANSWERED_STANDARD_MESSAGE

VISION = "Ser referência na integração estratégica de planejamento, governança, tecnologia e inovação para fortalecer o desempenho da rede EMSERH até 2029."


def draft(*claims):
    return json.dumps({"claims": [{"text": text, "citations": [
        {"evidence_id": evidence_id, "quote": quote} for evidence_id, quote in refs
    ]} for text, refs in claims]}, ensure_ascii=False)


def verdict(*supported):
    return json.dumps({"checks": [{"citation_id": f"C{i}", "supported": value}
                                   for i, value in enumerate(supported, 1)]})


def setup(chunks, generated, verification=None):
    ingestion = MagicMock()
    ingestion.search_similar_chunks = AsyncMock(return_value=chunks)
    llm = MagicMock(model_name="mock")
    llm.generate = AsyncMock(side_effect=[generated, verification])
    rag = RagService(ingestion_service=ingestion, llm_provider=llm)
    rag.settings = MagicMock(LLM_TOP_K=3, LLM_SIMILARITY_THRESHOLD=0.4)
    return rag, llm, ingestion


def documents():
    return [
        {"id": "ppt", "file_name": "Missão, visão e valores.pptx", "slide_number": 1,
         "content": "VISÃO DEPGI\n" + VISION, "similarity": 0.88},
        {"id": "xls", "file_name": "Anexo II – Painel de Indicadores da Diretoria.xlsx",
         "content": "INDICADOR: Treinamento\nMETA: 85%\nSETOR: DEPGI", "similarity": 0.87},
    ]


@pytest.mark.anyio
async def test_vision_only_cites_ppt_despite_close_distractor():
    rag, llm, ingestion = setup(documents(), draft((VISION, [("1", VISION)])), verdict(True))
    response = await rag.answer_query("Qual a visão da DEPGI?")
    assert response.grounding_status == "answered"
    assert response.answer == VISION
    assert [s.chunk_id for s in response.sources] == ["ppt"]
    assert len(response.consulted_sources) == 2
    assert all(s.support_status is None for s in response.consulted_sources)
    assert response.sources[0].support_status == "verified"
    assert response.sources[0].supporting_quotes == [VISION]
    assert response.attribution.status == "verified"
    assert llm.generate.await_count == 2
    assert ingestion.search_similar_chunks.call_args.kwargs["match_threshold"] == 0.4


@pytest.mark.anyio
async def test_two_required_sources_survive_large_score_gap():
    chunks = [{"file_name": "Procedimento.pdf", "content": "O prazo é 15 dias.", "similarity": 0.95},
              {"file_name": "Política.docx", "content": "A solicitação deve ser assinada.", "similarity": 0.61}]
    generated = draft(("O prazo é 15 dias.", [("1", "O prazo é 15 dias.")]),
                      ("A solicitação exige assinatura.", [("2", "A solicitação deve ser assinada.")]))
    rag, _, _ = setup(chunks, generated, verdict(True, True))
    response = await rag.answer_query("Qual o prazo e a exigência da solicitação?")
    assert response.grounding_status == "answered"
    assert len(response.sources) == 2
    assert response.similarity_scores == [0.95, 0.61]
    assert len(response.attribution.claims) == 2


@pytest.mark.anyio
async def test_existing_quote_but_unrelated_claim_is_rejected():
    # ID e quote existem, mas META não sustenta a visão. O verificador deve avaliar suporte.
    rag, llm, _ = setup(documents(), draft((VISION, [("2", "META: 85%") ])), verdict(False))
    response = await rag.answer_query("Qual a visão da DEPGI?")
    assert response.grounding_status == "unanswered"
    assert response.answer == UNANSWERED_STANDARD_MESSAGE
    assert response.sources == []
    assert len(response.consulted_sources) == 2
    assert response.attribution.reason == "unsupported_claim"
    payload = json.loads(llm.generate.call_args_list[1].args[0][1]["content"])
    assert payload["pairs"][0]["claim"] == VISION
    assert "META: 85%" in payload["evidences"][0]["content"]


@pytest.mark.anyio
async def test_one_supported_and_one_thematic_citation_only_keeps_supported():
    rag, _, _ = setup(documents(), draft((VISION, [("1", VISION), ("2", "SETOR: DEPGI")])), verdict(True, False))
    response = await rag.answer_query("Qual a visão da DEPGI?")
    assert response.grounding_status == "answered"
    assert [s.chunk_id for s in response.sources] == ["ppt"]
    assert response.attribution.rejected_citations == 1
    assert len(response.attribution.claims[0].citations) == 1


@pytest.mark.anyio
@pytest.mark.parametrize("reference", [("99", VISION), ("2", VISION), ("1", "Visão inventada"), ("1", "   ")])
async def test_invalid_id_or_fabricated_quote_never_reaches_verifier(reference):
    rag, llm, _ = setup(documents(), draft((VISION, [reference])))
    response = await rag.answer_query("Qual a visão da DEPGI?")
    assert response.sources == []
    assert response.attribution.reason == "unknown_evidence_or_quote"
    assert llm.generate.await_count == 1


@pytest.mark.anyio
async def test_quote_outside_sent_excerpt_is_not_accepted():
    content = "Texto inicial. " * 20 + VISION
    rag, llm, _ = setup([{"content": content}], draft((VISION, [("1", VISION)])))
    response = await rag.answer_query("Qual a visão?", retrieval_plan=RetrievalPlan(excerpt_char_limit=50))
    assert response.attribution.reason == "unknown_evidence_or_quote"
    assert llm.generate.await_count == 1


@pytest.mark.anyio
async def test_quote_cannot_be_matched_against_filename():
    rag, llm, _ = setup([{"file_name": VISION, "content": "Informação sem relação."}],
                        draft((VISION, [("1", VISION)])))
    response = await rag.answer_query("Qual a visão?")
    assert response.sources == []
    assert llm.generate.await_count == 1


@pytest.mark.anyio
async def test_full_context_reaches_verifier_to_preserve_negation_and_conditions():
    content = "Não é permitido viajar sem autorização. Exceções exigem aprovação formal."
    rag, llm, _ = setup([{"content": content}],
                        draft(("É permitido viajar sem autorização.", [("1", "é permitido viajar sem autorização.")])),
                        verdict(False))
    response = await rag.answer_query("Posso viajar sem autorização?")
    payload = json.loads(llm.generate.call_args_list[1].args[0][1]["content"])
    assert payload["evidences"][0]["content"] == content
    assert response.grounding_status == "unanswered"
    assert response.sources == []


@pytest.mark.anyio
async def test_verifier_sees_conditions_beyond_generation_excerpt():
    content = "O prazo é 15 dias. " + "Detalhes operacionais. " * 30 + "Exceto para viagens, cujo prazo é 30 dias."
    rag, llm, _ = setup([{"content": content}],
                        draft(("O prazo para viagens é 15 dias.", [("1", "O prazo é 15 dias.")])), verdict(False))
    response = await rag.answer_query("Qual o prazo para viagens?", retrieval_plan=RetrievalPlan(excerpt_char_limit=50))
    payload = json.loads(llm.generate.call_args_list[1].args[0][1]["content"])
    assert payload["evidences"][0]["content"] == content
    assert response.sources == []


@pytest.mark.anyio
async def test_verification_budget_abstains_without_truncating_context():
    content = "O prazo é 15 dias. " + "x" * 22000
    rag, llm, _ = setup([{"content": content}],
                        draft(("O prazo é 15 dias.", [("1", "O prazo é 15 dias.")])))
    response = await rag.answer_query("Qual o prazo?")
    assert response.attribution.reason == "verification_budget_exceeded"
    assert response.sources == []
    assert llm.generate.await_count == 1


@pytest.mark.anyio
async def test_ocr_whitespace_is_allowed_without_altering_words():
    rag, _, _ = setup([{"content": "O prazo\né 15 dias."}],
                      draft(("O prazo é 15 dias.", [("1", "O prazo é 15 dias.")])), verdict(True))
    response = await rag.answer_query("Qual o prazo?")
    assert response.grounding_status == "answered"


@pytest.mark.anyio
async def test_table_ellipsis_is_expanded_to_unique_literal_span_before_verification():
    content = ("ANEXO III - MAPEAMENTO DE PROCESSO - SIPOC\n"
               "Servidor de Arquivos e Google Drive\nOrdem cronológica\n2 anos")
    quoted = "ANEXO III - MAPEAMENTO DE PROCESSO - SIPOC ... 2 anos"
    rag, llm, _ = setup([{"content": content, "page_number": 22}],
                        draft(("O prazo do SIPOC é de 2 anos.", [("1", quoted)])), verdict(True))
    response = await rag.answer_query("Qual o prazo de retenção do SIPOC?")
    assert response.grounding_status == "answered"
    expanded = response.sources[0].supporting_quotes[0]
    assert "Servidor de Arquivos e Google Drive" in expanded
    assert "..." not in expanded
    payload = json.loads(llm.generate.call_args_list[1].args[0][1]["content"])
    assert payload["pairs"][0]["quote"] == expanded


@pytest.mark.anyio
@pytest.mark.parametrize("quoted", [
    "ANEXO III - MAPEAMENTO DE PROCESSO - SIPOC ... 3 anos",
    "ANEXO III - MAPEAMENTO DE PROCESSO - SIPOC ... 2 anos ... outro prazo",
])
async def test_table_ellipsis_does_not_invent_or_skip_unanchored_content(quoted):
    content = "ANEXO III - MAPEAMENTO DE PROCESSO - SIPOC\nColuna intermediária\n2 anos"
    rag, llm, _ = setup([{"content": content}],
                        draft(("O prazo do SIPOC é de 2 anos.", [("1", quoted)])))
    response = await rag.answer_query("Qual o prazo de retenção do SIPOC?")
    assert response.attribution.reason == "unknown_evidence_or_quote"
    assert llm.generate.await_count == 1


@pytest.mark.anyio
async def test_table_ellipsis_cannot_borrow_next_record_retention():
    content = ("ANEXO III - MAPEAMENTO DE PROCESSO - SIPOC\n2 anos\n"
               "ANEXO IV - OBJETIVOS E INDICADORES DO SGQ\n3 anos")
    rag, llm, _ = setup([{"content": content}],
                        draft(("O prazo do SIPOC é de 3 anos.",
                               [("1", "ANEXO III - MAPEAMENTO DE PROCESSO - SIPOC ... 3 anos")])))
    response = await rag.answer_query("Qual o prazo de retenção do SIPOC?")
    assert response.attribution.reason == "unknown_evidence_or_quote"
    assert llm.generate.await_count == 1


@pytest.mark.anyio
async def test_ellipsis_expansion_still_requires_semantic_verification():
    content = "ANEXO III - MAPEAMENTO DE PROCESSO - SIPOC\nColuna intermediária\n2 anos"
    rag, _, _ = setup([{"content": content}],
                      draft(("O prazo do SIPOC é de 3 anos.",
                             [("1", "ANEXO III - MAPEAMENTO DE PROCESSO - SIPOC ... 2 anos")])),
                      verdict(False))
    response = await rag.answer_query("Qual o prazo de retenção do SIPOC?")
    assert response.attribution.reason == "unsupported_claim"


@pytest.mark.anyio
async def test_unused_curated_distractor_does_not_label_answer_as_curated():
    curated = {"method": "curation", "file_name": "Curadoria", "similarity": 0.86,
               "content": "Origem: Curadoria Institucional | Item: curator-1 | Hash: h\n"
                          "Dúvida do Colaborador: Qual a visão da DEPGI?\nResposta Validada: Consultar o painel."}
    rag, _, _ = setup([documents()[0], curated], draft((VISION, [("1", VISION)])), verdict(True))
    response = await rag.answer_query("Qual a visão da DEPGI?")
    assert response.curation_item_id is None
    assert [s.chunk_id for s in response.sources] == ["ppt"]
    assert response.consulted_sources[1].is_curated


@pytest.mark.anyio
async def test_any_unsupported_claim_withholds_entire_answer():
    rag, _, _ = setup(documents(), draft((VISION, [("1", VISION)]),
                      ("A meta é 99%.", [("2", "META: 85%")])), verdict(True, False))
    response = await rag.answer_query("Qual a visão e a meta?")
    assert response.answer == UNANSWERED_STANDARD_MESSAGE
    assert response.sources == [] and response.attribution.claims == []


@pytest.mark.anyio
@pytest.mark.parametrize("generated", ['Resposta sem referências.', '{"claims":', '{"answer":"Inventada","claims":[]}',
                                        '{"claims":[{"text":"X","citations":[]}]}'])
async def test_malformed_generation_is_not_shown(generated):
    rag, llm, _ = setup(documents(), generated)
    response = await rag.answer_query("Qual a visão?")
    assert response.answer == UNANSWERED_STANDARD_MESSAGE
    assert response.attribution.reason == "invalid_generation_contract"
    assert llm.generate.await_count == 1


@pytest.mark.anyio
@pytest.mark.parametrize("verification", ['sim', '{"checks":[]}',
    '{"checks":[{"citation_id":"C1","supported":"true"}]}',
    '{"checks":[{"citation_id":"C99","supported":true}]}',
    '{"checks":[{"citation_id":"C1","supported":true},{"citation_id":"C1","supported":true}]}'])
async def test_verifier_must_return_exact_complete_boolean_decisions(verification):
    rag, _, _ = setup(documents(), draft((VISION, [("1", VISION)])), verification)
    response = await rag.answer_query("Qual a visão?")
    assert response.grounding_status == "unanswered"
    assert response.sources == []


@pytest.mark.anyio
async def test_verifier_failure_never_promotes_consulted_sources_or_leaks_error():
    rag, _, _ = setup(documents(), draft((VISION, [("1", VISION)])), LLMTimeoutError("sensitive-provider-detail"))
    response = await rag.answer_query("Qual a visão?")
    assert response.grounding_status == "processing_error"
    assert response.sources == [] and len(response.consulted_sources) == 2
    assert "sensitive-provider-detail" not in response.model_dump_json()


@pytest.mark.anyio
async def test_no_evidence_or_generation_abstention():
    rag, llm, _ = setup([], "not called")
    response = await rag.answer_query("Qual a visão?")
    assert response.sources == []
    llm.generate.assert_not_awaited()
    rag, llm, _ = setup(documents(), '{"claims":[]}')
    response = await rag.answer_query("Qual a visão?")
    assert response.attribution.status == "abstained"
    assert response.sources == []
    assert llm.generate.await_count == 1


@pytest.mark.anyio
@pytest.mark.parametrize("both", [True, False])
async def test_conflict_requires_support_for_both_variants(both):
    chunks = [{"entity_key": "Prazo", "file_name": "A.pdf", "content": "Prazo: 15 dias."},
              {"entity_key": "Prazo", "file_name": "B.pdf", "content": "Prazo: 30 dias."}]
    claims = [("A.pdf estabelece 15 dias.", [("1", "Prazo: 15 dias.")])]
    if both:
        claims.append(("B.pdf estabelece 30 dias.", [("2", "Prazo: 30 dias.")]))
    rag, _, _ = setup(chunks, draft(*claims), verdict(*([True] * len(claims))))
    response = await rag.answer_query("Qual o prazo?")
    assert response.grounding_status == "conflicted"
    assert len(response.conflicts) == 1
    assert len(response.sources) == (2 if both else 0)
    assert response.attribution.status == ("verified" if both else "rejected")


@pytest.mark.anyio
async def test_curation_receives_consulted_sources_as_unverified_diagnostics(mock_supabase_for_tests):
    from app.services.curation_service import CurationService

    rag, _, _ = setup(documents(), draft((VISION, [("2", "META: 85%")])), verdict(False))
    response = await rag.answer_query("Qual a visão?")
    await CurationService(mock_supabase_for_tests).create_pending_from_rag("Qual a visão?", response)
    pending = mock_supabase_for_tests.insert_curation_item.call_args.args[0]
    assert len(pending["retrieved_sources"]) == 2
    assert all(s["support_status"] is None for s in pending["retrieved_sources"])
    assert pending["metadata"]["attribution"]["reason"] == "unsupported_claim"


@pytest.mark.anyio
async def test_chat_handler_serializes_verified_and_consulted_sources_separately():
    from app.api.v1.chat import query_assistant
    from app.models.schemas import ChatQueryRequest

    rag, _, _ = setup(documents(), draft((VISION, [("1", VISION)])), verdict(True))
    curation = MagicMock()
    curation.create_pending_from_rag = AsyncMock(return_value=None)
    result = await query_assistant(ChatQueryRequest(query="Qual a visão?"),
                                   MagicMock(id="user"), rag, curation)
    response = result.model_dump()
    assert len(response["sources"]) == 1
    assert len(response["consulted_sources"]) == 2
    assert response["sources"][0]["support_status"] == "verified"
    assert response["attribution"]["claims"][0]["citations"][0]["evidence_id"] == "1"
