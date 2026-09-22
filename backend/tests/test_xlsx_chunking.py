import os
import tempfile
import openpyxl
import pytest

from app.ingestion.extractors import XlsxExtractor
from app.ingestion.chunker import DocumentChunker

@pytest.fixture
def mock_xlsx_file():
    # Cria um arquivo Excel temporário com estrutura definida no plano
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Indicadores_Teste"

    # Cabeçalho
    ws.append([
        "ANO", "SIGLA", "RESPONSÁVEL", "INDICADOR", "POLARIDADE",
        "FÓRMULA", "TIPO", "PERÍODO_1", "PERÍODO_2"
    ])

    # Linha META
    ws.append([
        "2026", "DEPGI", "João", "Índice de Satisfação dos Clientes",
        "Maior Melhor", "A/B", "META", "100%", "100%"
    ])
    
    # Linha REAL (células em branco à esquerda)
    ws.append([
        None, None, None, None,
        None, None, "REAL", "90%", "#DIV/0!"
    ])

    # Outro Indicador
    ws.append([
        "2026", "DEPGI", "Maria", "Taxa de Absenteísmo",
        "Menor Melhor", "Faltas/Total", "META", "5%", "5%"
    ])
    ws.append([
        None, None, None, None,
        None, None, "REAL", "6%", "7%"
    ])

    fd, path = tempfile.mkstemp(suffix=".xlsx")
    os.close(fd)
    wb.save(path)
    wb.close()
    
    yield path
    
    os.remove(path)


def test_xlsx_chunking_red(mock_xlsx_file):
    """
    Testa se o particionamento (chunking) atual quebra a associação
    entre nome do indicador e seus valores.
    Forçaremos um limite de token pequeno no chunker para simular
    o corte que ocorre em registros longos reais.
    """
    # 1. Extração
    extractor = XlsxExtractor()
    sections, status = extractor.extract(mock_xlsx_file)
    
    assert status == "extracted"
    assert len(sections) == 1
    
    # Usaremos o limite padrão (600) para ver se ele agrupa múltiplos indicadores
    chunker = DocumentChunker(target_chunk_size=600, chunk_overlap=5, min_chunk_length=10)
    
    # Mockando ExtractionResult
    from app.ingestion.extractors import ExtractionResult
    result = ExtractionResult(
        file_id="mock-file-id",
        name="Painel_Mock.xlsx",
        mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        sections=sections
    )
    
    chunks = chunker.chunk_document(result)
    
    # 3. Verificações (Semantic Tabular Chunking)
    
    # Com a correção de serialização chave-valor, a linha de dados
    # deve ser formatada repetindo os cabeçalhos para cada célula.
    # Exemplo: "INDICADOR: Índice de Satisfação dos Clientes"
    #          "META: 100%"
    #          "REAL: 90%"
    #          "PERÍODO_2: #DIV/0!"
    
    found_indicador = False
    found_meta_tipo = False
    found_real_tipo = False
    found_error = False
    
    for c in chunks:
        # Procuramos se a string semanticamente correta existe no chunk
        if "INDICADOR: Índice de Satisfação dos Clientes" in c.content:
            found_indicador = True
            if "TIPO: META" in c.content and "PERÍODO_1: 100%" in c.content:
                found_meta_tipo = True
            if "TIPO: REAL" in c.content and "PERÍODO_2: #DIV/0!" in c.content:
                found_real_tipo = True
                found_error = True
            
    assert found_indicador, "O nome do indicador deve estar no chunk"
    assert found_meta_tipo, "A linha META deve conter seu TIPO e os valores de período no mesmo chunk do indicador"
    assert found_real_tipo, "A linha REAL deve conter seu TIPO e os valores de período no mesmo chunk do indicador"
    assert found_error, "Erros de fórmula como #DIV/0! devem ser preservados"

    # Confirma que "Taxa de Absenteísmo" e "Índice de Satisfação" não estão no mesmo chunk
    for c in chunks:
        has_ind1 = "Índice de Satisfação" in c.content
        has_ind2 = "Taxa de Absenteísmo" in c.content
        assert not (has_ind1 and has_ind2), "Dois indicadores lógicos distintos não podem estar agrupados no mesmo chunk!"
