/* Invitación e integrantes. Contract: source/services/organizations.py. */
import { apiRequest } from './client';
import type { Member, MemberChanges, Organization } from './types';

export function getInvitation(organizationId: number): Promise<Organization> {
  return apiRequest<Organization>(`/organizations/${organizationId}/invitation`);
}

/** Genera un código nuevo; el anterior deja de servir. */
export function rotateInvitation(
  organizationId: number,
  expires_in_days: number,
): Promise<Organization> {
  return apiRequest<Organization>(`/organizations/${organizationId}/invitation/rotate`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ expires_in_days }),
  });
}

export function revokeInvitation(organizationId: number): Promise<Organization> {
  return apiRequest<Organization>(`/organizations/${organizationId}/invitation`, {
    method: 'DELETE',
  });
}

export function listMembers(organizationId: number): Promise<Member[]> {
  return apiRequest<Member[]>(`/organizations/${organizationId}/members`);
}

export function updateMember(
  organizationId: number,
  userId: number,
  changes: MemberChanges,
): Promise<Member> {
  return apiRequest<Member>(`/organizations/${organizationId}/members/${userId}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(changes),
  });
}
