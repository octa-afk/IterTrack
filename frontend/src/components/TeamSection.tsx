import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { me } from '../api/auth';
import { ApiError, clearToken } from '../api/client';
import {
  getInvitation,
  listMembers,
  revokeInvitation,
  rotateInvitation,
  updateMember,
} from '../api/organizations';
import type { Member, MemberChanges, Organization, UserResponse } from '../api/types';
import { useDashboard } from '../state/useDashboard';
import { ConfirmDialog } from './ConfirmDialog';
import { RowMenu, type OpcionMenu } from './RowMenu';
import { StateIcon } from './StateIcon';
import { Toast } from './Toast';

/*
 * «Equipo»: invitar gente y administrar los integrantes. Sólo para el
 * administrador de la organización. Lo comparten la sección Ajustes de
 * escritorio y la pantalla móvil; cada una aporta la clase de sus tarjetas.
 */
const ROLES: Record<string, string> = {
  org_admin: 'Administrador',
  member: 'Solo lectura',
};

const DIAS_INVITACION = 7;

interface Confirmacion {
  miembro: Member;
  cambios: MemberChanges;
  titulo: string;
  texto: string;
  accion: string;
}

function vigencia(org: Organization): string {
  if (org.invitation_revoked_at) return 'Revocado';
  if (!org.invitation_active) return 'Vencido';
  if (!org.invitation_expires_at) return 'Sin vencimiento';
  return `Vence el ${new Date(org.invitation_expires_at).toLocaleDateString('es-AR')}`;
}

export function TeamSection({ cardClass }: { cardClass: string }) {
  const { role } = useDashboard();
  return role === 'org_admin' ? <Equipo cardClass={cardClass} /> : null;
}

function Equipo({ cardClass }: { cardClass: string }) {
  const navigate = useNavigate();
  const [yo, setYo] = useState<UserResponse | null>(null);
  const [org, setOrg] = useState<Organization | null>(null);
  const [miembros, setMiembros] = useState<Member[] | null>(null);
  const [confirmacion, setConfirmacion] = useState<Confirmacion | null>(null);
  const [error, setError] = useState('');
  const [aviso, setAviso] = useState('');
  const [enviando, setEnviando] = useState(false);
  const campoEnlace = useRef<HTMLInputElement>(null);

  const fallar = (fallo: unknown, porDefecto: string) => {
    if (fallo instanceof ApiError && fallo.status === 401) {
      clearToken();
      navigate('/');
      return;
    }
    setError(fallo instanceof ApiError ? fallo.message : porDefecto);
  };

  useEffect(() => {
    let vigente = true;
    (async () => {
      const usuario = await me();
      const [invitacion, lista] = await Promise.all([
        getInvitation(usuario.organization_id),
        listMembers(usuario.organization_id),
      ]);
      if (!vigente) return;
      setYo(usuario);
      setOrg(invitacion);
      setMiembros(lista);
    })().catch((fallo: unknown) => {
      if (vigente) fallar(fallo, 'No se pudo cargar tu equipo');
    });
    return () => {
      vigente = false;
    };
    // Sólo al montar.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const enlace = org ? `${location.origin}/register?code=${encodeURIComponent(org.invitation_code)}` : '';

  const copiar = async () => {
    setError('');
    setAviso('');
    try {
      // En HTTP `navigator.clipboard` no existe y esto también lanza.
      await navigator.clipboard.writeText(enlace);
      setAviso('Enlace copiado.');
    } catch {
      campoEnlace.current?.focus();
      campoEnlace.current?.select();
      setError('No se pudo copiar solo. El enlace quedó seleccionado: copialo a mano.');
    }
  };

  const cambiarInvitacion = async (
    pedido: () => Promise<Organization>,
    exito: string,
    porDefecto: string,
  ) => {
    setError('');
    setAviso('');
    setEnviando(true);
    try {
      setOrg(await pedido());
      setAviso(exito);
    } catch (fallo) {
      fallar(fallo, porDefecto);
    } finally {
      setEnviando(false);
    }
  };

  const aplicar = async (miembro: Member, cambios: MemberChanges) => {
    if (!yo) return;
    setError('');
    setAviso('');
    setEnviando(true);
    try {
      const actualizado = await updateMember(yo.organization_id, miembro.id, cambios);
      setMiembros((lista) => lista?.map((m) => (m.id === actualizado.id ? actualizado : m)) ?? null);
      setAviso('Integrante actualizado.');
    } catch (fallo) {
      fallar(fallo, 'No se pudo actualizar el integrante');
    } finally {
      setEnviando(false);
      setConfirmacion(null);
    }
  };

  const opciones = (miembro: Member): OpcionMenu[] => [
    miembro.role === 'org_admin'
      ? {
          etiqueta: 'Pasar a solo lectura',
          deshabilitada: enviando,
          onElegir: () => void aplicar(miembro, { role: 'member' }),
        }
      : {
          etiqueta: 'Hacer administrador',
          deshabilitada: enviando,
          onElegir: () =>
            setConfirmacion({
              miembro,
              cambios: { role: 'org_admin' },
              titulo: `¿Hacer administrador a ${miembro.full_name}?`,
              texto: 'Va a poder invitar gente, administrar integrantes y editar la flota.',
              accion: 'Hacer administrador',
            }),
        },
    miembro.disabled
      ? {
          etiqueta: 'Habilitar',
          deshabilitada: enviando,
          onElegir: () => void aplicar(miembro, { disabled: false }),
        }
      : {
          etiqueta: 'Deshabilitar',
          peligro: true,
          deshabilitada: enviando,
          onElegir: () =>
            setConfirmacion({
              miembro,
              cambios: { disabled: true },
              titulo: `¿Deshabilitar a ${miembro.full_name}?`,
              texto: 'No va a poder iniciar sesión hasta que lo habilites de nuevo.',
              accion: 'Deshabilitar',
            }),
        },
  ];

  const nuevoEnlace = () =>
    void cambiarInvitacion(
      () => rotateInvitation(org!.id, DIAS_INVITACION),
      'Enlace nuevo generado.',
      'No se pudo generar el enlace',
    );

  return (
    <>
      <Toast kind="error" mensaje={error} onCerrar={() => setError('')} />
      <Toast kind="ok" mensaje={aviso} onCerrar={() => setAviso('')} />

      <div className={cardClass}>
        <div className="card-h">
          <h3>Invitar</h3>
        </div>
        {org && (
          <div className="trip-form">
            {org.invitation_active && (
              <>
                <label className="field">
                  <span>Enlace de invitación</span>
                  <input
                    ref={campoEnlace}
                    value={enlace}
                    readOnly
                    onFocus={(e) => e.target.select()}
                  />
                </label>
                <button type="button" className="btn-primary" onClick={() => void copiar()}>
                  Copiar enlace
                </button>
              </>
            )}
            <span className="hint">{vigencia(org)}</span>
            <div className="equipo-botones">
              <button type="button" className="btn-secondary" disabled={enviando} onClick={nuevoEnlace}>
                Nuevo enlace
              </button>
              {org.invitation_active && (
                <button
                  type="button"
                  className="btn-secondary"
                  disabled={enviando}
                  onClick={() =>
                    void cambiarInvitacion(
                      () => revokeInvitation(org.id),
                      'Enlace revocado.',
                      'No se pudo revocar el enlace',
                    )
                  }
                >
                  Revocar
                </button>
              )}
            </div>
            <span className="hint">
              Un enlace nuevo vence en {DIAS_INVITACION} días y el anterior deja de servir.
            </span>
          </div>
        )}
      </div>

      <div className={cardClass}>
        <div className="card-h">
          <h3>Integrantes</h3>
        </div>
        {miembros && (
          <ul className="equipo-lista">
            {miembros.map((miembro) => (
              <li key={miembro.id} className="equipo-fila">
                <div className="equipo-datos">
                  <b>
                    {miembro.full_name}
                    {miembro.id === yo?.id && ' (vos)'}
                  </b>
                  <span>
                    {miembro.username} · {miembro.email}
                  </span>
                  <span className="equipo-estado">
                    {ROLES[miembro.role] ?? miembro.role} ·
                    <StateIcon kind={miembro.disabled ? 'cancelled' : 'ok'} />
                    {miembro.disabled ? 'Deshabilitado' : 'Habilitado'}
                  </span>
                </div>
                {miembro.id !== yo?.id && (
                  <RowMenu
                    opciones={opciones(miembro)}
                    etiqueta={`Más opciones de ${miembro.full_name}`}
                  />
                )}
              </li>
            ))}
          </ul>
        )}
      </div>

      <ConfirmDialog
        abierto={confirmacion !== null}
        titulo={confirmacion?.titulo ?? ''}
        accion={confirmacion?.accion ?? ''}
        ocupado={enviando}
        onCancelar={() => setConfirmacion(null)}
        onConfirmar={() => {
          if (confirmacion) void aplicar(confirmacion.miembro, confirmacion.cambios);
        }}
      >
        {confirmacion?.texto}
      </ConfirmDialog>
    </>
  );
}
