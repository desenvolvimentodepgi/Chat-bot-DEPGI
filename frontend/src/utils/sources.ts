import { SourceCitation } from '../services/api';

/**
 * Desduplica a lista de fontes documentais de uma resposta.
 * - Se houver mais de uma referência repetida para o mesmo documento, exibe apenas 1.
 * - Se houver mais de uma referência diferente, exibe todas as referências distintas.
 * - Prioriza preservar URLs/links funcionais e a maior pontuação de similaridade.
 */
export function deduplicateSources(sources?: SourceCitation[] | null): SourceCitation[] {
  if (!sources || !Array.isArray(sources) || sources.length === 0) {
    return [];
  }

  const map = new Map<string, SourceCitation>();

  for (const src of sources) {
    if (!src || !src.file_name) continue;

    const trimmedName = src.file_name.trim();
    if (!trimmedName) continue;

    // Chave única para o documento (normalizado em minúsculas)
    const key = trimmedName.toLowerCase();

    if (!map.has(key)) {
      map.set(key, { ...src, file_name: trimmedName });
    } else {
      const existing = map.get(key)!;

      // Se a entrada anterior não tinha link e a nova tem, aproveita o link
      const resolvedUrl = existing.url || src.url;
      const resolvedLink = existing.link || src.link;
      const resolvedWebViewLink = existing.web_view_link || src.web_view_link;

      // Mantém a maior similaridade entre as ocorrências do mesmo documento
      const bestSimilarity =
        existing.similarity !== undefined && src.similarity !== undefined
          ? Math.max(existing.similarity, src.similarity)
          : existing.similarity ?? src.similarity;

      map.set(key, {
        ...existing,
        url: resolvedUrl,
        link: resolvedLink,
        web_view_link: resolvedWebViewLink,
        similarity: bestSimilarity,
      });
    }
  }

  return Array.from(map.values());
}
