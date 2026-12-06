import { expect, mock, test } from 'claude-code/testing'
import type { On, PromptComposeResult, PromptComposeTrait } from 'claude-code'
import type { Engine } from 'claude-code/testing'

import type { FilaSesion, Novedad, PanelProyecto, Resumen, ResumenProyecto } from '../types'
import { esGuardiana, esOrquestadora, seccionNovedades, textoMemoria, textoNovedades } from './datos'

// Datos de prueba genéricos: dos proyectos, alfa y beta, en una carpeta /datos.
const OPCIONES = { options: { carpetaDatos: '/datos', intervaloSegundos: 300, python: 'python' } } as const
const SUPERFICIES = ['terminal', 'desktop', 'vscode', 'mobile'] as const
const MEDIDO = '2026-12-02T09:55:00Z'
const INICIO = Date.parse('2026-12-02T10:00:00Z')

const PANE = {
  plugin: 'pulso',
  component: 'Pane',
  requestId: 'pulso',
  props: {
    title: 'Pulso',
    isFocused: false,
    bodyColumns: 120,
    placement: 'dock',
    scroll: { offset: 0, bodyRows: 40 },
    view: {},
  },
} as const

function sesion(id: string, nombre: string, extra: Partial<FilaSesion> = {}): FilaSesion {
  return {
    id,
    sesion: nombre,
    estado: 'En marcha',
    rama: 'tarea/uno',
    objetivo: 'Probar el panel',
    inicio: '2026-12-02T08:00:00Z',
    ultima_actividad: '2026-12-02T09:50:00Z',
    horas_activas: 1.5,
    tokens_salida: 12000,
    respuestas: 30,
    ficheros_tocados: 4,
    transcripts: 1,
    subagentes: 2,
    fase: 'construcción',
    avance: 40,
    modulos: null,
    modelo_dominante: 'sonnet',
    esfuerzos: { high: 10, medium: 2 },
    nivel: 'C3',
    nivel_modelo: 'sonnet',
    desajuste: null,
    mezcla: [{ familia: 'sonnet', pct: 80, tokens: 9600 }, { familia: 'haiku', pct: 20, tokens: 2400 }],
    mezclaSub: [{ familia: 'haiku', pct: 100, tokens: 500 }],
    ...extra,
  }
}

function panel(id: string, nombre: string, pulso: 'si' | 'falta' | 'no', sesiones: FilaSesion[]): PanelProyecto {
  return {
    version: 2,
    id,
    nombre,
    errores: [],
    repoCompartidoCon: [],
    ref: 'origin/main',
    commit: 'abcdef1234567',
    pulso:
      pulso === 'no'
        ? null
        : {
            fichero: 'docs/PULSO.md',
            ref: 'origin/main',
            commit: 'abcdef1234567',
            existe: pulso === 'si',
            texto: pulso === 'si' ? '# Pulso\n\n## En curso\n- Panel nuevo\n\n## Espera a la persona\n- Elegir nombre' : '',
            log: pulso === 'si' ? [] : ['2026-12-01 · primer commit'],
            actualizado: '2026-12-02',
            por: 'cronista',
            enCurso: ['Panel nuevo'],
            siguiente: 'Pruebas',
            espera: ['Elegir nombre'],
          },
    cifras: {
      sesionesActivas: sesiones.length,
      sesionesTotal: sesiones.length,
      pendientesConfigurados: true,
      pendientesAbiertos: 2,
      pendientesAltos: 1,
      pendientesTotal: 5,
      worktrees: 2,
      worktreesIntegrados: 1,
      worktreesGb: 0.4,
      tokensSalida: 12000,
      tokensSalidaHoy: 3000,
      eventosAbiertos: 0,
      desajustes: sesiones.filter(s => s.desajuste).length,
    },
    sesiones: { filas: sesiones, total: sesiones.length },
    costes: {
      porDia: [{ dia: '2026-12-01', tokens: 9000 }, { dia: '2026-12-02', tokens: 3000 }],
      porFamilia: [{ familia: 'sonnet', tokens: 12000 }],
      topSesiones: sesiones.map(s => ({ id: s.id, sesion: s.sesion, tokens: s.tokens_salida })),
    },
    contexto: { choques: [], porSesion: [], distribucion: [{ carpeta: 'src', ficheros: 10 }] },
    pendiente: {
      configurado: true,
      total: 5,
      cerrados: 3,
      porSeveridad: [{ severidad: 'alta', n: 1 }, { severidad: 'media', n: 1 }],
      abiertos: { filas: [{ id: 'P-1', titulo: 'Algo roto', severidad: 'alta', estado: 'Abierto', abierta: true }], total: 1 },
      ramas: { filas: [], total: 0 },
      planesConfigurados: false,
      planes: { filas: [], total: 0 },
    },
    calidad: { testsConfigurados: false, tests: [], kpis: [], eventos: { filas: [], total: 0 }, soluciones: [] },
    recursos: { worktrees: { filas: [], total: 0 } },
    buzon: { sugerencias: [], ultimos: [], rechazados: 0, rechazadosUltimos: [] },
    prioridades: [],
  }
}

function proyectoResumido(p: PanelProyecto): ResumenProyecto {
  return {
    id: p.id,
    nombre: p.nombre,
    medido: MEDIDO,
    error: '',
    repoCompartidoCon: [],
    pulso: p.pulso
      ? {
          fichero: p.pulso.fichero,
          ref: p.pulso.ref,
          existe: p.pulso.existe,
          actualizado: p.pulso.actualizado ?? '',
          enCurso: p.pulso.existe ? 'Panel nuevo' : '',
          enCursoMas: 0,
          siguiente: p.pulso.existe ? 'Pruebas' : '',
          espera: p.pulso.existe ? 1 : 0,
        }
      : null,
    sesionesEnMarcha: p.cifras.sesionesActivas,
    sesionesRecientes: 0,
    pendientesConfigurados: true,
    pendientesAbiertos: 2,
    pendientesAltos: 1,
    worktrees: 2,
    worktreesIntegrados: 1,
    worktreesGb: 0.4,
    tokensSalida: 12000,
    tokensSalidaHoy: 3000,
    eventosAbiertos: 0,
    desajustes: p.cifras.desajustes,
  }
}

function resumen(paneles: PanelProyecto[]): Resumen {
  return {
    version: 2,
    medido: MEDIDO,
    duracionMs: 1200,
    coordinacion: { actualizado: '2026-12-02T08:00:00Z' },
    cabecera: { sesiones24h: 3, pendientesAbiertos: 4, pendientesAltos: 2, teEspera: 1, desajustes: 1, worktreesGb: 0.8 },
    proyectos: paneles.map(proyectoResumido),
    esperaDecision: [],
    alertas: [],
    recursos: [],
    orquestadoras: [
      {
        titulo: 'Coordina',
        cwd: '/trabajo/coordina',
        sesionIds: ['sid-orq'],
        ultimaActividad: MEDIDO,
        tokensSalida: 1000,
        tokensSalidaHoy: 100,
        modeloDominante: 'opus',
      },
    ],
  }
}

type Fichero = { texto: string; mtime: number }
type Mundo = {
  ficheros: Record<string, Fichero>
  ejecuciones: { argv: readonly string[]; stdin?: string; timeoutMs?: number }[]
  lecturas: string[]
  stats: string[]
  abiertos: string[]
  cerrados: number
  almacen: Record<string, unknown>
  registros: { name: string; isDeferred?: unknown }[]
  respuesta: (
    argv: readonly string[],
  ) => { exitCode: number; stdout: string; stderr: string } | 'falla' | 'colgada' | { deny: string }
}

/** Cambia un JSON de la carpeta de datos de prueba (y su fecha de modificación). */
function cambiar(f: Record<string, Fichero>, ruta: string, cambio: (x: Record<string, unknown>) => void, mtime = 1) {
  const x = f[ruta]
  const obj = JSON.parse(x?.texto ?? '{}') as Record<string, unknown>
  cambio(obj)
  f[ruta] = { texto: JSON.stringify(obj), mtime }

  return f
}

const GUARDA = { orquestadora: 'Coordina', plantilla: '/trabajo/FORMA.md' }

/** Carpeta de datos con `guarda` en config.json y `novedades` en resumen.json. */
function conGuarda(guarda: Record<string, unknown> | null, novedades: Novedad[], f = ficheros()) {
  if (guarda) cambiar(f, '/datos/config.json', c => (c.guarda = guarda))
  cambiar(f, '/datos/resumen.json', r => (r.novedades = novedades))

  return f
}

const NUEVAS: Novedad[] = [
  { tipo: 'modelo', valor: 'claude-opus-5-6' },
  { tipo: 'cli', valor: '2.2' },
]

/** Ficheros de una carpeta de datos con dos proyectos; `vacia` deja sólo config.json. */
function ficheros(vacia = false, alfa = panel('alfa', 'Alfa', 'si', [sesion('s1', 'uno')]), beta = panel('beta', 'Beta', 'no', [])) {
  const f: Record<string, Fichero> = {
    '/datos/config.json': {
      texto: JSON.stringify({
        proyectos: [
          { id: 'alfa', nombre: 'Alfa', pulso: 'docs/PULSO.md' },
          { id: 'beta', nombre: 'Beta', ...(beta.pulso ? { pulso: 'docs/PULSO.md' } : {}) },
        ],
        // Una orquestadora sin título (por carpeta) y otra titulada, ya ligada a sid-orq.
        orquestadoras: [{ cwd: '/trabajo/coordina' }, { titulo: 'Coordina' }],
      }),
      mtime: 1,
    },
    '/datos/orquestadoras.json': {
      texto: JSON.stringify({
        version: 1,
        generado: MEDIDO,
        orquestadoras: [
          { titulo: '', cwdNorm: '/trabajo/coordina', sesionIds: [] },
          { titulo: 'Coordina', cwdNorm: '', sesionIds: ['sid-orq'] },
        ],
      }),
      mtime: 1,
    },
  }
  if (!vacia) {
    f['/datos/resumen.json'] = { texto: JSON.stringify(resumen([alfa, beta])), mtime: 1 }
    f['/datos/proyectos/alfa/panel.json'] = { texto: JSON.stringify(alfa), mtime: 1 }
    f['/datos/proyectos/beta/panel.json'] = { texto: JSON.stringify(beta), mtime: 1 }
  }

  return f
}

/** El motor entrega rutas absolutas de la máquina (en Windows, con unidad y barras invertidas): se comparan sin ellas. */
const posix = (ruta: string) => ruta.replace(/\\/g, '/').replace(/^[A-Za-z]:/, '')

/** Responde desde la prueba lo que el motor respondería por debajo del mod. */
function montar(on: On, sesionId: string, cwd: string, f: Record<string, Fichero> = ficheros()) {
  const reloj = mock.clock(on, { now: INICIO })
  mock.env(on, {})
  const m: Mundo = {
    ficheros: f,
    ejecuciones: [],
    lecturas: [],
    stats: [],
    abiertos: [],
    cerrados: 0,
    almacen: {},
    registros: [],
    respuesta: () => ({ exitCode: 0, stdout: '', stderr: '' }),
  }
  on('store.get', (_, e) => ({ value: m.almacen[e.key] }))
  on('store.set', (_, e) => {
    m.almacen[e.key] = e.value

    return { value: undefined }
  })
  on('command.register', () => ({ value: { command: 'pulso' } }))
  on('tool.register', (_, e) => {
    m.registros.push({ name: e.name, isDeferred: e.isDeferred })

    return { value: { tool: `mcp__pulso__${e.name}` } }
  })
  // El motor por debajo del mod: un prompt de una sección compartida.
  on('prompt.compose', () => ({ sections: [{ id: 'intro', text: 'x', scope: 'shared' as const }] }))
  on('ui.open', (_, e) => {
    m.abiertos.push(e.id)

    return { value: { isPlaced: true } }
  })
  on('ui.close', () => {
    m.cerrados++

    return { value: undefined }
  })
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('session.measure', (_, e) => ({ changed: e.changed }))
  on('session.id', () => ({ value: sesionId }))
  on('session.cwd', () => ({ value: cwd }))
  on('process.hookEnv', () => ({ value: {} }))
  on('fs.stat', (_, e) => {
    const ruta = posix(e.path)
    m.stats.push(ruta)
    const x = m.ficheros[ruta]

    return x ? { value: { kind: 'file', size: x.texto.length, mtimeMs: x.mtime, isLink: false } } : { deny: `ENOENT ${ruta}` }
  })
  on('fs.read', (_, e) => {
    const ruta = posix(e.path)
    m.lecturas.push(ruta)
    const x = m.ficheros[ruta]

    return x ? { value: x.texto } : { deny: `ENOENT ${ruta}` }
  })
  on('process.run', (_, e) => {
    m.ejecuciones.push({
      argv: e.argv,
      stdin: e.init?.stdin === undefined ? undefined : String(e.init.stdin),
      timeoutMs: e.init?.timeoutMs,
    })
    const r = m.respuesta(e.argv)
    if (r === 'falla') return { deny: 'process.run is not available on this host' }
    if (typeof r === 'object' && 'deny' in r) return { deny: r.deny }
    // Una ejecución que se pierde (p. ej. por una recarga del mod): nunca responde.
    if (r === 'colgada') return new Promise<never>(() => {})

    return { value: { ...r, isStdoutTruncated: false, isStderrTruncated: false } }
  })

  return { m, reloj }
}

async function empezar($: Engine, cwd: string, reloj: { settle: () => Promise<void> }) {
  await $.session.start({ cwd, surface: 'terminal', isInteractive: true })
  await reloj.settle()
}

const comando = ($: Engine, args: string) =>
  $.command.run({
    command: 'pulso',
    args,
    origin: { kind: 'composer' },
    presentation: { isFullscreen: false, columns: 100 },
  })

const recogidas = (m: Mundo) => m.ejecuciones.filter(x => x.argv.includes('recoger')).length
const vistos = (m: Mundo) => m.ejecuciones.filter(x => x.argv.includes('visto')).length

const componer = ($: Engine, rasgos: PromptComposeTrait[] = []) =>
  $.prompt.compose({
    model: 'claude-opus-5-5',
    promptModel: 'claude-opus-5-5',
    surfaces: ['terminal'],
    tools: ['Bash', 'Read'],
    outputStyle: null,
    traits: rasgos,
  })

const dePulso = (r: PromptComposeResult) => r.sections.filter(x => x.id.startsWith('pulso:'))
const comoTexto = (p: Promise<unknown>) =>
  p.then(
    r => JSON.stringify(r),
    (x: unknown) => String(x),
  )

test('1. cuatro superficies: cabecera, proyectos y filas', OPCIONES, async ($, on) => {
  const { reloj } = montar(on, 'sid-x', '/trabajo/coordina')
  await empezar($, '/trabajo/coordina', reloj)
  for (const surface of SUPERFICIES) {
    const ui = await $.ui.mount({ ...PANE, surface })
    expect((await ui.find({ type: 'Text', text: /3 sesiones con actividad en 24 h/ }))?.text).toContain('1 decisiones te esperan')
    expect(await ui.find({ key: 'p-alfa' })).toBeDefined()
    expect(await ui.find({ key: 'p-beta' })).toBeDefined()
    expect(await ui.find({ type: 'Text', text: /^Alfa\s/ })).toBeDefined()
    expect(await ui.find({ type: 'Text', text: /^Beta\s/ })).toBeDefined()
    await ui.unmount()
  }
})

test('2. cambiar de proyecto y de pestaña guarda la vista', OPCIONES, async ($, on) => {
  const { m, reloj } = montar(on, 'sid-x', '/trabajo/coordina')
  await empezar($, '/trabajo/coordina', reloj)
  const ui = await $.ui.mount({ ...PANE, surface: 'terminal' })
  await ui.press({ key: 'p-alfa' })
  await ui.press({ key: 't-sesiones' })
  expect(await ui.find({ type: 'Text', text: /^uno\s+En marcha/ })).toBeDefined()
  expect(m.almacen.vista).toEqual({ proyecto: 'alfa', pestana: 'sesiones' })
  await ui.press({ key: 'p-beta' })
  expect(await ui.find({ type: 'Text', text: /Ninguna sesión con actividad en 24 horas/ })).toBeDefined()
  expect(await ui.find({ key: 't-pulso' })).toBeUndefined()
  await ui.unmount()
})

test('3. sin datos: invita a refrescar', OPCIONES, async ($, on) => {
  const { reloj } = montar(on, 'sid-x', '/otro', ficheros(true))
  await empezar($, '/otro', reloj)
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect(await ui.find({ type: 'Text', text: /Sin datos todavía: pulsa Refrescar/ })).toBeDefined()
  await ui.unmount()
})

test('4. orquestadora sin título, por carpeta: el reloj recoge y relee sólo lo cambiado', OPCIONES, async ($, on) => {
  const { m, reloj } = montar(on, 'sid-x', '/trabajo/coordina')
  await empezar($, '/trabajo/coordina', reloj)
  expect(m.abiertos).toEqual(['pulso'])
  expect(recogidas(m)).toBe(1)
  const recoger = m.ejecuciones[0]?.argv ?? []
  expect(recoger.slice(-3)).toEqual(['recoger', '--datos', '/datos'])
  const alfa = m.ficheros['/datos/proyectos/alfa/panel.json']
  if (alfa) alfa.mtime = 2
  m.lecturas = []
  await reloj.advance(300_000)
  expect(recogidas(m)).toBe(2)
  expect(m.lecturas).toEqual(['/datos/proyectos/alfa/panel.json'])
})

test('5. negativa: una sesión que no orquesta ni abre ni recoge', OPCIONES, async ($, on) => {
  const { m, reloj } = montar(on, 'sid-x', '/otro')
  await empezar($, '/otro', reloj)
  await reloj.advance(300_000)
  expect(m.ejecuciones.length).toBe(0)
  expect(m.abiertos.length).toBe(0)
})

test('6. orquestadora por id de sesión, con otra carpeta', OPCIONES, async ($, on) => {
  const { m, reloj } = montar(on, 'sid-orq', '/otro')
  await empezar($, '/otro', reloj)
  expect(m.abiertos).toEqual(['pulso'])
  expect(recogidas(m)).toBe(1)
})

test('7. pestaña Pulso: el Markdown, «te espera» y el fichero que falta', OPCIONES, async ($, on) => {
  const f = ficheros(false, panel('alfa', 'Alfa', 'si', [sesion('s1', 'uno')]), panel('beta', 'Beta', 'falta', []))
  const { reloj } = montar(on, 'sid-x', '/trabajo/coordina', f)
  await empezar($, '/trabajo/coordina', reloj)
  const ui = await $.ui.mount({ ...PANE, surface: 'terminal' })
  expect(await ui.find({ type: 'Text', text: /te espera: 1/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /sin docs\/PULSO\.md en origin\/main/ })).toBeDefined()
  await ui.press({ key: 'p-alfa' })
  const md = await ui.find({ type: 'Markdown' })
  expect(String(md?.props.text ?? '')).toContain('## En curso')
  await ui.press({ key: 'p-beta' })
  expect(await ui.find({ type: 'Text', text: /no tiene docs\/PULSO\.md en origin\/main/ })).toBeDefined()
  await ui.unmount()
})

test('8. desajuste: una sesión C1 en opus sale cara', OPCIONES, async ($, on) => {
  const cara = sesion('s2', 'dos', { nivel: 'C1', nivel_modelo: 'haiku', modelo_dominante: 'opus', desajuste: 'caro' })
  const f = ficheros(false, panel('alfa', 'Alfa', 'si', [cara]))
  const { reloj } = montar(on, 'sid-x', '/trabajo/coordina', f)
  await empezar($, '/trabajo/coordina', reloj)
  const ui = await $.ui.mount({ ...PANE, surface: 'terminal' })
  await ui.press({ key: 'p-alfa' })
  await ui.press({ key: 't-sesiones' })
  expect(await ui.find({ type: 'Text', text: /C1 en opus: caro/ })).toBeDefined()
  await ui.unmount()
})

test('9. informar: JSON por stdin, --cwd y el id; con error, el motivo', OPCIONES, async ($, on) => {
  const { m, reloj } = montar(on, 'sid-x', '/repos/alfa')
  await empezar($, '/repos/alfa', reloj)
  m.respuesta = argv => (argv.includes('informe') ? { exitCode: 0, stdout: 'alfa-20261202-ab12\n', stderr: '' } : { exitCode: 0, stdout: '', stderr: '' })
  const bien = await $.tool.run({ tool: 'mcp__pulso__informar', tool_use_id: 't1', sesion: 'uno', tipo: 'estado', texto: 'Empiezo', complejidad: 'C2' })
  expect(JSON.stringify(bien)).toContain('Informe alfa-20261202-ab12 registrado.')
  const ultima = m.ejecuciones[m.ejecuciones.length - 1]
  expect(ultima?.argv.slice(-7)).toEqual(['informe', '--datos', '/datos', '--cwd', '/repos/alfa', '--sesion-id', 'sid-x'])
  expect(JSON.parse(ultima?.stdin ?? '{}')).toEqual({ sesion: 'uno', tipo: 'estado', texto: 'Empiezo', complejidad: 'C2' })

  m.respuesta = () => ({ exitCode: 1, stdout: '', stderr: 'campo desconocido: color' })
  const mal = await $.tool
    .run({ tool: 'mcp__pulso__informar', tool_use_id: 't2', sesion: 'uno', tipo: 'estado', texto: 'x' })
    .then(
      r => JSON.stringify(r),
      (x: unknown) => String(x),
    )
  expect(mal).toContain('campo desconocido: color')
})

test('10. negativa: sin procesos, aviso de vigilar y el tick sólo mira fechas', OPCIONES, async ($, on) => {
  const { m, reloj } = montar(on, 'sid-x', '/trabajo/coordina')
  m.respuesta = () => 'falla'
  await empezar($, '/trabajo/coordina', reloj)
  const ui = await $.ui.mount({ ...PANE, surface: 'terminal' })
  expect(await ui.find({ type: 'Text', text: /no deja lanzar procesos: deja corriendo .*vigilar --cada 300 --datos \/datos/ })).toBeDefined()
  await ui.unmount()
  const intentos = m.ejecuciones.length
  m.stats = []
  m.lecturas = []
  await reloj.advance(300_000)
  expect(m.ejecuciones.length).toBe(intentos)
  expect(m.stats.length).toBeGreaterThan(0)
  expect(m.lecturas.length).toBe(0)
})

test('11. comandos: validar, cerrar y ayuda', OPCIONES, async ($, on) => {
  const { m, reloj } = montar(on, 'sid-x', '/otro')
  await empezar($, '/otro', reloj)
  m.respuesta = argv => (argv.includes('validar') ? { exitCode: 0, stdout: 'config.json: bien', stderr: '' } : { exitCode: 0, stdout: '', stderr: '' })
  expect((await comando($, 'VALIDAR')).text).toContain('config.json: bien')
  expect((await comando($, 'cerrar')).text).toBe('Panel cerrado.')
  expect(m.cerrados).toBe(1)
  expect((await comando($, 'otra-cosa')).text).toContain('Uso: /pulso')
  expect((await comando($, '')).text).toBe('Panel abierto.')
  expect(m.abiertos).toEqual(['pulso'])
})

test('12. widget: una línea por proyecto', OPCIONES, async ($, on) => {
  const { reloj } = montar(on, 'sid-x', '/trabajo/coordina')
  await empezar($, '/trabajo/coordina', reloj)
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop', props: { ...PANE.props, placement: 'widget' } })
  expect((await ui.find({ type: 'Text', text: /^Alfa · en marcha/ }))?.text).toBe('Alfa · en marcha 1 · pend. 2 · te espera 1')
  expect(await ui.find({ type: 'Text', text: /^Beta · en marcha/ })).toBeDefined()
  expect(await ui.find({ key: 'refrescar' })).toBeUndefined()
  await ui.unmount()
})

test('13. límites del plan: presentes y ausentes', OPCIONES, async ($, on) => {
  const { reloj } = montar(on, 'sid-x', '/trabajo/coordina')
  await empezar($, '/trabajo/coordina', reloj)
  const ui = await $.ui.mount({ ...PANE, surface: 'terminal' })
  expect(await ui.find({ type: 'Text', text: /plan 5 h/ })).toBeUndefined()
  await $.session.measure({
    context: { window: 200_000 },
    rateLimits: [
      { kind: 'five_hour', percentUsed: 42 },
      { kind: 'seven_day', percentUsed: 7.4 },
    ],
    changed: ['rateLimits'],
  })
  await reloj.settle()
  expect(await ui.find({ type: 'Text', text: /plan 5 h 42 % · 7 días 7 %/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /hasta/ })).toBeUndefined() // sin resetsAt no hay «hasta»
  await $.session.measure({ context: { window: 200_000 }, rateLimits: [], changed: ['rateLimits'] })
  await reloj.settle()
  expect(await ui.find({ type: 'Text', text: /plan 5 h/ })).toBeUndefined()
  await ui.unmount()
})

test('14. negativa: una recogida fallida se avisa en el panel y en /pulso refrescar', OPCIONES, async ($, on) => {
  const { m, reloj } = montar(on, 'sid-x', '/trabajo/coordina')
  m.respuesta = argv =>
    argv.includes('recoger')
      ? { exitCode: 1, stdout: '', stderr: 'Recogida fallida: config.json no es válido: proyectos[0].pulso: ruta absoluta\n' }
      : { exitCode: 0, stdout: '', stderr: '' }
  await empezar($, '/trabajo/coordina', reloj)
  expect(m.ejecuciones[0]?.timeoutMs).toBe(600_000) // fijo, no depende del intervalo
  const ui = await $.ui.mount({ ...PANE, surface: 'terminal' })
  const aviso = await ui.find({ type: 'Text', text: /No se pudo recoger: Recogida fallida: config\.json no es válido/ })
  expect(aviso?.text).toContain('Se muestran los datos de')
  await ui.unmount()
  expect((await comando($, 'refrescar')).text).toContain('No se pudo recoger: Recogida fallida')
})

test('15. negativa: una recogida perdida no deja el panel «Midiendo…» para siempre', OPCIONES, async ($, on) => {
  const { m, reloj } = montar(on, 'sid-x', '/trabajo/coordina')
  m.respuesta = argv => (argv.includes('recoger') ? 'colgada' : { exitCode: 0, stdout: '', stderr: '' })
  await empezar($, '/trabajo/coordina', reloj)
  expect(recogidas(m)).toBe(1)
  const ui = await $.ui.mount({ ...PANE, surface: 'terminal' })
  expect((await ui.find({ key: 'refrescar' }))?.text).toContain('Midiendo…')
  await reloj.advance(300_000)
  expect(recogidas(m)).toBe(1) // dentro del tiempo máximo: se respeta la que está en marcha
  m.respuesta = () => ({ exitCode: 0, stdout: '', stderr: '' })
  await reloj.advance(600_000) // tick de 600 s: aún cuenta; tick de 900 s: pasado el máximo y el margen, ya no
  expect(recogidas(m)).toBe(2)
  expect((await ui.find({ key: 'refrescar' }))?.text).toContain('Refrescar')
  await ui.unmount()
})

// ------------------------------------------------------------------ §6.1.a: arreglos

test('a1-a3. orquestadora: por título ligada, transición por carpeta y entradas sin título', OPCIONES, async () => {
  const cfg = { orquestadoras: [{ titulo: 'Coordina', cwd: '/trabajo/coordina' }, { cwd: '/trabajo/sin-titulo' }] }
  const ligada = { version: 1, generado: MEDIDO, orquestadoras: [{ titulo: 'Coordina', cwdNorm: '', sesionIds: ['sid-orq'] }] }
  const sinLigar = { ...ligada, orquestadoras: [{ titulo: 'Coordina', cwdNorm: '', sesionIds: [] }] }
  // a1, negativa: misma carpeta, título ya ligado a otra sesión
  expect(esOrquestadora('/trabajo/coordina', 'sid-x', cfg, ligada)).toBe(false)
  // a2, transición: sin sesiones ligadas, o sin entrada en orquestadoras.json
  expect(esOrquestadora('/trabajo/coordina', 'sid-x', cfg, sinLigar)).toBe(true)
  expect(esOrquestadora('/trabajo/coordina', 'sid-x', cfg, null)).toBe(true)
  // a3: sin título, por carpeta; por id, también desde otra carpeta
  expect(esOrquestadora('/TRABAJO/sin-titulo/', 'sid-x', cfg, ligada)).toBe(true)
  expect(esOrquestadora('/otro', 'sid-orq', cfg, ligada)).toBe(true)
  expect(esOrquestadora('/otro', 'sid-x', cfg, ligada)).toBe(false)
})

test('a4. orquestadora nueva: basta un /pulso refrescar', OPCIONES, async ($, on) => {
  const f = cambiar(ficheros(), '/datos/config.json', c => {
    c.orquestadoras = [...(c.orquestadoras as unknown[]), { titulo: 'Nueva' }]
  })
  const { m, reloj } = montar(on, 'sid-nueva', '/trabajo/nueva', f)
  await empezar($, '/trabajo/nueva', reloj)
  expect(m.abiertos).toEqual([])
  expect(recogidas(m)).toBe(0)
  m.respuesta = argv => {
    if (argv.includes('recoger')) {
      // la recogida liga el id de la sesión al título
      cambiar(m.ficheros, '/datos/orquestadoras.json', o => {
        o.orquestadoras = [...(o.orquestadoras as unknown[]), { titulo: 'Nueva', cwdNorm: '', sesionIds: ['sid-nueva'] }]
      }, 2)
    }

    return { exitCode: 0, stdout: '', stderr: '' }
  }
  await comando($, 'refrescar')
  expect(m.abiertos).toEqual(['pulso'])
  expect(recogidas(m)).toBe(1)
  await reloj.advance(300_000)
  expect(recogidas(m)).toBe(2)
})

test('a5. sin superficie y no interactiva: abre el panel y arma el reloj', OPCIONES, async ($, on) => {
  const { m, reloj } = montar(on, 'sid-x', '/trabajo/coordina')
  await $.session.start({ cwd: '/trabajo/coordina', surface: null, isInteractive: false })
  await reloj.settle()
  expect(m.abiertos).toEqual(['pulso'])
  await reloj.advance(300_000)
  expect(recogidas(m)).toBe(2)
})

test('a6. «CLI only» se limpia con /pulso refrescar', OPCIONES, async ($, on) => {
  const { m, reloj } = montar(on, 'sid-x', '/trabajo/coordina')
  m.respuesta = () => ({ deny: 'process.run: CLI only' })
  await empezar($, '/trabajo/coordina', reloj)
  let ui = await $.ui.mount({ ...PANE, surface: 'terminal' })
  expect(await ui.find({ type: 'Text', text: /no deja lanzar procesos: deja corriendo/ })).toBeDefined()
  await ui.unmount()
  m.respuesta = () => ({ exitCode: 0, stdout: '', stderr: '' })
  const antes = recogidas(m)
  await comando($, 'refrescar')
  expect(recogidas(m)).toBe(antes + 1)
  ui = await $.ui.mount({ ...PANE, surface: 'terminal' })
  expect(await ui.find({ type: 'Text', text: /no deja lanzar procesos/ })).toBeUndefined()
  await ui.unmount()
})

test('a7. negativa: «Access is denied» es un fallo de la recogida, no un anfitrión sin procesos', OPCIONES, async ($, on) => {
  const { m, reloj } = montar(on, 'sid-x', '/trabajo/coordina')
  m.respuesta = () => ({ deny: 'EPERM: Access is denied' })
  await empezar($, '/trabajo/coordina', reloj)
  const ui = await $.ui.mount({ ...PANE, surface: 'terminal' })
  expect(await ui.find({ type: 'Text', text: /No se pudo recoger: .*EPERM: Access is denied/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /no deja lanzar procesos/ })).toBeUndefined()
  await ui.unmount()
})

test('a9. reinicio de las ventanas: «hasta» sólo con resetsAt válido', OPCIONES, async ($, on) => {
  const { reloj } = montar(on, 'sid-x', '/trabajo/coordina')
  await empezar($, '/trabajo/coordina', reloj)
  const ui = await $.ui.mount({ ...PANE, surface: 'terminal' })
  await $.session.measure({
    context: { window: 200_000 },
    rateLimits: [
      { kind: 'five_hour', percentUsed: 42, resetsAt: '2026-12-02T18:00:00Z' },
      { kind: 'seven_day', percentUsed: 12, resetsAt: '2026-12-05T09:00:00Z' },
    ],
    changed: ['rateLimits'],
  })
  await reloj.settle()
  expect(await ui.find({ type: 'Text', text: /plan 5 h 42 % \(hasta \d{2}:\d{2}\) · 7 días 12 % \(hasta \d{2}-\d{2} \d{2}:\d{2}\)/ })).toBeDefined()
  await $.session.measure({
    context: { window: 200_000 },
    rateLimits: [{ kind: 'five_hour', percentUsed: 42, resetsAt: 'mañana' }],
    changed: ['rateLimits'],
  })
  await reloj.settle()
  expect(await ui.find({ type: 'Text', text: /plan 5 h 42 % · 7 días —/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /hasta/ })).toBeUndefined()
  await ui.unmount()
})

test('a14. coordinación: sólo la hora si es del día de la medición; si no, también el día', OPCIONES, async ($, on) => {
  const { m, reloj } = montar(on, 'sid-x', '/trabajo/coordina')
  await empezar($, '/trabajo/coordina', reloj)
  let ui = await $.ui.mount({ ...PANE, surface: 'terminal' })
  expect(await ui.find({ type: 'Text', text: /coordinación \d{2}:\d{2}/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /coordinación \d{2}-\d{2} / })).toBeUndefined()
  await ui.unmount()
  cambiar(m.ficheros, '/datos/resumen.json', r => {
    ;(r.coordinacion as Record<string, unknown>).actualizado = '2026-11-28T08:00:00Z'
  }, 2)
  await comando($, 'refrescar')
  ui = await $.ui.mount({ ...PANE, surface: 'terminal' })
  expect(await ui.find({ type: 'Text', text: /coordinación 28-11 \d{2}:\d{2}/ })).toBeDefined()
  await ui.unmount()
})

const RESERVA = {
  tipo: 'go test',
  gb: 4,
  orden: 'go test ./...',
  cwd: 'C:\\trabajo\\alfa\\.claude\\worktrees\\carril-a',
  sesion: 'abcd1234',
  quien: 'Carril pagos',
  inicio: '2026-12-02T09:58:00Z',
  caduca: '2026-12-02T10:04:00Z',
  fondo: false,
}

test('a15. memoria: RAM, comprometida, margen y reservas vivas con quién las tiene', OPCIONES, async ($, on) => {
  const f = cambiar(ficheros(), '/datos/resumen.json', r => {
    r.memoria = {
      ramLibreGb: 20,
      comprometidaLibreGb: 15,
      minRamGb: 8,
      minComprometidaGb: 6,
      guardaInstalada: true,
      reservas: [
        RESERVA,
        { ...RESERVA, tipo: 'docker', gb: 3, quien: '', sesion: 'ffff0000', fondo: true, caduca: '2026-12-02T10:10:00Z' },
        { ...RESERVA, tipo: 'dotnet', gb: 3, caduca: '2026-12-02T09:59:00Z' },
      ],
    }
  })
  const { reloj } = montar(on, 'sid-x', '/trabajo/coordina', f)
  await empezar($, '/trabajo/coordina', reloj)
  const ui = await $.ui.mount({ ...PANE, surface: 'terminal' })
  // 15 − 7 reservados − 6 = 2 GB de margen (la de dotnet ya caducó): aviso.
  const l = await ui.find({ type: 'Text', text: /^Memoria: RAM libre 20,0 GB · comprometida libre 15,0 GB · margen 2,0 GB · 2 reservas \(7,0 GB\)$/ })
  expect(l).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /go test 4,0 GB · Carril pagos · worktrees\/carril-a · caduca en 4 min/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /docker 3,0 GB · sesión ffff0000 · .* · de fondo · caduca en 10 min/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /dotnet/ })).toBeUndefined()
  await ui.unmount()
})

test('a16. memoria: sin el dato no hay línea; sin guarda lo dice; sin margen, en rojo', OPCIONES, async () => {
  expect(textoMemoria(undefined, INICIO)).toBeNull()
  expect(textoMemoria(null, INICIO)).toBeNull()
  const sin = textoMemoria(
    { ramLibreGb: 30, comprometidaLibreGb: 25, minRamGb: 8, minComprometidaGb: 6, guardaInstalada: false, reservas: [] },
    INICIO,
  )
  expect(sin?.linea).toBe('Memoria: RAM libre 30,0 GB · comprometida libre 25,0 GB · margen 19,0 GB · sin reservas · guarda de memoria no instalada')
  expect(sin?.tono).toBeUndefined()
  const roja = textoMemoria(
    { ramLibreGb: 9, comprometidaLibreGb: 20, minRamGb: 8, minComprometidaGb: 6, guardaInstalada: true, reservas: [RESERVA] },
    INICIO,
  )
  expect(roja?.tono).toBe('error')
  const sinMedida = textoMemoria(
    { ramLibreGb: null, comprometidaLibreGb: null, minRamGb: 8, minComprometidaGb: 6, guardaInstalada: true, reservas: [RESERVA] },
    INICIO,
  )
  expect(sinMedida?.linea).toBe('Memoria: 1 reserva (4,0 GB)')
})

test('a10. pendientes: «—» sin proyectos configurados o sin el dato', OPCIONES, async ($, on) => {
  const f = cambiar(ficheros(), '/datos/resumen.json', r => {
    ;(r.cabecera as Record<string, unknown>).pendientesConfigurados = 0
    for (const p of r.proyectos as Record<string, unknown>[]) p.pendientesConfigurados = false
  })
  const { m, reloj } = montar(on, 'sid-x', '/trabajo/coordina', f)
  await empezar($, '/trabajo/coordina', reloj)
  let ui = await $.ui.mount({ ...PANE, surface: 'terminal' })
  expect(await ui.find({ type: 'Text', text: /3 sesiones con actividad en 24 h · pendientes — · 1 decisiones/ })).toBeDefined()
  await ui.unmount()
  const w = await $.ui.mount({ ...PANE, surface: 'desktop', props: { ...PANE.props, placement: 'widget' } })
  expect((await w.find({ type: 'Text', text: /^Alfa · en marcha/ }))?.text).toBe('Alfa · en marcha 1 · pend. — · te espera 1')
  await w.unmount()
  cambiar(m.ficheros, '/datos/resumen.json', r => {
    ;(r.cabecera as Record<string, unknown>).pendientesConfigurados = 1
  }, 2)
  await comando($, 'refrescar')
  ui = await $.ui.mount({ ...PANE, surface: 'terminal' })
  expect(await ui.find({ type: 'Text', text: /· 4 pendientes abiertos \(2 altos\) ·/ })).toBeDefined()
  await ui.unmount()
  cambiar(m.ficheros, '/datos/resumen.json', r => {
    delete (r.cabecera as Record<string, unknown>).pendientesConfigurados
  }, 3)
  await comando($, 'refrescar')
  ui = await $.ui.mount({ ...PANE, surface: 'terminal' })
  expect(await ui.find({ type: 'Text', text: /· pendientes — ·/ })).toBeDefined()
  await ui.unmount()
})

test('a11. respaldo del modelo pedido', OPCIONES, async ($, on) => {
  const r = sesion('s3', 'tres', { nivel: 'C5', nivel_modelo: 'fable', modelo_dominante: 'opus', desajuste: 'respaldo', respaldos: 2 })
  const { reloj } = montar(on, 'sid-x', '/trabajo/coordina', ficheros(false, panel('alfa', 'Alfa', 'si', [r])))
  await empezar($, '/trabajo/coordina', reloj)
  const ui = await $.ui.mount({ ...PANE, surface: 'terminal' })
  await ui.press({ key: 'p-alfa' })
  await ui.press({ key: 't-resumen' })
  expect(await ui.find({ type: 'Text', text: /C5 en opus: respaldo del modelo pedido/ })).toBeDefined()
  await ui.press({ key: 't-sesiones' })
  expect(await ui.find({ type: 'Text', text: /C5 en opus: respa/ })).toBeDefined() // la columna lo corta
  await ui.unmount()
})

test('a12. informar: --sesion-id y --agente-id; agentId no va en el JSON', OPCIONES, async ($, on) => {
  const { m, reloj } = montar(on, 'sid-x', '/repos/alfa')
  await empezar($, '/repos/alfa', reloj)
  m.respuesta = () => ({ exitCode: 0, stdout: 'alfa-1\n', stderr: '' })
  await $.tool.run({ tool: 'mcp__pulso__informar', tool_use_id: 't1', agentId: 'ag-1', sesion: 'uno', tipo: 'estado', texto: 'x' })
  const ultima = m.ejecuciones[m.ejecuciones.length - 1]
  expect(ultima?.argv.slice(-4)).toEqual(['--sesion-id', 'sid-x', '--agente-id', 'ag-1'])
  expect(JSON.parse(ultima?.stdin ?? '{}')).toEqual({ sesion: 'uno', tipo: 'estado', texto: 'x' })
})

test('a12. negativa: sin id de sesión no pasa --sesion-id', OPCIONES, async ($, on) => {
  const { m, reloj } = montar(on, '', '/repos/alfa')
  await empezar($, '/repos/alfa', reloj)
  m.respuesta = () => ({ exitCode: 0, stdout: 'alfa-1\n', stderr: '' })
  await $.tool.run({ tool: 'mcp__pulso__informar', tool_use_id: 't1', sesion: 'uno', tipo: 'estado', texto: 'x' })
  const argv = m.ejecuciones[m.ejecuciones.length - 1]?.argv ?? []
  expect(argv.includes('--sesion-id')).toBe(false)
  expect(argv.includes('--agente-id')).toBe(false)
})

test('a13. orquestadora histórica', OPCIONES, async ($, on) => {
  const f = cambiar(ficheros(), '/datos/resumen.json', r => {
    r.orquestadoras = [
      ...(r.orquestadoras as unknown[]),
      { titulo: 'Vieja', cwd: '', sesionIds: ['sid-v'], ultimaActividad: MEDIDO, tokensSalida: 5, tokensSalidaHoy: 0, modeloDominante: 'opus', historica: true },
    ]
  })
  const { reloj } = montar(on, 'sid-x', '/trabajo/coordina', f)
  await empezar($, '/trabajo/coordina', reloj)
  const ui = await $.ui.mount({ ...PANE, surface: 'terminal' })
  expect(await ui.find({ type: 'Text', text: /^Vieja \(histórica\) · última/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /^Coordina \(histórica\)/ })).toBeUndefined()
  await ui.unmount()
})

// ------------------------------------------------------------------ §6.1.b: guarda de versiones

const AVISO = /⚠ Claude Code 2\.2 · modelo claude-opus-5-6 — toca investigación de capacidades/

test('b1. aviso de novedades en la cabecera y en el vistazo, también fuera de la guardiana', OPCIONES, async ($, on) => {
  const { reloj } = montar(on, 'sid-x', '/trabajo/coordina', conGuarda(GUARDA, NUEVAS))
  await empezar($, '/trabajo/coordina', reloj)
  for (const surface of SUPERFICIES) {
    const ui = await $.ui.mount({ ...PANE, surface })
    expect(await ui.find({ type: 'Text', text: AVISO })).toBeDefined()
    await ui.unmount()
  }
  const w = await $.ui.mount({ ...PANE, surface: 'desktop', props: { ...PANE.props, placement: 'widget' } })
  expect(await w.find({ type: 'Text', text: AVISO })).toBeDefined()
  await w.unmount()
  expect((await comando($, 'refrescar')).text).toContain('Modelo o versión nueva: Claude Code 2.2 · modelo claude-opus-5-6')
})

test('b2. guardiana, modo lanzar: la sección va al final, de sesión', OPCIONES, async ($, on) => {
  const { reloj } = montar(on, 'sid-orq', '/otro', conGuarda(GUARDA, NUEVAS))
  await empezar($, '/otro', reloj)
  const r = await componer($)
  const s = r.sections[r.sections.length - 1]
  expect(s?.id).toBe('pulso:novedades')
  expect(s?.scope).toBe('session')
  expect(r.sections[0]?.id).toBe('intro')
  const texto = s?.text ?? ''
  expect(texto).toContain('lanza una sola vez')
  expect(texto).toContain('no hace commit ni cambia de rama')
  expect(texto).toContain('/trabajo/FORMA.md')
  expect(/rama.*si esa investigación ya existe \(su/i.test(texto)).toBe(false)
})

test('b2. guardiana, modo proponer', OPCIONES, async ($, on) => {
  const { reloj } = montar(on, 'sid-orq', '/otro', conGuarda({ ...GUARDA, modo: 'proponer' }, NUEVAS))
  await empezar($, '/otro', reloj)
  const s = dePulso(await componer($))[0]
  expect(s?.text ?? '').toContain('No la lances sin su sí')
  expect(s?.text ?? '').not.toContain('lanza una sola vez')
})

const NEGATIVAS: { caso: string; sesion: string; cwd: string; f: () => ReturnType<typeof ficheros>; rasgos?: PromptComposeTrait[] }[] = [
  { caso: 'otra orquestadora con novedades', sesion: 'sid-x', cwd: '/trabajo/coordina', f: () => conGuarda(GUARDA, NUEVAS) },
  { caso: 'título de guardiana que no existe', sesion: 'sid-orq', cwd: '/otro', f: () => conGuarda({ ...GUARDA, orquestadora: 'Renombrada' }, NUEVAS) },
  { caso: 'sin novedades', sesion: 'sid-orq', cwd: '/otro', f: () => conGuarda(GUARDA, []) },
  { caso: 'sesión que no es orquestadora', sesion: 'sid-y', cwd: '/otro', f: () => conGuarda(GUARDA, NUEVAS) },
  { caso: 'rasgo bare', sesion: 'sid-orq', cwd: '/otro', f: () => conGuarda(GUARDA, NUEVAS), rasgos: ['bare'] },
  { caso: 'rasgo teammate', sesion: 'sid-orq', cwd: '/otro', f: () => conGuarda(GUARDA, NUEVAS), rasgos: ['teammate'] },
  { caso: 'enPrompt: false', sesion: 'sid-orq', cwd: '/otro', f: () => conGuarda({ ...GUARDA, enPrompt: false }, NUEVAS) },
  { caso: 'sin guarda en la configuración', sesion: 'sid-orq', cwd: '/otro', f: () => conGuarda(null, NUEVAS) },
]

for (const n of NEGATIVAS) {
  test(`b3. negativa de compose: ${n.caso}`, OPCIONES, async ($, on) => {
    const { reloj } = montar(on, n.sesion, n.cwd, n.f())
    await empezar($, n.cwd, reloj)
    const r = await componer($, n.rasgos)
    expect(dePulso(r)).toEqual([])
    expect(r.sections.map(x => x.id)).toEqual(['intro'])
  })
}

test('b4. texto estable: el orden de las novedades no lo cambia', OPCIONES, async () => {
  const a = seccionNovedades(NUEVAS, GUARDA)
  const b = seccionNovedades([...NUEVAS].reverse(), GUARDA)
  expect(a?.text).toBe(b?.text ?? 'distinto')
  expect(esGuardiana('/otro', 'sid-orq', { guarda: GUARDA, orquestadoras: [{ titulo: 'Coordina' }] }, null)).toBe(false)
})

test('b5. diagnóstico de compose en /pulso validar', OPCIONES, async ($, on) => {
  const { m, reloj } = montar(on, 'sid-orq', '/otro', conGuarda(GUARDA, NUEVAS))
  await empezar($, '/otro', reloj)
  await componer($)
  await componer($, ['teammate'])
  await componer($)
  m.respuesta = () => ({ exitCode: 0, stdout: 'config.json: bien', stderr: '' })
  const t = (await comando($, 'validar')).text
  expect(t).toContain('config.json: bien')
  expect(t).toContain('prompt.compose: 3 llamadas; últimas: claude-opus-5-5/2 · claude-opus-5-5/2/teammate · claude-opus-5-5/2')
  expect(t).toContain('guarda: esta sesión es la guardiana')
})

test('b6. /pulso visto: ejecuta pulso.py visto, relee y devuelve su salida', OPCIONES, async ($, on) => {
  const { m, reloj } = montar(on, 'sid-x', '/trabajo/coordina', conGuarda(GUARDA, NUEVAS))
  await empezar($, '/trabajo/coordina', reloj)
  m.respuesta = argv => {
    if (argv.includes('visto')) cambiar(m.ficheros, '/datos/resumen.json', r => (r.novedades = []), 2)

    return { exitCode: 0, stdout: argv.includes('visto') ? '2 novedades marcadas como vistas.\n' : '', stderr: '' }
  }
  expect((await comando($, 'visto')).text).toBe('2 novedades marcadas como vistas.')
  const argv = m.ejecuciones[m.ejecuciones.length - 1]?.argv ?? []
  expect(argv[0]).toBe('python')
  expect(posix(argv[1] ?? '').endsWith('/harness/pulso.py')).toBe(true)
  expect(argv.slice(2)).toEqual(['visto', '--datos', '/datos'])
  const ui = await $.ui.mount({ ...PANE, surface: 'terminal' })
  expect(await ui.find({ type: 'Text', text: /toca investigación de capacidades/ })).toBeUndefined()
  await ui.unmount()
  m.respuesta = () => ({ exitCode: 1, stdout: '', stderr: 'recogida en curso: prueba de nuevo en un momento\n' })
  expect((await comando($, 'visto')).text).toBe('recogida en curso: prueba de nuevo en un momento')
  m.respuesta = () => 'falla'
  expect((await comando($, 'visto')).text).toMatch(/no deja lanzar procesos: ejecuta python .*pulso\.py visto --datos \/datos en una terminal/)
})

test('b7. herramienta visto: diferida y sólo en la conversación principal de la guardiana', OPCIONES, async ($, on) => {
  const { m, reloj } = montar(on, 'sid-orq', '/otro', conGuarda(GUARDA, NUEVAS))
  await empezar($, '/otro', reloj)
  expect(m.registros.find(r => r.name === 'visto')?.isDeferred).toBe(true)
  m.respuesta = () => ({ exitCode: 0, stdout: '2 novedades marcadas como vistas.\n', stderr: '' })
  const conAgente = await comoTexto($.tool.run({ tool: 'mcp__pulso__visto', tool_use_id: 'v1', agentId: 'ag-1' }))
  expect(conAgente).toContain('solo la conversación principal')
  expect(vistos(m)).toBe(0)
  const bien = await comoTexto($.tool.run({ tool: 'mcp__pulso__visto', tool_use_id: 'v2' }))
  expect(bien).toContain('2 novedades marcadas como vistas.')
  expect(vistos(m)).toBe(1)
})

test('b7. negativa: la herramienta visto en otra orquestadora no ejecuta nada', OPCIONES, async ($, on) => {
  const { m, reloj } = montar(on, 'sid-x', '/trabajo/coordina', conGuarda(GUARDA, NUEVAS))
  await empezar($, '/trabajo/coordina', reloj)
  const r = await comoTexto($.tool.run({ tool: 'mcp__pulso__visto', tool_use_id: 'v1' }))
  expect(r).toContain('solo la orquestadora de la guarda; la persona puede escribir /pulso visto')
  expect(vistos(m)).toBe(0)
})

test('b8. negativa: un valor que no casa con el patrón no llega ni al prompt ni al aviso', OPCIONES, async ($, on) => {
  const malo: Novedad = { tipo: 'modelo', valor: 'x y"' }
  expect(textoNovedades([malo])).toBeNull()
  expect(seccionNovedades([malo], GUARDA)).toBeNull()
  expect(textoNovedades([malo, { tipo: 'modelo', valor: 'claude-opus-5-6' }])).toBe('modelo claude-opus-5-6')
  const { reloj } = montar(on, 'sid-orq', '/otro', conGuarda(GUARDA, [malo]))
  await empezar($, '/otro', reloj)
  expect(dePulso(await componer($))).toEqual([])
  const ui = await $.ui.mount({ ...PANE, surface: 'terminal' })
  expect(await ui.find({ type: 'Text', text: /toca investigación de capacidades/ })).toBeUndefined()
  await ui.unmount()
})

test('b8. junto a una válida sólo sale la válida', OPCIONES, async ($, on) => {
  const { reloj } = montar(on, 'sid-orq', '/otro', conGuarda(GUARDA, [{ tipo: 'modelo', valor: 'x y"' }, NUEVAS[0] as Novedad]))
  await empezar($, '/otro', reloj)
  const s = dePulso(await componer($))[0]
  expect(s?.text ?? '').toContain(': modelo claude-opus-5-6.')
  expect(s?.text ?? '').not.toContain('x y')
})
