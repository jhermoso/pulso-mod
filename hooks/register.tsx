import type { Register } from 'claude-code'

import { subcomando } from './datos'
import { abrir, informar, iniciar, medir, PANE, refrescar, seccion, validar, visto } from './logica'
import type { Estado } from './logica'
import { dibujar } from './panel'

const HERRAMIENTA = 'mcp__pulso__informar'
const HERRAMIENTA_VISTO = 'mcp__pulso__visto'
const NIVELES = ['C1', 'C2', 'C3', 'C4', 'C5']
const EJES = ['alcance', 'ambiguedad', 'riesgo', 'novedad', 'verificacion']
const USO = 'Uso: /pulso (abre el panel) · /pulso refrescar · /pulso validar · /pulso visto · /pulso cerrar'

const ESQUEMA = {
  type: 'object',
  additionalProperties: false,
  required: ['sesion', 'tipo', 'texto'],
  properties: {
    proyecto: { type: 'string', description: 'Id del proyecto; si falta, se deduce de la carpeta de la sesión.' },
    sesion: { type: 'string', description: 'Nombre de esta sesión.' },
    tipo: { type: 'string', enum: ['estado', 'error', 'solucion', 'sugerencia', 'kpi'] },
    texto: { type: 'string', description: 'Qué ha pasado, en una o dos frases.' },
    fase: { type: 'string' },
    avance: { type: 'number', minimum: 0, maximum: 100 },
    modulos: { type: 'array', items: { type: 'string' } },
    solucion: { type: 'string', description: 'En error o solucion: cómo se resolvió, o «pendiente».' },
    ref: { type: 'string', description: 'En solucion: id del informe de error que resuelve.' },
    indicador: { type: 'string' },
    valor: { type: 'number' },
    total: { type: 'number' },
    fecha: { type: 'string', description: 'ISO 8601; si falta, la pone el harness.' },
    complejidad: {
      description: 'Nivel del baremo de complejidad del encargo: C1 a C5, o los cinco ejes de 0 a 2.',
      oneOf: [
        { type: 'string', enum: NIVELES },
        {
          type: 'object',
          additionalProperties: false,
          required: EJES,
          properties: Object.fromEntries(EJES.map(e => [e, { type: 'integer', minimum: 0, maximum: 2 }])),
        },
      ],
    },
  },
} as const

export const register: Register = (on, options) => {
  const est: Estado = {
    python: typeof options.python === 'string' && options.python.trim() !== '' ? options.python.trim() : 'python',
    intervalo: Number.isFinite(Number(options.intervaloSegundos)) ? Number(options.intervaloSegundos) : 300,
    carpetaOpcion: typeof options.carpetaDatos === 'string' ? options.carpetaDatos.trim() : '',
    carpeta: '',
    armado: false,
    listo: Promise.resolve(),
    guardiana: false,
  }

  on('session.start', async ($, e, next) => {
    await $.command.register({
      name: 'pulso',
      description: 'Panel de coordinación: pulso, sesiones, pendientes y costes de cada proyecto',
      argumentHint: '[refrescar|validar|visto|cerrar]',
    })
    await $.tool.register({
      name: 'informar',
      description:
        'Deja un informe breve para el panel de coordinación (estado, error, solución, sugerencia o kpi). ' +
        'Úsalo al empezar o terminar una fase, al encontrar o resolver un error y al pasar pruebas. ' +
        'Sin datos de personas, contraseñas ni cadenas de conexión. Devuelve el id del informe.',
      inputSchema: ESQUEMA,
      isDeferred: false,
    })
    // Guarda de versiones (enmienda de FORMA §5): herramienta diferida, registrada en todas las
    // sesiones al empezar para que la lista de herramientas no cambie a mitad de sesión.
    await $.tool.register({
      name: 'visto',
      description:
        'Marca como vistas las novedades de la guarda de versiones del panel pulso cuando la investigación ' +
        'de capacidades está lanzada o descartada. Solo en la orquestadora de la guarda.',
      inputSchema: { type: 'object', additionalProperties: false, properties: {} },
      isDeferred: true,
    })
    // `prompt.compose` espera a que el arranque decida si esta sesión es la guardiana.
    est.listo = iniciar($, est, e.cwd).catch(() => {})

    return next(e)
  })

  on('session.measure', async ($, e, next) => {
    await medir($, e.rateLimits)

    return next(e)
  })

  on('command.run', { command: 'pulso' }, async ($, e) => {
    const sub = subcomando(e.args)
    if (sub === '') return { text: await abrir($, est) }
    if (sub === 'refrescar') return { text: await refrescar($, est) }
    if (sub === 'validar') return { text: await validar($, est) }
    if (sub === 'visto') return { text: (await visto($, est)).texto }
    if (sub === 'cerrar') {
      await $.ui.close({ id: PANE })

      return { text: 'Panel cerrado.' }
    }

    return { text: USO }
  })

  on('tool.run', { tool: HERRAMIENTA }, async ($, e) => {
    // Sólo los campos del informe: el sobre de la llamada (tool, tool_use_id, agentId…) no va al harness.
    const crudo = e as unknown as Record<string, unknown>
    const entrada = Object.fromEntries(
      Object.keys(ESQUEMA.properties)
        .filter(k => crudo[k] !== undefined)
        .map(k => [k, crudo[k]]),
    )

    return informar($, est, entrada, typeof crudo.agentId === 'string' && crudo.agentId !== '' ? crudo.agentId : undefined)
  }).catch(() => ({ deny: 'No se pudo registrar el informe: el mod falló al procesarlo.' }))

  // Herramienta `visto` (bloque propio: se puede quitar sin tocar lo demás).
  on('tool.run', { tool: HERRAMIENTA_VISTO }, async ($, e) => {
    const agente = (e as unknown as { agentId?: unknown }).agentId
    if (typeof agente === 'string' && agente !== '') return { deny: 'solo la conversación principal' }
    await est.listo
    if (!est.guardiana) return { deny: 'solo la orquestadora de la guarda; la persona puede escribir /pulso visto' }
    const r = await visto($, est)

    return r.ok ? { result: r.texto } : { deny: r.texto }
  }).catch(() => ({ deny: 'No se pudo marcar como visto: el mod falló al procesarlo.' }))

  // Sección de la guarda en el prompt de sistema de la orquestadora designada (enmienda de FORMA §5).
  on('prompt.compose', async ($, e, next) => seccion($, est, e, await next(e)))

  on('ui.render', { component: 'Pane', requestId: 'pulso' }, async ($, e) => dibujar($, e, est))
}
