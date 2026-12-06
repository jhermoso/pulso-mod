import { atom, read, update } from 'claude-code'
import type { EngineInterface, PromptComposeInput, PromptComposeResult } from 'claude-code'

import type { ConfigLeida, Novedad, Orquestadoras, PanelProyecto, Resumen, Vista } from '../types'
import {
  citar,
  DIAG_INICIAL,
  ENTORNO_INICIAL,
  esErrorDeAnfitrion,
  esGuardiana,
  esOrquestadora,
  hora,
  LIMITES_INICIALES,
  NOVEDADES_INICIALES,
  ordenVigilar,
  PESTANAS,
  RECOGIDA_INICIAL,
  recogiendo,
  seccionNovedades,
  TIEMPO_RECOGER_MS,
  textoNovedades,
  unir,
  vacio,
  VISTA_INICIAL,
} from './datos'

export const PANE = 'pulso'
export const TITULO = 'Pulso'

// Átomos (ver datos.ts): la referencia va literal en cada fichero que los usa.
const datos = atom({ plugin: 'pulso', key: 'datos' } as const, vacio(), { shape: 'datos-2' })
const vista = atom({ plugin: 'pulso', key: 'vista' } as const, VISTA_INICIAL, { shape: 'vista-2' })
const recogida = atom({ plugin: 'pulso', key: 'recogida' } as const, RECOGIDA_INICIAL, { shape: 'recogida-2' })
const entorno = atom({ plugin: 'pulso', key: 'entorno' } as const, ENTORNO_INICIAL, { shape: 'entorno-1' })
const limites = atom({ plugin: 'pulso', key: 'limites' } as const, LIMITES_INICIALES, { shape: 'limites-2' })
const novedades = atom({ plugin: 'pulso', key: 'novedades' } as const, NOVEDADES_INICIALES as Novedad[], { shape: 'novedades-1' })
const diagCompose = atom({ plugin: 'pulso', key: 'diagCompose' } as const, DIAG_INICIAL, { shape: 'diag-compose-1' })

/**
 * Estado de esta carga del módulo: las opciones, la carpeta resuelta y la guarda
 * del temporizador. Entre recargas, la guarda es el bloqueo del harness.
 */
export type Estado = {
  python: string
  intervalo: number
  carpetaOpcion: string
  carpeta: string
  armado: boolean
  /** El arranque de la sesión: `prompt.compose` lo espera antes de decidir. */
  listo: Promise<void>
  /** ¿Es la orquestadora de la guarda? Se evalúa al empezar y en `refrescar`, no en el temporizador. */
  guardiana: boolean
  /** La última configuración leída al evaluar. */
  cfg?: ConfigLeida
}

const rutaHarness = (raiz: string) => unir(raiz, 'harness', 'pulso.py')
const mensaje = (x: unknown) => (x instanceof Error ? x.message : String(x))

export async function resolverCarpeta($: EngineInterface, est: Estado): Promise<string> {
  if (est.carpetaOpcion !== '') return est.carpetaOpcion
  try {
    const v = await $.env.get('PULSO_DATOS')
    if (v) return v
  } catch {
    // sin variable
  }
  try {
    return (await $.process.hookEnv()).CLAUDE_PLUGIN_DATA ?? ''
  } catch {
    return ''
  }
}

export async function asegurarCarpeta($: EngineInterface, est: Estado): Promise<string> {
  if (est.carpeta === '') est.carpeta = await resolverCarpeta($, est)

  return est.carpeta
}

async function leerJson<T>($: EngineInterface, ruta: string): Promise<T | null> {
  try {
    return JSON.parse(await $.fs.read(ruta)) as T
  } catch {
    return null
  }
}

/** Texto del fichero si su fecha de modificación cambió desde la última lectura; si no, null. */
async function leerSiCambia(
  $: EngineInterface,
  mtimes: Record<string, number>,
  clave: string,
  ruta: string,
): Promise<string | null> {
  try {
    const st = await $.fs.stat(ruta)
    if (mtimes[clave] === st.mtimeMs) return null
    const texto = await $.fs.read(ruta)
    mtimes[clave] = st.mtimeMs

    return texto
  } catch {
    return null
  }
}

/** Relee del disco sólo los ficheros cuya fecha de modificación ha cambiado. */
export async function releer($: EngineInterface, est: Estado) {
  const c = est.carpeta
  if (c === '') return
  const antes = await read($, datos)
  const ent = await read($, entorno)
  const mtimes = { ...antes.mtimes }
  const errores = { ...antes.errores }
  const paneles = { ...antes.paneles }
  let resumen = antes.resumen
  const r = await leerSiCambia($, mtimes, 'resumen', unir(c, 'resumen.json'))
  if (r !== null) {
    try {
      resumen = JSON.parse(r) as Resumen
      delete errores.resumen
      const ns = Array.isArray(resumen.novedades) ? resumen.novedades : []
      await update($, novedades, () => ns)
    } catch {
      errores.resumen = 'No se pudo leer resumen.json'
    }
  }
  const ids = new Set([...ent.proyectos.map(p => p.id), ...(resumen?.proyectos ?? []).map(p => p.id)])
  for (const id of ids) {
    const t = await leerSiCambia($, mtimes, `panel:${id}`, unir(c, 'proyectos', id, 'panel.json'))
    if (t === null) continue
    try {
      paneles[id] = JSON.parse(t) as PanelProyecto
      delete errores[id]
    } catch {
      errores[id] = `No se pudo leer panel.json de ${id}`
    }
  }
  const ahora = new Date(await $.clock.now()).toISOString()
  await update($, datos, () => ({ resumen, paneles, mtimes, leidoEn: ahora, errores }))
}

/** Lanza `pulso.py recoger`; sin procesos en el anfitrión, sólo relee lo que escriba `vigilar`. */
export async function recoger($: EngineInterface, est: Estado) {
  const carpeta = est.carpeta
  if (carpeta === '') return
  const r = await read($, recogida)
  const inicio = await $.clock.now()
  if (recogiendo(r, inicio)) return
  if (r.sinProcesos) {
    await releer($, est)

    return
  }
  await update($, recogida, x => ({ ...x, enCurso: true, desde: inicio }))
  let error = ''
  let sinProcesos = false
  try {
    // Tiempo máximo fijo: atarlo al intervalo cortaría una recogida en frío larga.
    const res = await $.process.run([est.python, rutaHarness($.plugin.root), 'recoger', '--datos', carpeta], {
      timeoutMs: TIEMPO_RECOGER_MS,
    })
    if (res.exitCode !== 0) error = (res.stderr || res.stdout).trim().slice(0, 300) || `salió con ${res.exitCode}`
  } catch (x) {
    if (esErrorDeAnfitrion(mensaje(x))) sinProcesos = true
    else error = mensaje(x).slice(0, 300)
  }
  const fin = new Date(await $.clock.now()).toISOString()
  await update($, recogida, x => ({ ...x, enCurso: false, desde: 0, ultimaFin: fin, ultimoError: error, sinProcesos }))
  await releer($, est)
}

export async function tick($: EngineInterface, est: Estado) {
  const r = await read($, recogida)
  if (recogiendo(r, await $.clock.now())) return
  await recoger($, est)
}

export function armar($: EngineInterface, est: Estado) {
  if (est.armado || est.intervalo <= 0) return
  est.armado = true
  $.clock.every(est.intervalo * 1000, () => {
    void tick($, est)
  })
}

/** Lee la configuración y decide si esta sesión es orquestadora; deja el resultado en `entorno`. */
export async function evaluar($: EngineInterface, est: Estado, cwd: string): Promise<boolean> {
  est.carpeta = await resolverCarpeta($, est)
  const c = est.carpeta
  if (c === '') {
    await update($, entorno, x => ({ ...x, falta: 'Falta configurar carpetaDatos', orquestadora: false }))

    return false
  }
  const cfg = await leerJson<ConfigLeida>($, unir(c, 'config.json'))
  const orq = await leerJson<Orquestadoras>($, unir(c, 'orquestadoras.json'))
  let id = ''
  try {
    id = await $.session.id()
  } catch {
    // sin id
  }
  const es = esOrquestadora(cwd, id, cfg, orq)
  est.guardiana = esGuardiana(cwd, id, cfg, orq)
  est.cfg = cfg ?? undefined
  await update($, entorno, () => ({
    carpetaDatos: c,
    orquestadora: es,
    falta: cfg === null ? `No hay config.json en ${c}` : '',
    ordenVigilar: ordenVigilar(est.python, $.plugin.root, c, est.intervalo),
    proyectos: (cfg?.proyectos ?? []).map(p => ({ id: p.id, nombre: p.nombre, pulso: Boolean(p.pulso) })),
  }))

  return es
}

/** Arranque de la sesión: vista guardada y, en una orquestadora, panel, primera recogida y reloj. */
export async function iniciar($: EngineInterface, est: Estado, cwd: string) {
  try {
    const guardada = (await $.store.get('vista')) as Vista | undefined
    if (guardada && typeof guardada.proyecto === 'string' && PESTANAS.includes(guardada.pestana)) {
      await update($, vista, () => guardada)
    }
  } catch {
    // sin almacén: vista por defecto
  }
  if (!(await evaluar($, est, cwd))) return
  void $.ui.open({ id: PANE, title: TITULO })
  await releer($, est)
  void recoger($, est)
  armar($, est)
}

/**
 * Recoge y después evalúa: en una orquestadora nueva, la recogida liga su id y basta un solo
 * `/pulso refrescar` para abrir el panel y armar el reloj. Limpia `sinProcesos` (un fallo
 * transitorio no deja el mod sin recoger para siempre).
 */
export async function refrescar($: EngineInterface, est: Estado): Promise<string> {
  await asegurarCarpeta($, est)
  await update($, recogida, x => ({ ...x, sinProcesos: false }))
  const antes = (await read($, entorno)).orquestadora
  await recoger($, est)
  const es = await evaluar($, est, await $.session.cwd())
  if (es) {
    armar($, est)
    if (!antes) void $.ui.open({ id: PANE, title: TITULO })
  }
  const r = await read($, recogida)
  const d = await read($, datos)
  const ent = await read($, entorno)
  if (ent.falta) return ent.falta
  if (r.sinProcesos) return `Este anfitrión no deja lanzar procesos: deja corriendo ${ent.ordenVigilar}`
  const medido = d.resumen?.medido ? `Medido a las ${hora(d.resumen.medido)}.` : 'Sin datos todavía.'
  const errores = (d.resumen?.proyectos ?? []).filter(p => p.error).map(p => `${p.nombre}: ${p.error}`)
  const nuevas = textoNovedades(await read($, novedades))
  const guarda = nuevas
    ? [`Modelo o versión nueva: ${nuevas} — toca investigación de capacidades (/pulso visto cuando esté lanzada).`]
    : []

  return [r.ultimoError ? `No se pudo recoger: ${r.ultimoError}` : medido, ...errores, ...guarda].join('\n')
}

/** Las dos líneas del mod en `/pulso validar`: el diagnóstico de `prompt.compose` y la guarda. */
async function lineasDelMod($: EngineInterface, est: Estado): Promise<string> {
  const dg = await read($, diagCompose)
  const ultimas = dg.ultimas
    .map(u => `${u.modelo}/${u.herramientas}${u.rasgos.length > 0 ? `/${u.rasgos.join(',')}` : ''}`)
    .join(' · ')
  const guarda = !est.cfg?.guarda
    ? 'guarda: sin configurar'
    : est.guardiana
      ? 'guarda: esta sesión es la guardiana'
      : 'guarda: no es la guardiana'

  return `prompt.compose: ${dg.total} llamadas${ultimas ? `; últimas: ${ultimas}` : ''}\n${guarda}`
}

async function validarHarness($: EngineInterface, est: Estado, c: string): Promise<string> {
  try {
    const r = await $.process.run([est.python, rutaHarness($.plugin.root), 'validar', '--datos', c], { timeoutMs: 30_000 })
    if (r.exitCode === 9009) return `«${est.python}» no ejecuta Python (en Windows, python3 puede ser un alias de la tienda).`

    return `${r.stdout}${r.stderr}`.trim() || `pulso.py validar salió con ${r.exitCode}`
  } catch (x) {
    if (esErrorDeAnfitrion(mensaje(x))) return 'Este anfitrión no deja lanzar procesos: ejecuta pulso.py validar en una terminal.'

    return `No se pudo ejecutar «${est.python}»: ${mensaje(x)}`
  }
}

export async function validar($: EngineInterface, est: Estado): Promise<string> {
  const c = await asegurarCarpeta($, est)
  if (c === '') return 'Falta configurar carpetaDatos.'

  return `${await validarHarness($, est, c)}\n${await lineasDelMod($, est)}`
}

/**
 * `pulso.py visto`: pasa las novedades de la guarda a conocidos.json. Lo usan `/pulso visto` y la
 * herramienta `visto` (sólo en la guardiana): devuelve si fue bien y el texto para quien llamó.
 */
export async function visto($: EngineInterface, est: Estado): Promise<{ ok: boolean; texto: string }> {
  const c = await asegurarCarpeta($, est)
  if (c === '') return { ok: false, texto: 'Falta configurar carpetaDatos.' }
  const orden = [est.python, rutaHarness($.plugin.root), 'visto', '--datos', c]
  const sinProcesos = { ok: false, texto: `Este anfitrión no deja lanzar procesos: ejecuta ${orden.map(citar).join(' ')} en una terminal.` }
  try {
    const r = await $.process.run(orden, { timeoutMs: 90_000 })
    if (r.exitCode !== 0) return { ok: false, texto: (r.stderr || r.stdout).trim() || `pulso.py visto salió con ${r.exitCode}` }
    await releer($, est)

    return { ok: true, texto: r.stdout.trim() }
  } catch (x) {
    if (esErrorDeAnfitrion(mensaje(x))) return sinProcesos

    return { ok: false, texto: `No se pudo ejecutar «${est.python}»: ${mensaje(x)}` }
  }
}

/**
 * `prompt.compose`: añade la sección de la guarda al final, sólo en la orquestadora designada, con
 * novedades válidas sin ver, nunca con `bare` ni `teammate`, y si `enPrompt` no la apaga. Anota
 * cada llamada en el diagnóstico antes de filtrar. Ante cualquier fallo, deja el prompt como venía.
 */
export async function seccion(
  $: EngineInterface,
  est: Estado,
  e: PromptComposeInput,
  r: PromptComposeResult,
): Promise<PromptComposeResult> {
  try {
    const rasgos = [...(e.traits ?? [])]
    await update($, diagCompose, x => ({
      total: x.total + 1,
      ultimas: [...x.ultimas, { modelo: String(e.model ?? ''), herramientas: (e.tools ?? []).length, rasgos }].slice(-10),
    }))
    if (rasgos.includes('bare') || rasgos.includes('teammate')) return r
    await est.listo
    const g = est.cfg?.guarda
    if (!est.guardiana || !g || g.enPrompt === false) return r
    const s = seccionNovedades(await read($, novedades), g)

    return s ? { sections: [...r.sections, s] } : r
  } catch {
    return r
  }
}

export async function abrir($: EngineInterface, est: Estado): Promise<string> {
  await $.ui.open({ id: PANE, title: TITULO })
  await asegurarCarpeta($, est)
  await releer($, est)
  const ent = await read($, entorno)

  return ent.falta ? `Panel abierto. ${ent.falta}.` : 'Panel abierto.'
}

export async function informar(
  $: EngineInterface,
  est: Estado,
  entrada: Record<string, unknown>,
  agenteId?: string,
): Promise<{ result: string } | { deny: string }> {
  const c = await asegurarCarpeta($, est)
  if (c === '') return { deny: 'El panel no tiene carpeta de datos: falta configurar carpetaDatos.' }
  const orden = [est.python, rutaHarness($.plugin.root), 'informe', '--datos', c, '--cwd', await $.session.cwd()]
  let id = ''
  try {
    id = await $.session.id()
  } catch {
    // sin id: el informe no da pista de proyecto
  }
  if (id) orden.push('--sesion-id', id)
  if (agenteId) orden.push('--agente-id', agenteId)
  try {
    const r = await $.process.run(orden, { stdin: JSON.stringify(entrada), timeoutMs: 30_000 })
    if (r.exitCode !== 0) return { deny: (r.stderr || r.stdout).trim() || `pulso.py informe salió con ${r.exitCode}` }

    return { result: `Informe ${r.stdout.trim()} registrado.` }
  } catch (x) {
    if (esErrorDeAnfitrion(mensaje(x))) {
      return {
        deny: `Este anfitrión no deja lanzar procesos. Informa desde el shell: ${orden.slice(0, 5).join(' ')} (JSON por la entrada estándar).`,
      }
    }

    return { deny: `No se pudo registrar el informe: ${mensaje(x)}` }
  }
}


/** Límites del plan que trae `session.measure`: ventanas `{ kind, percentUsed, resetsAt? }`. */
export async function medir(
  $: EngineInterface,
  ventanas: readonly { kind: string; percentUsed: number; resetsAt?: string }[],
) {
  const v = (k: string) => ventanas.find(r => r.kind === k)
  await update($, limites, () => ({
    cincoHoras: v('five_hour')?.percentUsed ?? null,
    sieteDias: v('seven_day')?.percentUsed ?? null,
    reinicioCincoHoras: v('five_hour')?.resetsAt ?? '',
    reinicioSieteDias: v('seven_day')?.resetsAt ?? '',
  }))
}
