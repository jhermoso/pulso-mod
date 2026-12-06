// Contrato del mod pulso: lo que escribe el harness (panel.json, resumen.json,
// orquestadoras.json) y el estado del panel. El harness es quien escribe; el mod
// sólo lee estos ficheros y dibuja.

export type Pestana =
  | 'pulso'
  | 'resumen'
  | 'sesiones'
  | 'contexto'
  | 'pendiente'
  | 'calidad'
  | 'costes'
  | 'recursos'
  | 'buzon'

export type Lista<T> = { filas: T[]; total: number }

export type Mezcla = { familia: string; pct: number; tokens: number }

export type EstadoSesion = 'En marcha' | 'Reciente' | 'Inactiva'

export type FilaSesion = {
  id: string
  sesion: string
  estado: EstadoSesion
  rama: string
  objetivo: string
  inicio: string
  ultima_actividad: string
  horas_activas: number
  tokens_salida: number
  respuestas: number
  ficheros_tocados: number
  transcripts: number
  subagentes: number
  fase: string | null
  avance: number | null
  modulos: string[] | null
  /** Familia (haiku, sonnet, opus, fable, otro) con más tokens de salida en el transcript principal. */
  modelo_dominante: string | null
  esfuerzos: Record<string, number>
  /** Nivel del baremo informado por la sesión (C1…C5), o null. */
  nivel: string | null
  /** Familia que el baremo espera para ese nivel. */
  nivel_modelo: string | null
  /** `respaldo`: corto porque el motor respondió con otro modelo que el pedido. */
  desajuste: 'caro' | 'corto' | 'respaldo' | null
  /** Peticiones del transcript principal respondidas por otro modelo; null si no se pudo medir. */
  respaldos?: number | null
  mezcla: Mezcla[]
  mezclaSub: Mezcla[]
}

export type PulsoProyecto = {
  fichero: string
  ref: string
  commit: string
  existe: boolean
  texto: string
  /** Últimos commits de la ref cuando no existe el fichero. */
  log: string[]
  actualizado?: string
  por?: string
  hecho?: string[]
  enCurso?: string[]
  falta?: string[]
  siguiente?: string
  espera?: string[]
  demo?: string[]
}

export type Pendiente = { id: string; titulo: string; severidad: string; estado: string; abierta: boolean }
export type RamaSinIntegrar = { rama: string; ultimo_commit: string; commits_sin_integrar: number }
export type Plan = { documento: string; tipo: string; fichero: string; fecha: string; ultimo_cambio: string }
export type Worktree = {
  worktree: string
  tipo: 'principal' | 'worktree'
  rama: string
  mb: number
  commits_sin_integrar: number
  cambios_sin_commit: number | null
  integrada: boolean
  ultimo_commit: string
  sesion_id: string | null
  sesion: string | null
}
export type Evento = {
  fecha?: string
  proyecto?: string
  tipo?: string
  descripcion?: string
  solucion?: string
  estado?: string
  origen?: string
}
export type Sugerencia = { fecha?: string; sugerencia?: string; motivo?: string; estado?: string; origen?: string }
export type Kpi = {
  fecha?: string
  sesion?: string
  indicador?: string
  valor?: number | null
  total?: number | null
  nota?: string
  origen?: string
}
export type Prioridad = {
  orden?: number
  proyecto?: string
  prioridad?: string
  estado?: string
  responsable?: string
  nota?: string
}

export type PanelProyecto = {
  version: number
  id: string
  nombre: string
  errores: string[]
  repoCompartidoCon: string[]
  ref: string
  commit: string
  /** null si el proyecto no tiene fichero de pulso configurado. */
  pulso: PulsoProyecto | null
  cifras: {
    sesionesActivas: number
    sesionesTotal: number
    pendientesConfigurados: boolean
    pendientesAbiertos: number
    pendientesAltos: number
    pendientesTotal: number
    worktrees: number
    worktreesIntegrados: number
    worktreesGb: number
    tokensSalida: number
    tokensSalidaHoy: number
    eventosAbiertos: number
    desajustes: number
  }
  sesiones: Lista<FilaSesion>
  costes: {
    porDia: { dia: string; tokens: number }[]
    porFamilia: { familia: string; tokens: number }[]
    topSesiones: { id: string; sesion: string; tokens: number }[]
  }
  contexto: {
    choques: { modulo: string; sesiones: string[] }[]
    porSesion: { sesion: string; modulos: { modulo: string; ficheros: number }[] }[]
    distribucion: { carpeta: string; ficheros: number }[]
  }
  pendiente: {
    configurado: boolean
    total: number
    cerrados: number
    porSeveridad: { severidad: string; n: number }[]
    abiertos: Lista<Pendiente>
    ramas: Lista<RamaSinIntegrar>
    planesConfigurados: boolean
    planes: Lista<Plan>
  }
  calidad: {
    testsConfigurados: boolean
    tests: { tipo: string; modulo: string; tests: number }[]
    kpis: Kpi[]
    eventos: Lista<Evento>
    soluciones: { fecha: string; commit: string; asunto: string; modulo: string }[]
  }
  recursos: { worktrees: Lista<Worktree> }
  buzon: {
    sugerencias: Sugerencia[]
    ultimos: { id: string; fecha: string; sesion: string; tipo: string; texto: string }[]
    rechazados: number
    rechazadosUltimos: string[]
  }
  prioridades: Prioridad[]
}

export type PulsoResumido = {
  fichero: string
  ref: string
  existe: boolean
  actualizado: string
  enCurso: string
  enCursoMas: number
  siguiente: string
  espera: number
}

export type ResumenProyecto = {
  id: string
  nombre: string
  medido: string
  error: string
  repoCompartidoCon: string[]
  pulso: PulsoResumido | null
  sesionesEnMarcha: number
  sesionesRecientes: number
  pendientesConfigurados: boolean
  pendientesAbiertos: number
  pendientesAltos: number
  worktrees: number
  worktreesIntegrados: number
  worktreesGb: number
  tokensSalida: number
  tokensSalidaHoy: number
  eventosAbiertos: number
  desajustes: number
}

export type Recurso = { recurso: string; valor: number; unidad: string; total: number | null }

export type ResumenOrquestadora = {
  titulo: string
  cwd: string
  sesionIds: string[]
  ultimaActividad: string
  tokensSalida: number
  tokensSalidaHoy: number
  modeloDominante: string | null
  /** Fila de las sesiones que `asignaciones` manda a orquestadoras (no se reconocen como vivas). */
  historica?: boolean
}

/** Modelo o versión menor de Claude Code que no estaba en conocidos.json. */
export type Novedad = { tipo: 'modelo' | 'cli'; valor: string }

export type Resumen = {
  version: number
  medido: string
  duracionMs: number
  coordinacion: { actualizado: string }
  cabecera: {
    sesiones24h: number
    pendientesAbiertos: number
    pendientesAltos: number
    /** Cuántos proyectos tienen pendientes configurados; sin el campo, no se sabe. */
    pendientesConfigurados?: number
    teEspera: number
    desajustes: number
    worktreesGb: number
  }
  proyectos: ResumenProyecto[]
  esperaDecision: { proyecto: string; prioridad: string; nota: string }[]
  alertas: { nivel: 'aviso' | 'mal'; texto: string }[]
  recursos: Recurso[]
  orquestadoras: ResumenOrquestadora[]
  /** Guarda de versiones: lo que no se ha marcado como visto. */
  novedades?: Novedad[]
  /** Guarda de memoria (hook de usuario): memoria libre y reservas vivas al medir; null si no se sabe. */
  memoria?: MemoriaGuarda | null
}

export type ReservaMemoria = {
  tipo: string
  gb: number
  orden: string
  cwd: string
  /** Id corto de la sesión que la tiene, y su título si el harness lo conoce. */
  sesion: string
  quien: string
  inicio: string
  caduca: string
  fondo: boolean
}

export type MemoriaGuarda = {
  ramLibreGb: number | null
  comprometidaLibreGb: number | null
  minRamGb: number
  minComprometidaGb: number
  guardaInstalada: boolean
  reservas: ReservaMemoria[]
}

export type Orquestadoras = {
  version: number
  generado: string
  orquestadoras: { titulo: string; cwdNorm: string; sesionIds: string[] }[]
}

/** Lo que el mod lee de config.json: sólo lo necesario para decidir y dibujar. */
export type ConfigLeida = {
  orquestadoras?: { cwd?: string; titulo?: string }[]
  orquestadora?: { cwd?: string }
  proyectos?: { id: string; nombre: string; pulso?: string }[]
  guarda?: { orquestadora: string; modo?: 'lanzar' | 'proponer'; plantilla: string; enPrompt?: boolean }
}

/** Diagnóstico de `prompt.compose`: cuántas llamadas y las 10 últimas, anotadas antes de los filtros. */
export type DiagCompose = { total: number; ultimas: { modelo: string; herramientas: number; rasgos: string[] }[] }

export type Datos = {
  resumen: Resumen | null
  paneles: Record<string, PanelProyecto>
  mtimes: Record<string, number>
  leidoEn: string
  errores: Record<string, string>
}

export type Vista = { proyecto: string; pestana: Pestana }

/** `desde`: hora (ms) en que se puso `enCurso`; pasado el tiempo máximo, `enCurso` ya no vale. */
export type Recogida = { enCurso: boolean; desde: number; ultimaFin: string; ultimoError: string; sinProcesos: boolean }

export type Entorno = {
  carpetaDatos: string
  orquestadora: boolean
  falta: string
  ordenVigilar: string
  proyectos: { id: string; nombre: string; pulso: boolean }[]
}

/** Porcentajes del plan y hora ISO de reinicio de cada ventana (`''` si no consta). */
export type Limites = {
  cincoHoras: number | null
  sieteDias: number | null
  reinicioCincoHoras: string
  reinicioSieteDias: string
}

declare module 'claude-code' {
  interface PluginState {
    pulso: {
      datos: Shaped<Datos>
      vista: Shaped<Vista>
      recogida: Shaped<Recogida>
      entorno: Shaped<Entorno>
      limites: Shaped<Limites>
      novedades: Shaped<Novedad[]>
      diagCompose: Shaped<DiagCompose>
    }
  }
}
