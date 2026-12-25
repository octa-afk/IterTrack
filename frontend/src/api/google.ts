/* «Continuar con Google». Contrato: odd/tasks/google-login.md. */
import { apiRequest } from './client';
import type { GoogleStatus, Token } from './types';

/** La navegación que empieza el ingreso: es una redirección, no un pedido. */
export const GOOGLE_START_URL = '/auth/google/start';

export function googleStatus(): Promise<GoogleStatus> {
  return apiRequest<GoogleStatus>('/auth/google');
}

/** POST /auth/google/link — devuelve a qué dirección de Google hay que ir. */
export function startGoogleLink(current_password: string): Promise<{ url: string }> {
  return apiRequest<{ url: string }>('/auth/google/link', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ current_password }),
  });
}

export function unlinkGoogle(): Promise<void> {
  return apiRequest<void>('/auth/google', { method: 'DELETE' });
}

let canje: Promise<Token> | null = null;

/**
 * POST /auth/google/session — cambia la cookie por el token. La cookie sirve una
 * sola vez y StrictMode corre los efectos dos: ambos comparten el mismo pedido.
 */
export function openGoogleSession(): Promise<Token> {
  canje ??= apiRequest<Token>('/auth/google/session', { method: 'POST' }).finally(() => {
    canje = null;
  });
  return canje;
}
