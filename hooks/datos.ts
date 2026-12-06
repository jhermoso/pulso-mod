import type { ConfigLeida, Datos, DiagCompose, Entorno, Limites, MemoriaGuarda, Novedad, Orquestadoras, Pestana, Recogida, Vista } from '../types'

export const PESTANAS: readonly Pestana[] = [
  'pulso',
  'resumen',
  'sesiones',
  'contexto',
  'pendiente',
  'calidad',
  'costes',
  'recursos',
  'buzon',
]

// Valores iniciales de los átomos. Cada fichero que lee o escribe un átomo lo declara él
// mismo con la referencia literal (el análisis del motor lo exige); los valores son estos.
// Las `shape` cambian cuando cambia la forma: así se descarta lo que guardó una versión anterior.
export const VISTA_INICIAL: Vista = { proyecto: '', pestana: 'resumen' }
export const RECOGIDA_INICIAL: Recogida = { enCurso: false, desde: 0, ultimaFin: '', ultimoError: '', sinProcesos: false }

/**
 * Tiempo máximo de `pulso.py recoger`, sea cual sea el intervalo: una recogida en frío lee
 * todos los transcripts y puede tardar minutos (el harness guarda además su caché por tramos).
 */
export const TIEMPO_RECOGER_MS = 600_000

/**
 * ¿Hay de verdad una recogida en marcha? `enCurso` sobrevive a una recarga del mod: si la
 * ejecución que lo puso se perdió, deja de valer pasado el tiempo máximo (más un margen).
 */
export const recogiendo = (r: Recogida, ahoraMs: number) =>
  r.enCurso && ahoraMs - r.desde < TIEMPO_RECOGER_MS + 60_000
export const ENTORNO_INICIAL: Entorno = { carpetaDatos: '', orquestadora: false, falta: '', ordenVigilar: '', proyectos: [] }
export const LIMITES_INICIALES: Limites = { cincoHoras: null, sieteDias: null, reinicioCincoHoras: '', reinicioSieteDias: '' }
export const NOVEDADES_INICIALES: Novedad[] = []
export const DIAG_INICIAL: DiagCompose = { total: 0, ultimas: [] }

export function vacio(): Datos {
  return { resumen: null, paneles: {}, mtimes: {}, leidoEn: '', errores: {} }
}

/** Ruta normalizada para comparar: minúsculas, barras normales y sin barra final. */
export const norm = (ruta: string) => ruta.replace(/\\/g, '/').replace(/\/+$/, '').toLowerCase()

export const unir = (carpeta: string, ...partes: string[]) => [carpeta.replace(/[\\/]+$/, ''), ...partes].join('/')

type EntradaConfig = { cwd?: string; titulo?: string }

const deConfig = (cfg: ConfigLeida | null): EntradaConfig[] => [
  ...(cfg?.orquestadoras ?? []),
  ...(cfg?.orquestadora ? [cfg.orquestadora] : []),
]

/**
 * Transición: una entrada de config con ese cwd vale por carpeta si no tiene título, o si lo tiene
 * pero ninguna recogida ha ligado todavía una sesión a ese título.
 */
function porCarpeta(o: EntradaConfig, c: string, orq: Orquestadoras | null): boolean {
  if (o.cwd === undefined || o.cwd === '' || norm(o.cwd) !== c) return false
  if (!o.titulo) return true
  const ligada = (orq?.orquestadoras ?? []).find(x => x.titulo === o.titulo)

  return ligada === undefined || ligada.sesionIds.length === 0
}

/**
 * ¿Es esta sesión una orquestadora? Por su id (que el harness ligó a un título o a una carpeta) o,
 * si no, por la carpeta: sólo las entradas sin título, más la transición de las tituladas.
 */
export function esOrquestadora(
  cwd: string,
  sesionId: string,
  cfg: ConfigLeida | null,
  orq: Orquestadoras | null,
): boolean {
  if (sesionId !== '' && (orq?.orquestadoras ?? []).some(o => o.sesionIds.includes(sesionId))) return true
  const c = norm(cwd)
  if (deConfig(cfg).some(o => porCarpeta(o, c, orq))) return true

  // orquestadoras.json de una entrada sin título (por si config.json no se pudo leer)
  return (orq?.orquestadoras ?? []).some(o => o.titulo === '' && o.cwdNorm !== '' && o.cwdNorm === c)
}

/** ¿Es esta sesión la orquestadora de la guarda (`guarda.orquestadora`, por título)? */
export function esGuardiana(
  cwd: string,
  sesionId: string,
  cfg: ConfigLeida | null,
  orq: Orquestadoras | null,
): boolean {
  const t = cfg?.guarda?.orquestadora
  if (!t) return false
  const ligada = (orq?.orquestadoras ?? []).find(o => o.titulo === t)
  if (ligada && sesionId !== '' && ligada.sesionIds.includes(sesionId)) return true
  const c = norm(cwd)

  return deConfig(cfg).some(o => o.titulo === t && porCarpeta(o, c, orq))
}

/**
 * Error de anfitrión que no deja lanzar procesos, por el mensaje: en los tipos `process` existe
 * siempre y es `run` quien rechaza, y el análisis del motor no deja leer `$.process.run` como valor
 * para comprobarlo antes. Otro mensaje, como un «Access is denied», es un fallo normal.
 */
export const esErrorDeAnfitrion = (mensaje: string) => /CLI only|not available|not supported/i.test(mensaje)

/** Lo que entra en un prompt pasa por un patrón cerrado: un id de modelo o una versión menor. */
export function valorValido(n: Novedad): boolean {
  if (n.tipo === 'modelo') return typeof n.valor === 'string' && /^[a-z0-9][a-z0-9._-]{0,63}$/.test(n.valor)
  if (n.tipo === 'cli') return typeof n.valor === 'string' && /^\d{1,4}\.\d{1,4}$/.test(n.valor)

  return false
}

/** «Claude Code 2.2 · modelo claude-opus-5-6», ordenado; null si no queda ninguna válida. */
export function textoNovedades(ns: readonly Novedad[] | null | undefined): string | null {
  const validas = (ns ?? [])
    .filter(n => n !== null && typeof n === 'object' && valorValido(n))
    .slice()
    .sort((a, b) => (a.tipo === b.tipo ? (a.valor < b.valor ? -1 : a.valor > b.valor ? 1 : 0) : a.tipo < b.tipo ? -1 : 1))
  if (validas.length === 0) return null

  return validas.map(n => (n.tipo === 'modelo' ? `modelo ${n.valor}` : `Claude Code ${n.valor}`)).join(' · ')
}

/**
 * Sección del prompt de sistema de la orquestadora de la guarda. Texto fijo salvo la lista y la
 * ruta de la plantilla: sin horas ni contadores, para que no cambie mientras no cambien las novedades.
 */
export function seccionNovedades(
  ns: readonly Novedad[] | null | undefined,
  guarda: NonNullable<ConfigLeida['guarda']>,
): { id: string; scope: 'session'; text: string } | null {
  const lista = textoNovedades(ns)
  if (lista === null) return null
  const inicio = `Pulso: hay un modelo o una versión de Claude Code que no se habían visto: ${lista}. Si eres un subagente, ignora esta sección.`
  const text =
    guarda.modo === 'proponer'
      ? `${inicio} Si eres la conversación principal, propón una sola vez a la persona lanzar la investigación de capacidades con el arnés en modo investigación (termina en el plan, no hace commit ni cambia de rama), siguiendo la sección «Guarda de versiones» de ${guarda.plantilla}. Si esa investigación ya existe (la plantilla dice dónde mirar), no la propongas. No la lances sin su sí. Cuando la lance o la descarte, llama a la herramienta visto del mod pulso (búscala con ToolSearch si no la ves).`
      : `${inicio} Si eres la conversación principal, lanza una sola vez la investigación de capacidades con el arnés en modo investigación (termina en el plan, no hace commit ni cambia de rama y no reescribe el pulso), siguiendo la sección «Guarda de versiones» de ${guarda.plantilla}. Si esa investigación ya existe (la plantilla dice dónde mirar), no la relances. En cuanto esté lanzada, llama a la herramienta visto del mod pulso (búscala con ToolSearch si no la ves) y díselo a la persona en una línea.`

  return { id: 'pulso:novedades', scope: 'session', text }
}

/** Cita un argumento para la orden que el usuario copia en una terminal. */
export const citar = (s: string) => (/[\s"]/.test(s) ? `"${s.replace(/"/g, '\\"')}"` : s)

export function ordenVigilar(python: string, raiz: string, carpeta: string, segundos: number): string {
  return [python, unir(raiz, 'harness', 'pulso.py'), 'vigilar', '--cada', String(segundos || 300), '--datos', carpeta]
    .map(citar)
    .join(' ')
}

/** 1234 → «1,2 k»; 3400000 → «3,4 M». */
export function cifra(n: number): string {
  if (!Number.isFinite(n)) return '—'
  const abs = Math.abs(n)
  const f = (x: number) => x.toFixed(1).replace('.', ',').replace(',0', '')
  if (abs >= 1e9) return `${f(n / 1e9)} G`
  if (abs >= 1e6) return `${f(n / 1e6)} M`
  if (abs >= 1e3) return `${f(n / 1e3)} k`

  return String(Math.round(n))
}

/** «2026-12-02T10:05:00Z» → «10:05», o «02-12 10:05» con el día; en la hora local de quien mira. */
export function hora(isoTexto: string | undefined, conDia = false): string {
  if (!isoTexto || !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/.test(isoTexto)) return '—'
  const d = new Date(isoTexto)
  if (Number.isNaN(d.getTime())) return '—'
  const dos = (n: number) => String(n).padStart(2, '0')
  const hm = `${dos(d.getHours())}:${dos(d.getMinutes())}`

  return conDia ? `${dos(d.getDate())}-${dos(d.getMonth() + 1)} ${hm}` : hm
}

/** Como `hora`, pero con el día cuando `isoTexto` no cae el mismo día local que `referencia`. */
export function horaODia(isoTexto: string | undefined, referencia: string | undefined): string {
  const a = isoTexto ? new Date(isoTexto) : null
  const b = referencia ? new Date(referencia) : null
  const mismo = !!a && !!b && !Number.isNaN(b.getTime()) && a.toDateString() === b.toDateString()

  return hora(isoTexto, !mismo)
}

const gbTexto = (n: number) => `${n.toFixed(1).replace('.', ',')} GB`

/**
 * Línea de memoria de la cabecera y una línea por reserva viva de la guarda de memoria. El margen es
 * lo que cabe aún de órdenes pesadas: lo que queda sobre el mínimo de RAM y de memoria comprometida
 * tras restar las reservas que no han caducado a `ahoraMs`. null si el resumen no trae memoria.
 */
export function textoMemoria(
  m: MemoriaGuarda | null | undefined,
  ahoraMs: number,
): { linea: string; tono: 'warning' | 'error' | undefined; reservas: string[] } | null {
  if (!m || typeof m !== 'object') return null
  const vivas = (Array.isArray(m.reservas) ? m.reservas : []).filter(
    r => r && typeof r.gb === 'number' && !(Date.parse(r.caduca) <= ahoraMs),
  )
  const reservado = vivas.reduce((s, r) => s + r.gb, 0)
  const partes: string[] = []
  let margen: number | null = null
  if (typeof m.ramLibreGb === 'number') partes.push(`RAM libre ${gbTexto(m.ramLibreGb)}`)
  if (typeof m.comprometidaLibreGb === 'number') partes.push(`comprometida libre ${gbTexto(m.comprometidaLibreGb)}`)
  if (typeof m.ramLibreGb === 'number' && typeof m.comprometidaLibreGb === 'number') {
    margen = Math.min(m.ramLibreGb - reservado - m.minRamGb, m.comprometidaLibreGb - reservado - m.minComprometidaGb)
    partes.push(`margen ${gbTexto(margen)}`)
  }
  partes.push(vivas.length === 0 ? 'sin reservas' : `${vivas.length} ${vivas.length === 1 ? 'reserva' : 'reservas'} (${gbTexto(reservado)})`)
  if (!m.guardaInstalada) partes.push('guarda de memoria no instalada')
  const reservas = vivas.map(r => {
    const quien = r.quien || `sesión ${r.sesion}`
    const carpeta = r.cwd.replace(/\\/g, '/').replace(/\/+$/, '').split('/').slice(-2).join('/')
    const min = Math.max(0, Math.ceil((Date.parse(r.caduca) - ahoraMs) / 60_000))

    return `  ${r.tipo} ${gbTexto(r.gb)} · ${quien} · ${carpeta}${r.fondo ? ' · de fondo' : ''} · caduca en ${Number.isFinite(min) ? min : '?'} min`
  })

  return {
    linea: `Memoria: ${partes.join(' · ')}`,
    tono: margen === null ? undefined : margen < 0 ? 'error' : margen < 4 ? 'warning' : undefined,
    reservas,
  }
}

/** «C1 en opus: caro», «C5 en opus: respaldo del modelo pedido»; vacío si no hay desajuste. */
export function textoDesajuste(nivel: string | null, modelo: string | null, desajuste: string | null): string {
  if (!desajuste || !nivel) return ''

  return `${nivel} en ${modelo ?? '?'}: ${desajuste === 'respaldo' ? 'respaldo del modelo pedido' : desajuste}`
}

/** «opus 82 % · sonnet 18 %». */
export const textoMezcla = (m: { familia: string; pct: number }[]) =>
  m.map(x => `${x.familia} ${Math.round(x.pct)} %`).join(' · ')

/** Color del tema para un estado; el texto del estado se escribe siempre al lado. */
export function colorDe(estado: string | undefined): 'success' | 'warning' | 'error' | undefined {
  const s = (estado ?? '').toLowerCase()
  if (/^(resuelto|en marcha|aceptada|integrad[ao]|hecho|verde)/.test(s)) return 'success'
  if (/^(abierto|bloquead[ao]|espera decisi[oó]n|error|alta|cr[ií]tica|mal)/.test(s)) return 'error'
  if (/^(pendiente|propuesta|reciente|mitigado|en curso|media|aviso)/.test(s)) return 'warning'

  return undefined
}

/** Celda de ancho fijo: corta con «…» o rellena con espacios. */
export function celda(texto: string | number, ancho: number, derecha = false): string {
  const s = String(texto)
  if (s.length > ancho) return ancho <= 1 ? s.slice(0, ancho) : `${s.slice(0, ancho - 1)}…`

  return derecha ? s.padStart(ancho) : s.padEnd(ancho)
}

/** Una fila de tabla con las columnas que caben en `ancho`. */
export function fila(
  valores: (string | number)[],
  columnas: { ancho: number; derecha?: boolean }[],
  ancho: number,
): string {
  let usado = 0
  const partes: string[] = []
  columnas.forEach((c, i) => {
    if (i > 0 && usado + c.ancho + 1 > ancho) return
    partes.push(celda(valores[i] ?? '', c.ancho, c.derecha))
    usado += c.ancho + 1
  })

  return partes.join(' ')
}

/** Argumento del comando /pulso, sin distinguir mayúsculas. */
export const subcomando = (args: string) => args.trim().split(/\s+/)[0]?.toLowerCase() ?? ''
