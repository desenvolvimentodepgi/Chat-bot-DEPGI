import { afterEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { AuthProvider } from '../context/AuthContext';
import { ChatScreen } from '../pages/ChatScreen';
import { api, ChatQueryResponse, SourceCitation } from '../services/api';

afterEach(() => vi.restoreAllMocks());

const ppt: SourceCitation = {
  file_name: 'Missão, visão e valores.pptx', similarity: 0.88,
  support_status: 'verified', slide_number: 1, web_view_link: 'https://example.org/vision',
};
const panel: SourceCitation = {
  file_name: 'Painel.xlsx', similarity: 0.87, web_view_link: 'https://example.org/panel',
};

async function ask(overrides: Partial<ChatQueryResponse> = {}) {
  localStorage.setItem('emserh_jwt_token', 'test-token');
  localStorage.setItem('emserh_user_profile', JSON.stringify({ id: 'u', role: 'user', nome: 'Teste', status: 'active' }));
  vi.spyOn(api, 'queryChat').mockResolvedValueOnce({
    query: 'Qual a visão?', answer: 'Ser referência em integração estratégica.',
    grounding_status: 'answered', sources: [ppt], consulted_sources: [ppt, panel],
    attribution: { status: 'verified' }, similarity_scores: [0.88], model_name: 'mock', ...overrides,
  });
  render(<AuthProvider><ChatScreen /></AuthProvider>);
  fireEvent.change(screen.getByPlaceholderText(/Digite sua dúvida institucional/i), { target: { value: 'Qual a visão?' } });
  fireEvent.click(screen.getByRole('button', { name: /Consultar/i }));
  await waitFor(() => expect(screen.getByTestId('message-assistant')).toBeInTheDocument());
}

describe('Fontes com suporte validado', () => {
  it('mostra o PPTX e mantém a planilha consultada fora das fontes', async () => {
    await ask();
    expect(screen.getByTestId('response-source')).toHaveTextContent(ppt.file_name);
    expect(screen.queryByText(panel.file_name)).not.toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Link' })).toHaveAttribute('href', ppt.web_view_link);
  });

  it('mostra duas fontes necessárias mesmo com scores distantes', async () => {
    await ask({ sources: [ppt, { ...panel, similarity: 0.41, support_status: 'verified' }] });
    expect(screen.getByTestId('response-source')).toHaveTextContent(ppt.file_name);
    expect(screen.getByTestId('response-source')).toHaveTextContent(panel.file_name);
    expect(screen.getAllByRole('link', { name: 'Link' })).toHaveLength(2);
  });

  it('não promove resposta antiga sem contrato de validação a fundamentada', async () => {
    await ask({ attribution: undefined, sources: [ppt, panel] });
    expect(screen.queryByTestId('response-source')).not.toBeInTheDocument();
    expect(screen.getByTestId('grounding-badge')).toHaveTextContent('Não Fundamentada');
  });

  it('ignora fonte sem aprovação mesmo dentro de sources', async () => {
    await ask({ sources: [ppt, panel] });
    expect(screen.getByTestId('response-source')).not.toHaveTextContent(panel.file_name);
  });

  it('exibe fontes de conflito validadas sem escolher a maior similaridade', async () => {
    await ask({ grounding_status: 'conflicted', sources: [ppt, { ...panel, similarity: 0.5, support_status: 'verified' }] });
    expect(screen.getByTestId('grounding-badge')).toHaveTextContent('Fontes divergentes');
    expect(screen.getAllByRole('link', { name: 'Link' })).toHaveLength(2);
  });

  it('não exibe fontes para suporte rejeitado', async () => {
    await ask({ grounding_status: 'unanswered', sources: [], attribution: { status: 'rejected' } });
    expect(screen.queryByTestId('response-source')).not.toBeInTheDocument();
    expect(screen.queryByText(panel.file_name)).not.toBeInTheDocument();
  });

  it('não oculta fonte documental quando há também uma fonte curada', async () => {
    await ask({ curation_item_id: 'curated', curation_reviewer_name: 'Curador', curation_reviewer_sector: 'DEPGI',
      sources: [{ ...ppt, is_curated: true }, { ...panel, support_status: 'verified' }] });
    expect(screen.getByTestId('response-source')).toHaveTextContent(ppt.file_name);
    expect(screen.getByTestId('response-source')).toHaveTextContent(panel.file_name);
  });
});
