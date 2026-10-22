"""Módulo de abstração e provedores locais de embeddings para o pipeline de RAG.

Centraliza regras do modelo intfloat/multilingual-e5-small:
- Prefixo 'passage: ' para documentos/chunks indexados
- Prefixo 'query: ' para consultas/perguntas
- Dimensão fixa esperada de 384 vetores
- Validação estrita de tipos numéricos, ausência de NaN e Infinito
"""

from abc import ABC, abstractmethod
from functools import lru_cache
import math
from typing import Any, Dict, List, Optional

# Cache global de modelos carregados em memória para evitar recargas repetidas a cada requisição
_MODEL_CACHE: Dict[str, Any] = {}


class EmbeddingValidationError(ValueError):
    """Exceção levantada quando um vetor gerado viola os critérios de validação."""
    pass


class BaseEmbeddingProvider(ABC):
    """Interface abstrata desacoplada para provedores de embeddings."""

    def __init__(self, model_name: str, dimension: int = 384) -> None:
        self.model_name = model_name
        self.dimension = dimension

    @abstractmethod
    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        """Gera embeddings para uma lista de fragmentos documentais/passagens."""
        pass

    @abstractmethod
    def embed_query(self, text: str) -> List[float]:
        """Gera embedding para uma consulta/pergunta de usuário."""
        pass

    def validate_vector(self, vector: List[float], source_label: str = "vetor") -> None:
        """Valida que o vetor gerado atende a todos os critérios de qualidade matemática.

        Critérios:
        - Não nulo e não vazio;
        - Lista com tamanho exatamente igual à dimensão configurada;
        - Todos os elementos são números reais válidos (float);
        - Nenhum valor é NaN;
        - Nenhum valor é infinito (+Inf ou -Inf).
        """
        if not vector or not isinstance(vector, list):
            raise EmbeddingValidationError(f"{source_label} gerado está vazio ou não é uma lista.")

        if len(vector) != self.dimension:
            raise EmbeddingValidationError(
                f"{source_label} gerado possui dimensão incorreta: {len(vector)} "
                f"(esperado: {self.dimension})."
            )

        for i, val in enumerate(vector):
            if not isinstance(val, (int, float)):
                raise EmbeddingValidationError(
                    f"{source_label} contém valor não numérico no índice {i}: {type(val)}"
                )
            if math.isnan(val):
                raise EmbeddingValidationError(
                    f"{source_label} contém valor NaN no índice {i}."
                )
            if math.isinf(val):
                raise EmbeddingValidationError(
                    f"{source_label} contém valor infinito ({val}) no índice {i}."
                )


class SentenceTransformerEmbeddingProvider(BaseEmbeddingProvider):
    """Provedor local de embeddings baseado na biblioteca sentence-transformers em CPU.

    Modelo padrão: intfloat/multilingual-e5-small (dimensão 384).
    
    Arquitetura de Prefixos E5:
    O modelo Multilingual-E5 foi treinado como um modelo de recuperação densa assimétrica.
    Ele exige obrigatoriamente prefixos nas entradas para orientar o espaço de similaridade:
    - Passagens / Documentos: 'passage: '
    - Consultas / Buscas: 'query: '
    A omissão ou inversão desses prefixos degrada severamente a acurácia da busca de cosseno.
    """

    DEFAULT_MODEL = "intfloat/multilingual-e5-small"
    PASSAGE_PREFIX = "passage: "
    QUERY_PREFIX = "query: "

    def __init__(
        self,
        model_name: str = DEFAULT_MODEL,
        dimension: int = 384,
        device: str = "cpu",
        normalize_embeddings: bool = True,
    ) -> None:
        super().__init__(model_name=model_name, dimension=dimension)
        self.device = device
        self.normalize_embeddings = normalize_embeddings
        self._model: Optional[Any] = None

    def _get_model(self) -> Any:
        """Carrega o modelo de forma preguiçosa (lazy loading) e valida sua dimensão."""
        cache_key = f"{self.model_name}:{self.device}"
        if cache_key in _MODEL_CACHE:
            self._model = _MODEL_CACHE[cache_key]
            return self._model

        if self._model is None:
            try:
                from sentence_transformers import SentenceTransformer
            except ImportError as exc:
                raise RuntimeError(
                    "sentence-transformers não está instalado no ambiente. "
                    "Execute 'pip install sentence-transformers'."
                ) from exc

            # Tenta carregar localmente primeiro para evitar chamadas de rede lentas ao HuggingFace Hub
            try:
                self._model = SentenceTransformer(self.model_name, device=self.device, local_files_only=True)
            except Exception:
                self._model = SentenceTransformer(self.model_name, device=self.device)

            # Valida dimensão intrínseca do modelo carregado
            get_dim_func = getattr(
                self._model,
                "get_embedding_dimension",
                getattr(self._model, "get_sentence_embedding_dimension", None),
            )
            if get_dim_func:
                actual_dim = get_dim_func()
                if actual_dim != self.dimension:
                    raise EmbeddingValidationError(
                        f"Modelo '{self.model_name}' possui dimensão {actual_dim}, "
                        f"mas o provedor espera {self.dimension}."
                    )
            _MODEL_CACHE[cache_key] = self._model
        return self._model

    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        """Gera embeddings para lote de textos com prefixo 'passage: ' e normalização."""
        if not texts:
            return []

        model = self._get_model()
        # Adiciona prefixo assimétrico passage: caso ainda não esteja presente
        prefixed_texts = [
            t if t.startswith(self.PASSAGE_PREFIX) else f"{self.PASSAGE_PREFIX}{t}"
            for t in texts
        ]

        raw_vectors = model.encode(
            prefixed_texts,
            normalize_embeddings=self.normalize_embeddings,
            show_progress_bar=False,
            device=self.device,
        )

        vectors: List[List[float]] = []
        for idx, vec in enumerate(raw_vectors):
            vec_list = [float(x) for x in vec]
            self.validate_vector(vec_list, source_label=f"Embedding do documento [{idx}]")
            vectors.append(vec_list)

        return vectors

    def embed_query(self, text: str) -> List[float]:
        """Gera embedding para consulta individual com prefixo 'query: ' e normalização."""
        if not text or not text.strip():
            raise ValueError("Texto da consulta não pode ser vazio.")

        model = self._get_model()
        cleaned_text = text.strip()
        prefixed = (
            cleaned_text
            if cleaned_text.startswith(self.QUERY_PREFIX)
            else f"{self.QUERY_PREFIX}{cleaned_text}"
        )

        raw_vector = model.encode(
            prefixed,
            normalize_embeddings=self.normalize_embeddings,
            show_progress_bar=False,
            device=self.device,
        )

        vec_list = [float(x) for x in raw_vector]
        self.validate_vector(vec_list, source_label="Embedding da consulta")
        return vec_list


@lru_cache
def get_embedding_provider(
    provider_type: str = "sentence_transformers",
    model_name: str = SentenceTransformerEmbeddingProvider.DEFAULT_MODEL,
    dimension: int = 384,
) -> BaseEmbeddingProvider:
    """Fábrica singleton de provedores de embeddings com cache."""
    if provider_type == "sentence_transformers":
        return SentenceTransformerEmbeddingProvider(model_name=model_name, dimension=dimension)
    raise ValueError(f"Provedor de embedding '{provider_type}' não suportado.")
