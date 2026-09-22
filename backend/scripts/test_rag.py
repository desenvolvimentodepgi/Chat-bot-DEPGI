import asyncio
import os
import sys

sys.path.insert(0, os.path.abspath("backend"))
from app.services.rag_service import RagService
from app.ingestion.embedding_provider import get_embedding_provider

async def test_questions():
    rag = RagService()
    questions = [
        "Quais são os indicadores monitorados no Painel da Diretoria?",
        "Qual é a META do indicador \"% de unidades integradas ao repositório corporativo\"?",
        "Qual é o REAL do indicador \"% de unidades integradas ao repositório corporativo\"?",
        "Em qual aba fica o indicador \"% de unidades integradas ao repositório corporativo\"?",
        "Qual é a cor do unicórnio voador do RH?"
    ]
    
    with open("rag_results.txt", "w", encoding="utf-8") as f:
        for i, q in enumerate(questions, 1):
            f.write("="*60 + "\n")
            f.write(f"PERGUNTA {i}: {q}\n")
            response = await rag.answer_query(query=q, top_k=2)
            f.write("\nRESPOSTA:\n")
            f.write(response.answer + "\n")
            f.write("\nFONTES:\n")
            for doc in response.sources:
                f.write(f"- {doc.file_name} (Aba: {doc.sheet_name})\n")
            f.write("="*60 + "\n\n")

if __name__ == "__main__":
    asyncio.run(test_questions())
