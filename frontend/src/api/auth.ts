/* Auth endpoints. Contract: source/services/auth.py. */
import { apiRequest } from './client';
import type { Token, UserCreate, UserResponse } from './types';

/**
 * POST /auth/login — OAuth2 Password Flow (x-www-form-urlencoded).
 * The backend expects a form body, not JSON.
 */
export function login(username: string, password: string): Promise<Token> {
  return apiRequest<Token>('/auth/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    body: new URLSearchParams({ username, password }),
  });
}

/** POST /auth/register — JSON body, returns the created user (201). */
export function register(payload: UserCreate): Promise<UserResponse> {
  return apiRequest<UserResponse>('/auth/register', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

/** PATCH /auth/me — sólo viajan los campos que cambian. */
export function updateMe(changes: { full_name?: string; email?: string }): Promise<UserResponse> {
  return apiRequest<UserResponse>('/auth/me', {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(changes),
  });
}

/**
 * POST /auth/me/password — cierra las demás sesiones y devuelve un token nuevo
 * para esta; una contraseña actual errada responde 400.
 */
export function changePassword(current_password: string, new_password: string): Promise<Token> {
  return apiRequest<Token>('/auth/me/password', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ current_password, new_password }),
  });
}

/**
 * POST /auth/me/sessions/revoke — cierra la sesión en todos los dispositivos.
 * Devuelve un token nuevo para que este siga con sesión.
 */
export function revokeSessions(): Promise<Token> {
  return apiRequest<Token>('/auth/me/sessions/revoke', { method: 'POST' });
}

/** GET /auth/me — the current user for the active bearer token. */
export function me(): Promise<UserResponse> {
  return apiRequest<UserResponse>('/auth/me');
}
