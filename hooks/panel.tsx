import { atom, read, update } from 'claude-code'
import type { EngineInterface, RenderInput } from 'claude-code'

import type { Lista, Novedad, PanelProyecto, Pestana, ResumenProyecto, Vista } from '../types'
import {
  celda,
  cifra,
  colorDe,
  ENTORNO_INICIAL,
  fila,
  hora,
  horaODia,
  LIMITES_INICIALES,
  NOVEDADES_INICIALES,
  PESTANAS,
  RECOGIDA_INICIAL,
  recogiendo,
  textoDesajuste,
  textoMemoria,
  textoMezcla,
  textoNovedades,
  vacio,
  VISTA_INICIAL,
} from './datos'
import { recoger } from './logica'
import type { Estado } from './logica'

// Átomos (ver datos.ts): la referencia va literal en cada fichero que los usa.
const datos = atom({ plugin: 'pulso', key: 'datos' } as const, vacio(), { shape: 'datos-2' })
const vista = atom({ plugin: 'pulso', key: 'vista' } as const, VISTA_INICIAL, { shape: 'vista-2' })
const recogida = atom({ plugin: 'pulso', key: 'recogida' } as const, RECOGIDA_INICIAL, { shape: 'recogida-2' })
const entorno = atom({ plugin: 'pulso', key: 'entorno' } as const, ENTORNO_INICIAL, { shape: 'entorno-1' })
const limites = atom({ plugin: 'pulso', key: 'limites' } as const, LIMITES_INICIALES, { shape: 'limites-2' })
const novedades = atom({ plugin: 'pulso', key: 'novedades' } as const, NOVEDADES_INICIALES as Novedad[], { shape: 'novedades-1' })

const NOMBRE: Record<Pestana, string> = {
  pulso: 'Pulso',
  resumen: 'Resumen',
  sesiones: 'Sesiones',
  contexto: 'Contexto',
  pendiente: 'Pendiente',
  calidad: 'Calidad',
  costes: 'Costes',
  recursos: 'Recursos',
  buzon: 'Buzón',
}

type Col = { ancho: number; derecha?: boolean }
type Tono = 'success' | 'warning' | 'error' | undefined

/** Elige la vista: guarda en el átomo y, si hay almacén, en `$.store` para la próxima sesión. */
async function elegir($: EngineInterface, v: Vista) {
  await update($, vista, () => v)
  try {
    await $.store.set('vista', v)
  } catch {
    // sin almacén: sólo esta sesión
  }
}

const mas = (l: Lista<unknown>, mostradas: number) =>
  l.total > mostradas ? `… y ${l.total - mostradas} más` : ''

export async function dibujar($: EngineInterface, e: RenderInput<'Pane'>, est: Estado) {
  const { Box, Text, Button, Markdown, Progress } = $.ui.resolve(e)
  const d = await read($, datos)
  const v = await read($, vista)
  const r = await read($, recogida)
  const ent = await read($, entorno)
  const lim = await read($, limites)
  const midiendo = recogiendo(r, await $.clock.now())
  // Guarda de versiones: sólo valores que casan con su patrón (lo demás no se pinta).
  const nuevas = textoNovedades(await read($, novedades))
  const avisoNovedades = nuevas ? `⚠ ${nuevas} — toca investigación de capacidades` : ''

  const ancho = Math.max(30, e.props.bodyColumns || 80)
  const maxFilas = Math.max(6, Math.min(30, (e.props.scroll?.bodyRows ?? 24) - 6))
  const resumen = d.resumen

  const linea = (texto: string, tono?: Tono, tenue = false) =>
    tono ? <Text color={tono}>{texto}</Text> : tenue ? <Text dimColor>{texto}</Text> : <Text>{texto}</Text>
  const titulo = (texto: string) => <Text bold>{texto}</Text>
  const tabla = (cabecera: string[], cols: Col[], filas: { valores: (string | number)[]; tono?: Tono }[], resto = '') => (
    <Box flexDirection="column" overflowX="scroll">
      <Text dimColor>{fila(cabecera, cols, ancho)}</Text>
      {filas.map(f => linea(fila(f.valores, cols, ancho), f.tono))}
      {resto ? <Text dimColor>{resto}</Text> : null}
    </Box>
  )

  // Proyectos que se pueden elegir: los del resumen, o los de la configuración si aún no hay resumen.
  const proyectos: { id: string; nombre: string; pulso: boolean }[] = resumen
    ? resumen.proyectos.map(p => ({ id: p.id, nombre: p.nombre, pulso: p.pulso !== null }))
    : ent.proyectos

  // --- Vistazo (widget): una línea por proyecto ---
  if (e.props.placement === 'widget') {
    if (!resumen) return linea(ent.falta || 'Sin datos todavía: pulsa Refrescar', ent.falta ? 'warning' : undefined)

    return (
      <Box flexDirection="column">
        {avisoNovedades ? linea(avisoNovedades, 'warning') : null}
        {resumen.proyectos.map(p =>
          linea(
            `${p.nombre} · en marcha ${p.sesionesEnMarcha} · pend. ${p.pendientesConfigurados ? p.pendientesAbiertos : '—'} · te espera ${p.pulso?.espera ?? 0}` +
              (p.desajustes + p.eventosAbiertos > 0 ? ` · ⚠ ${p.desajustes + p.eventosAbiertos}` : ''),
            p.error ? 'error' : p.pendientesAltos > 0 || p.eventosAbiertos > 0 ? 'warning' : undefined,
          ),
        )}
      </Box>
    )
  }

  // --- Cabecera ---
  const cab = resumen?.cabecera
  // Sin proyectos con pendientes configurados (o sin el dato) la cabecera no afirma «0 pendientes».
  const pendientes =
    cab && (cab.pendientesConfigurados ?? 0) > 0
      ? `${cab.pendientesAbiertos} pendientes abiertos (${cab.pendientesAltos} altos)`
      : 'pendientes —'
  const frase = cab
    ? `${cab.sesiones24h} sesiones con actividad en 24 h · ${pendientes} · ` +
      `${cab.teEspera} decisiones te esperan · ${cab.desajustes} desajustes de modelo`
    : ent.falta
      ? 'Sin configurar'
      : 'Sin datos todavía: pulsa Refrescar'
  const hasta = (iso: string, conDia: boolean) => {
    const h = hora(iso, conDia)

    return h === '—' ? '' : ` (hasta ${h})`
  }
  const plan =
    lim.cincoHoras !== null || lim.sieteDias !== null
      ? ` · plan 5 h ${lim.cincoHoras === null ? '—' : `${Math.round(lim.cincoHoras)} %${hasta(lim.reinicioCincoHoras, false)}`}` +
        ` · 7 días ${lim.sieteDias === null ? '—' : `${Math.round(lim.sieteDias)} %${hasta(lim.reinicioSieteDias, true)}`}`
      : ''
  const tiempos = `medido ${hora(resumen?.medido)} · coordinación ${horaODia(resumen?.coordinacion?.actualizado, resumen?.medido)}${plan}`
  const memoria = textoMemoria(resumen?.memoria, await $.clock.now())
  const avisos: string[] = []
  if (avisoNovedades) avisos.push(avisoNovedades)
  if (ent.falta) avisos.push(ent.falta)
  if (r.ultimoError) avisos.push(`No se pudo recoger: ${r.ultimoError}. Se muestran los datos de ${hora(resumen?.medido)}`)
  if (r.sinProcesos) avisos.push(`Este anfitrión no deja lanzar procesos: deja corriendo ${ent.ordenVigilar}`)
  if (d.errores.resumen) avisos.push(d.errores.resumen)

  const cabecera = (
    <Box flexDirection="column">
      {linea(frase)}
      <Box flexDirection="row" gap={2} flexWrap="wrap">
        <Button key="refrescar" variant="primary" onPress={() => recoger($, est)}>
          {midiendo ? 'Midiendo…' : 'Refrescar'}
        </Button>
        <Text dimColor>{tiempos}</Text>
      </Box>
      {memoria ? linea(memoria.linea, memoria.tono) : null}
      {memoria ? memoria.reservas.slice(0, 5).map(x => linea(x, undefined, true)) : null}
      {memoria && memoria.reservas.length > 5 ? linea(`  … y ${memoria.reservas.length - 5} más`, undefined, true) : null}
      {avisos.map(a => linea(a, 'warning'))}
    </Box>
  )

  // --- Selector de proyecto ---
  const elegido = proyectos.find(p => p.id === v.proyecto)
  const selector = (
    <Box flexDirection="row" gap={1} flexWrap="wrap">
      <Button key="p-*" variant={elegido ? 'secondary' : 'primary'} onPress={() => elegir($, { ...v, proyecto: '' })}>
        Todos
      </Button>
      {proyectos.map(p => (
        <Button
          key={`p-${p.id}`}
          variant={elegido?.id === p.id ? 'primary' : 'secondary'}
          onPress={() => elegir($, { proyecto: p.id, pestana: p.pulso ? 'pulso' : v.pestana === 'pulso' ? 'resumen' : v.pestana })}
        >
          {p.nombre}
        </Button>
      ))}
    </Box>
  )

  const cuerpo = elegido ? vistaProyecto(elegido) : vistaGlobal()

  return (
    <Box flexDirection="column" gap={1}>
      {cabecera}
      {selector}
      {cuerpo}
    </Box>
  )

  // ------------------------------------------------------------------
  function vistaGlobal() {
    if (!resumen) return linea(ent.falta ? 'Sin configurar' : 'Sin datos todavía: pulsa Refrescar', ent.falta ? 'warning' : undefined)
    const cols: Col[] = [
      { ancho: 22 },
      { ancho: 11 },
      { ancho: 9, derecha: true },
      { ancho: 9, derecha: true },
      { ancho: 9, derecha: true },
      { ancho: 13, derecha: true },
      { ancho: 7, derecha: true },
      { ancho: 6, derecha: true },
    ]
    const cabeceraTabla = ['proyecto', 'pulso', 'marcha/rec', 'pend/alt', 'wt (int)', 'tokens (hoy)', 'eventos', 'desaj.']
    const filaDe = (p: ResumenProyecto) =>
      fila(
        [
          p.nombre,
          p.pulso ? (p.pulso.existe ? p.pulso.actualizado || 'sin fecha' : 'sin fichero') : '—',
          `${p.sesionesEnMarcha}/${p.sesionesRecientes}`,
          p.pendientesConfigurados ? `${p.pendientesAbiertos}/${p.pendientesAltos}` : '—',
          `${p.worktrees} (${p.worktreesIntegrados})`,
          `${cifra(p.tokensSalida)} (${cifra(p.tokensSalidaHoy)})`,
          p.eventosAbiertos,
          p.desajustes,
        ],
        cols,
        ancho,
      )

    return (
      <Box flexDirection="column" gap={1}>
        <Box flexDirection="column" overflowX="scroll">
          <Text dimColor>{fila(cabeceraTabla, cols, ancho)}</Text>
          {resumen.proyectos.map(p => (
            <Box flexDirection="column">
              {linea(filaDe(p), p.error ? 'error' : undefined)}
              {d.errores[p.id] ? linea(`  ${d.errores[p.id]}`, 'error') : null}
              {p.error ? linea(`  ${p.error}`, 'error') : null}
              {p.pulso && p.pulso.existe && p.pulso.enCurso
                ? linea(`  en curso: ${p.pulso.enCurso}${p.pulso.enCursoMas > 0 ? ` (+${p.pulso.enCursoMas})` : ''}`)
                : null}
              {p.pulso && p.pulso.existe && p.pulso.siguiente ? linea(`  siguiente: ${p.pulso.siguiente}`) : null}
              {p.pulso && p.pulso.espera > 0 ? linea(`  te espera: ${p.pulso.espera}`, 'warning') : null}
              {p.pulso && !p.pulso.existe ? linea(`  sin ${p.pulso.fichero} en ${p.pulso.ref || 'la rama principal'}`, undefined, true) : null}
            </Box>
          ))}
        </Box>
        <Box flexDirection="column">
          {titulo('Qué espera de ti')}
          {resumen.esperaDecision.length === 0
            ? linea('Nada espera decisión.', undefined, true)
            : resumen.esperaDecision.map(x => linea(`${x.proyecto}: ${x.prioridad}${x.nota ? ` — ${x.nota}` : ''}`, 'error'))}
        </Box>
        <Box flexDirection="column">
          {titulo('Alertas')}
          {resumen.alertas.length === 0
            ? linea('Sin alertas.', undefined, true)
            : resumen.alertas.map(a => linea(`${a.nivel === 'mal' ? 'Mal' : 'Aviso'}: ${a.texto}`, a.nivel === 'mal' ? 'error' : 'warning'))}
        </Box>
        <Box flexDirection="column">
          {titulo('Orquestadoras')}
          {resumen.orquestadoras.length === 0
            ? linea('Ninguna orquestadora reconocida.', undefined, true)
            : resumen.orquestadoras.map(o =>
                linea(
                  `${o.titulo}${o.historica ? ' (histórica)' : ''} · última ${hora(o.ultimaActividad, true)} · hoy ${cifra(o.tokensSalidaHoy)} tokens · ${o.modeloDominante ?? '—'}`,
                  undefined,
                  o.historica === true,
                ),
              )}
        </Box>
      </Box>
    )
  }

  // ------------------------------------------------------------------
  function vistaProyecto(p: { id: string; nombre: string; pulso: boolean }) {
    const panel = d.paneles[p.id]
    const pestanas = PESTANAS.filter(t => t !== 'pulso' || p.pulso)
    const activa: Pestana = pestanas.includes(v.pestana) ? v.pestana : (pestanas[0] ?? 'resumen')
    const barra = (
      <Box flexDirection="row" gap={1} flexWrap="wrap">
        {pestanas.map(t => (
          <Button
            key={`t-${t}`}
            variant={t === activa ? 'primary' : 'secondary'}
            onPress={() => elegir($, { proyecto: p.id, pestana: t })}
          >
            {NOMBRE[t]}
          </Button>
        ))}
      </Box>
    )
    let contenido
    if (!panel) {
      contenido = d.errores[p.id]
        ? linea(d.errores[p.id] ?? '', 'error')
        : linea('Sin datos todavía: pulsa Refrescar')
    } else {
      contenido = pestana(panel, activa)
    }

    return (
      <Box flexDirection="column" gap={1}>
        {barra}
        {panel && panel.errores.length > 0 ? (
          <Box flexDirection="column">{panel.errores.map(x => linea(x, 'error'))}</Box>
        ) : null}
        {d.errores[p.id] && panel ? linea(d.errores[p.id] ?? '', 'error') : null}
        {contenido}
      </Box>
    )
  }

  function pestana(pn: PanelProyecto, t: Pestana) {
    switch (t) {
      case 'pulso':
        return tabPulso(pn)
      case 'resumen':
        return tabResumen(pn)
      case 'sesiones':
        return tabSesiones(pn)
      case 'contexto':
        return tabContexto(pn)
      case 'pendiente':
        return tabPendiente(pn)
      case 'calidad':
        return tabCalidad(pn)
      case 'costes':
        return tabCostes(pn)
      case 'recursos':
        return tabRecursos(pn)
      case 'buzon':
        return tabBuzon(pn)
    }
  }

  function tabPulso(pn: PanelProyecto) {
    const pu = pn.pulso
    if (!pu) return linea('Este proyecto no tiene fichero de pulso configurado.', undefined, true)
    if (!pu.existe) {
      return (
        <Box flexDirection="column">
          {linea(`Este repositorio no tiene ${pu.fichero} en ${pu.ref || 'la rama principal'}. Últimos commits:`)}
          {pu.log.length === 0 ? linea('(sin commits)', undefined, true) : pu.log.map(l => linea(`- ${l}`, undefined, true))}
        </Box>
      )
    }
    const datosPulso = [
      pu.ref,
      pu.commit.slice(0, 7),
      pu.actualizado ? `actualizado ${pu.actualizado}` : '',
      pu.por ? `por ${pu.por}` : '',
    ].filter(Boolean)

    return (
      <Box flexDirection="column">
        <Text dimColor>{datosPulso.join(' · ')}</Text>
        <Markdown text={pu.texto} />
      </Box>
    )
  }

  function tabResumen(pn: PanelProyecto) {
    const c = pn.cifras
    const activas = pn.sesiones.filas.filter(s => s.estado !== 'Inactiva')

    return (
      <Box flexDirection="column" gap={1}>
        <Box flexDirection="column">
          {linea(`Sesiones activas ${c.sesionesActivas} de ${c.sesionesTotal}`)}
          {linea(
            c.pendientesConfigurados
              ? `Pendientes abiertos ${c.pendientesAbiertos} (${c.pendientesAltos} altos) de ${c.pendientesTotal}`
              : 'Pendientes: sin configurar',
            c.pendientesAltos > 0 ? 'warning' : undefined,
          )}
          {linea(`Worktrees ${c.worktrees} (${c.worktreesIntegrados} integrados) · ${c.worktreesGb.toFixed(1).replace('.', ',')} GB`)}
          {linea(`Tokens de salida ${cifra(c.tokensSalida)} · hoy ${cifra(c.tokensSalidaHoy)}`)}
          {c.desajustes > 0 ? linea(`Desajustes de modelo: ${c.desajustes}`, 'warning') : null}
          {pn.repoCompartidoCon.length > 0 ? linea(`Comparte repositorio con ${pn.repoCompartidoCon.join(', ')}`, undefined, true) : null}
        </Box>
        <Box flexDirection="column">
          {titulo('Qué se está haciendo')}
          {activas.length === 0
            ? linea('Ninguna sesión con actividad en 24 horas', undefined, true)
            : activas.slice(0, maxFilas).map(s => (
                <Box flexDirection="column">
                  {linea(
                    `${s.sesion} · ${s.estado} · ${s.rama || '—'}${s.fase ? ` · ${s.fase}` : ''} · última ${hora(s.ultima_actividad, true)}` +
                      ` · ${s.nivel ?? 'sin nivel'} / ${s.modelo_dominante ?? '—'}`,
                    colorDe(s.estado),
                  )}
                  {s.desajuste ? linea(`  ${textoDesajuste(s.nivel, s.modelo_dominante, s.desajuste)}`, 'warning') : null}
                  {s.avance !== null ? (
                    <Progress label={s.sesion || s.id} value={s.avance} max={100} valueText={`${s.avance} %`} />
                  ) : null}
                </Box>
              ))}
        </Box>
        <Box flexDirection="column">
          {titulo('Prioridades')}
          {pn.prioridades.length === 0
            ? linea('Sin prioridades en coordinación.', undefined, true)
            : pn.prioridades.map(x =>
                linea(
                  `${x.orden ?? '·'}. ${x.prioridad ?? ''} — ${x.estado ?? ''}${x.responsable ? ` (${x.responsable})` : ''}${x.nota ? ` · ${x.nota}` : ''}`,
                  colorDe(x.estado),
                ),
              )}
        </Box>
      </Box>
    )
  }

  function tabSesiones(pn: PanelProyecto) {
    const s = pn.sesiones
    if (s.total === 0) return linea('Ninguna sesión con actividad en 24 horas', undefined, true)
    const cols: Col[] = [
      { ancho: 22 },
      { ancho: 9 },
      { ancho: 18 },
      { ancho: 11 },
      { ancho: 5, derecha: true },
      { ancho: 7, derecha: true },
      { ancho: 5, derecha: true },
      { ancho: 7 },
      { ancho: 5 },
      { ancho: 18 },
    ]
    const filas = s.filas.slice(0, maxFilas)
    const activas = s.filas.filter(x => x.estado !== 'Inactiva')

    return (
      <Box flexDirection="column" gap={1}>
        {tabla(
          ['sesión', 'estado', 'rama', 'última', 'horas', 'tokens', 'fich.', 'modelo', 'nivel', 'desajuste'],
          cols,
          filas.map(x => ({
            valores: [
              x.sesion,
              x.estado,
              x.rama || '—',
              hora(x.ultima_actividad, true),
              x.horas_activas.toFixed(1).replace('.', ','),
              cifra(x.tokens_salida),
              x.ficheros_tocados,
              x.modelo_dominante ?? '—',
              x.nivel ?? '—',
              textoDesajuste(x.nivel, x.modelo_dominante, x.desajuste),
            ],
            tono: x.desajuste ? 'warning' : colorDe(x.estado),
          })),
          mas(s, filas.length),
        )}
        {activas.length > 0 ? (
          <Box flexDirection="column">
            {titulo('Objetivo y modelos')}
            {activas.map(x => (
              <Box flexDirection="column">
                {linea(`${x.sesion}: ${x.objetivo || '(sin objetivo)'}`)}
                {linea(
                  `  ${textoMezcla(x.mezcla) || 'sin datos de modelo'}` +
                    (x.mezclaSub.length > 0 ? ` (subagentes: ${textoMezcla(x.mezclaSub)})` : '') +
                    (Object.keys(x.esfuerzos).length > 0
                      ? ` · esfuerzo ${Object.entries(x.esfuerzos)
                          .sort((a, b) => b[1] - a[1])
                          .map(([k, n]) => `${k} ${n}`)
                          .join(' / ')}`
                      : ''),
                  undefined,
                  true,
                )}
              </Box>
            ))}
          </Box>
        ) : null}
      </Box>
    )
  }

  function tabContexto(pn: PanelProyecto) {
    const cx = pn.contexto

    return (
      <Box flexDirection="column" gap={1}>
        <Box flexDirection="column">
          {titulo('Módulos tocados por varias sesiones')}
          {cx.choques.length === 0
            ? linea('Ningún módulo en dos ramas abiertas a la vez.', undefined, true)
            : cx.choques.map(c => linea(`${c.modulo}: ${c.sesiones.join(', ')}`, 'warning'))}
        </Box>
        <Box flexDirection="column">
          {titulo('Qué toca cada sesión')}
          {cx.porSesion.length === 0
            ? linea('Ninguna sesión con cambios frente a la rama principal.', undefined, true)
            : cx.porSesion.map(s =>
                linea(`${s.sesion}: ${s.modulos.slice(0, 6).map(m => `${m.modulo} (${m.ficheros})`).join(', ')}`),
              )}
        </Box>
        <Box flexDirection="column">
          {titulo('Distribución')}
          {cx.distribucion.length === 0
            ? linea('Sin ficheros versionados.', undefined, true)
            : tabla(
                ['carpeta', 'ficheros'],
                [{ ancho: 30 }, { ancho: 9, derecha: true }],
                cx.distribucion.slice(0, maxFilas).map(x => ({ valores: [x.carpeta, x.ficheros] })),
                cx.distribucion.length > maxFilas ? `… y ${cx.distribucion.length - maxFilas} más` : '',
              )}
        </Box>
      </Box>
    )
  }

  function tabPendiente(pn: PanelProyecto) {
    const pe = pn.pendiente
    const abiertos = pe.abiertos.filas.slice(0, maxFilas)
    const ramas = pe.ramas.filas.slice(0, maxFilas)
    const planes = pe.planes.filas.slice(0, maxFilas)

    return (
      <Box flexDirection="column" gap={1}>
        {pe.configurado ? (
          <Box flexDirection="column" gap={1}>
            {linea(`Cobertura: ${pe.cerrados} cerrados de ${pe.total}`)}
            {linea(pe.porSeveridad.map(x => `${x.severidad} ${x.n}`).join(' · ') || 'Ningún pendiente abierto.')}
            {abiertos.length > 0
              ? tabla(
                  ['id', 'severidad', 'estado', 'título'],
                  [{ ancho: 10 }, { ancho: 9 }, { ancho: 12 }, { ancho: 50 }],
                  abiertos.map(x => ({ valores: [x.id, x.severidad, x.estado, x.titulo], tono: colorDe(x.severidad) })),
                  mas(pe.abiertos, abiertos.length),
                )
              : null}
          </Box>
        ) : (
          linea('Pendientes: sin configurar', undefined, true)
        )}
        <Box flexDirection="column">
          {titulo('Ramas remotas sin integrar')}
          {ramas.length === 0
            ? linea('Ninguna.', undefined, true)
            : tabla(
                ['rama', 'último commit', 'commits'],
                [{ ancho: 34 }, { ancho: 11 }, { ancho: 7, derecha: true }],
                ramas.map(x => ({ valores: [x.rama, hora(x.ultimo_commit, true), x.commits_sin_integrar] })),
                mas(pe.ramas, ramas.length),
              )}
        </Box>
        <Box flexDirection="column">
          {titulo('Planes y diseños')}
          {!pe.planesConfigurados
            ? linea('Sin configurar', undefined, true)
            : planes.length === 0
              ? linea('Ninguno.', undefined, true)
              : tabla(
                  ['documento', 'tipo', 'último cambio'],
                  [{ ancho: 40 }, { ancho: 10 }, { ancho: 11 }],
                  planes.map(x => ({ valores: [x.documento, x.tipo, x.ultimo_cambio.slice(0, 10)] })),
                  mas(pe.planes, planes.length),
                )}
        </Box>
      </Box>
    )
  }

  function tabCalidad(pn: PanelProyecto) {
    const ca = pn.calidad
    const eventos = ca.eventos.filas.slice(0, maxFilas)

    return (
      <Box flexDirection="column" gap={1}>
        <Box flexDirection="column">
          {titulo('Tests definidos')}
          {!ca.testsConfigurados
            ? linea('Sin configurar', undefined, true)
            : ca.tests.length === 0
              ? linea('Ningún test encontrado.', undefined, true)
              : tabla(
                  ['tipo', 'módulo', 'tests'],
                  [{ ancho: 12 }, { ancho: 30 }, { ancho: 6, derecha: true }],
                  ca.tests.slice(0, maxFilas).map(x => ({ valores: [x.tipo, x.modulo, x.tests] })),
                  ca.tests.length > maxFilas ? `… y ${ca.tests.length - maxFilas} más` : '',
                )}
        </Box>
        <Box flexDirection="column">
          {titulo('Últimos resultados')}
          {ca.kpis.length === 0
            ? linea('Ninguna sesión ha informado resultados.', undefined, true)
            : ca.kpis.map(k => {
                const verde = k.valor !== null && k.valor !== undefined && k.valor === k.total

                return linea(
                  `${verde ? 'bien' : 'mal'} · ${k.indicador ?? ''}: ${k.valor ?? '—'}${k.total !== null && k.total !== undefined ? ` de ${k.total}` : ''}` +
                    ` · ${k.sesion ?? ''} · ${hora(k.fecha, true)}`,
                  verde ? 'success' : 'error',
                )
              })}
        </Box>
        <Box flexDirection="column">
          {titulo('Errores y soluciones')}
          {eventos.length === 0
            ? linea('Ningún evento.', undefined, true)
            : tabla(
                ['fecha', 'tipo', 'estado', 'descripción'],
                [{ ancho: 11 }, { ancho: 9 }, { ancho: 10 }, { ancho: 60 }],
                eventos.map(x => ({
                  valores: [hora(x.fecha, true), x.tipo ?? '', x.estado ?? '', `${x.descripcion ?? ''}${x.solucion ? ` → ${x.solucion}` : ''}`],
                  tono: colorDe(x.estado),
                })),
                mas(ca.eventos, eventos.length),
              )}
        </Box>
        <Box flexDirection="column">
          {titulo('Correcciones recientes en la rama principal')}
          {ca.soluciones.length === 0
            ? linea('Ninguna.', undefined, true)
            : ca.soluciones.slice(0, maxFilas).map(x => linea(`${x.fecha} · ${x.commit.slice(0, 7)} · ${x.modulo} · ${x.asunto}`))}
        </Box>
      </Box>
    )
  }

  function tabCostes(pn: PanelProyecto) {
    const co = pn.costes
    const maxDia = Math.max(1, ...co.porDia.map(x => x.tokens))
    const maxFam = Math.max(1, ...co.porFamilia.map(x => x.tokens))

    return (
      <Box flexDirection="column" gap={1}>
        <Box flexDirection="column">
          {titulo('Tokens de salida por día')}
          {co.porDia.length === 0
            ? linea('Sin consumo registrado.', undefined, true)
            : co.porDia.map(x => <Progress label={x.dia || 'sin día'} value={x.tokens} max={maxDia} valueText={cifra(x.tokens)} />)}
        </Box>
        <Box flexDirection="column">
          {titulo('Por familia de modelo')}
          {co.porFamilia.length === 0
            ? linea('Sin consumo registrado.', undefined, true)
            : co.porFamilia.map(x => (
                <Progress label={x.familia || 'otro'} value={x.tokens} max={maxFam} valueText={cifra(x.tokens)} />
              ))}
        </Box>
        <Box flexDirection="column">
          {titulo('Sesiones que más gastan')}
          {co.topSesiones.length === 0
            ? linea('Ninguna.', undefined, true)
            : co.topSesiones.slice(0, 10).map(x => linea(`${celda(cifra(x.tokens), 8, true)}  ${x.sesion}`))}
        </Box>
      </Box>
    )
  }

  function tabRecursos(pn: PanelProyecto) {
    const wt = pn.recursos.worktrees
    const filas = wt.filas.slice(0, maxFilas)

    return (
      <Box flexDirection="column" gap={1}>
        <Box flexDirection="column">
          {titulo('Máquina')}
          {(resumen?.recursos ?? []).length === 0
            ? linea('Sin datos de la máquina.', undefined, true)
            : (resumen?.recursos ?? []).map(x =>
                linea(`${x.recurso}: ${cifra(x.valor)} ${x.unidad}${x.total !== null ? ` de ${cifra(x.total)}` : ''}`),
              )}
        </Box>
        <Box flexDirection="column">
          {titulo('Worktrees')}
          {filas.length === 0
            ? linea('Ninguno.', undefined, true)
            : tabla(
                ['worktree', 'rama', 'MB', 'sin integrar', 'cambios', 'estado'],
                [{ ancho: 24 }, { ancho: 22 }, { ancho: 7, derecha: true }, { ancho: 12, derecha: true }, { ancho: 8, derecha: true }, { ancho: 14 }],
                filas.map(x => ({
                  valores: [
                    x.worktree,
                    x.rama || '—',
                    Math.round(x.mb),
                    x.commits_sin_integrar,
                    x.cambios_sin_commit ?? '?',
                    x.tipo === 'principal' ? 'principal' : x.integrada ? 'integrada: borrable' : 'sin integrar',
                  ],
                  tono: x.tipo !== 'principal' && x.integrada ? 'success' : undefined,
                })),
                mas(wt, filas.length),
              )}
        </Box>
      </Box>
    )
  }

  function tabBuzon(pn: PanelProyecto) {
    const b = pn.buzon
    const activas = b.sugerencias.filter(s => (s.estado ?? '').toLowerCase() !== 'descartada')

    return (
      <Box flexDirection="column" gap={1}>
        <Box flexDirection="column">
          {titulo('Sugerencias')}
          {activas.length === 0
            ? linea('Ninguna sugerencia activa.', undefined, true)
            : activas.map(s => linea(`${s.estado ?? 'Propuesta'} · ${s.sugerencia ?? ''}${s.motivo ? ` (${s.motivo})` : ''}`, colorDe(s.estado)))}
        </Box>
        <Box flexDirection="column">
          {titulo('Últimos informes')}
          {b.ultimos.length === 0
            ? linea('Ningún informe recibido.', undefined, true)
            : b.ultimos.slice(0, maxFilas).map(x => linea(`${hora(x.fecha, true)} · ${x.sesion} · ${x.tipo} · ${x.texto}`))}
        </Box>
        <Box flexDirection="column">
          {titulo('Rechazados')}
          {b.rechazados === 0
            ? linea('Ninguno.', undefined, true)
            : [linea(`${b.rechazados} informes rechazados`, 'warning'), ...b.rechazadosUltimos.map(x => linea(`  ${x}`, undefined, true))]}
        </Box>
        {linea(
          'Las sesiones informan con la herramienta mcp__pulso__informar o, sin ella, con «pulso.py informe» (JSON por la entrada estándar).',
          undefined,
          true,
        )}
      </Box>
    )
  }
}
