/* Autorización de aplicaciones MCP. Contrato: odd/tasks/mcp-oauth.md. */
import { apiRequest } from './client';
import type { OAuthApplication, OAuthConsent, OAuthDecision } from './types';

/** GET /oauth/consent — qué aplicación pide acceso y con qué cuenta. */
export function getConsent(solicitud: string): Promise<OAuthConsent> {
  return apiRequest<OAuthConsent>(`/oauth/consent?solicitud=${encodeURIComponent(solicitud)}`);
}

/** POST /oauth/consent — devuelve a dónde volver, haya aceptado o no. */
export function decideConsent(solicitud: string, aprobar: boolean): Promise<OAuthDecision> {
  return apiRequest<OAuthDecision>('/oauth/consent', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ solicitud, aprobar }),
  });
}

export function listApplications(): Promise<OAuthApplication[]> {
  return apiRequest<OAuthApplication[]>('/oauth/applications');
}

export function disconnectApplication(id: number): Promise<void> {
  return apiRequest<void>(`/oauth/applications/${id}`, { method: 'DELETE' });
}
