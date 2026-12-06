"""Gasto de los runs del arnés de cinco roles, leído de los transcripts locales.

Un run es una carpeta `<transcripts>/*/*/subagents/workflows/wf_*/`: cada agente deja
`agent-*.jsonl` (su transcript), `agent-*.meta.json` (su etiqueta en `description`) y, a veces,
`agent-*.prefix.json` (de él sólo se cuentan los nombres de herramienta). Sólo lee; no imprime
contenido de mensajes: sumas, etiquetas, nombres de herramienta e ids de modelo.

Mismo patrón que `pulso_transcripts`: lectura por líneas, una línea a medias no cuenta, cada
respuesta se cuenta una vez (por `requestId` o `message.id`) y `<synthetic>` se ignora.
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from statistics import median

import pulso_transcripts as T

# $ por millón de tokens: p = entrada, c = lectura de caché. Escritura de caché = 1,25p y
# salida = 5p. Fuente: skill claude-api de Claude Code 2.1.334, consultada el 2026-12-03.
# La lectura de caché de Haiku es un SUPUESTO (la fuente no la da para esta familia).
PRECIOS = {
    'fable': (8.0, 0.20),
    'opus': (4.0, 0.20),
    'sonnet': (2.0, 0.10),
    'haiku': (0.10, 0.01),  # c: supuesto
}
ESCRITURA = 1.25
SALIDA = 5.0

# Rol por el prefijo de la etiqueta, en este orden (los auditores antes que sus roles).
ROLES = (('auditor-analisis', 'auditor-analisis'), ('auditor-plan', 'auditor-plan'),
         ('auditor-construccion', 'auditor-construccion'), ('analista', 'analista'),
         ('planificador', 'planificador'), ('constructor', 'constructor'), ('asesor', 'asesor'),
         ('cronista', 'cronista'), ('memoria', 'memoria'), ('construir:', 'ejecutor'),
         ('comprobador', 'comprobador'))
SIN_ETIQUETA = 'sin etiqueta'
RX_VUELTA = re.compile(r' v(\d+)(b?)$')

HUECO_S = 300           # pérdida de caché: hueco de más de 5 min desde el turno anterior,
CAIDA_LECTURA = 0.5     # lectura por debajo del 50 % de la del turno anterior
PESO_ESCRITURA = 0.4    # y escritura por encima del 40 % de la entrada total del turno
CATEGORIAS = ('espera', 'orden_larga_1p', 'orden_larga_2p', 'otra')
RX_ESPERA = re.compile(r'\bsleep\b|Start-Sleep|\buntil\b', re.IGNORECASE)
ORDENES = ('Bash', 'PowerShell')


def rol_de(etiqueta: str | None) -> str:
    if not etiqueta:
        return SIN_ETIQUETA
    return next((r for pref, r in ROLES if etiqueta.startswith(pref)), 'otro')


def vuelta_de(etiqueta: str | None) -> str | None:
    m = RX_VUELTA.search(etiqueta or '')
    return f'v{m.group(1)}{m.group(2)}' if m else None


def numero_vuelta(v: str | None) -> int | None:
    m = re.fullmatch(r'v(\d+)b?', v or '')
    return int(m.group(1)) if m else None


def coste(fam: str, entrada: int, escritura: int, salida: int, lectura: int) -> float:
    """Coste equivalente en $ de una respuesta (familias sin precio: 0)."""
    if fam not in PRECIOS:
        return 0.0
    p, c = PRECIOS[fam]
    return (entrada * p + escritura * ESCRITURA * p + salida * SALIDA * p + lectura * c) / 1e6


def categoria(herramienta: tuple[str, dict] | None) -> str:
    if not herramienta:
        return 'otra'
    nombre, entrada = herramienta
    if nombre not in ORDENES:
        return 'otra'
    orden = entrada.get('command') if isinstance(entrada.get('command'), str) else ''
    if RX_ESPERA.search(orden):
        return 'espera'
    return 'orden_larga_2p' if entrada.get('run_in_background') else 'orden_larga_1p'


def _etiqueta(ruta_jsonl: str) -> str | None:
    try:
        with open(ruta_jsonl[:-len('.jsonl')] + '.meta.json', encoding='utf-8') as f:
            d = json.load(f)
        e = d.get('description') if isinstance(d, dict) else None
        return e if isinstance(e, str) and e else None
    except (OSError, ValueError):
        return None


def _herramientas(ruta_jsonl: str) -> int | None:
    """Número de herramientas del prefijo (sólo se miran los nombres)."""
    try:
        with open(ruta_jsonl[:-len('.jsonl')] + '.prefix.json', encoding='utf-8') as f:
            d = json.load(f)
        nombres = (d.get('state') or {}).get('toolNames') if isinstance(d, dict) else None
        return len(nombres) if isinstance(nombres, list) else None
    except (OSError, ValueError, AttributeError):
        return None


def leer_agente(ruta: str) -> dict:
    """Respuestas deduplicadas de un agente, con lo justo para el coste y las pérdidas."""
    etiqueta = _etiqueta(ruta)
    ag = {'etiqueta': etiqueta or SIN_ETIQUETA, 'rol': rol_de(etiqueta), 'vuelta': vuelta_de(etiqueta),
          'herramientas': _herramientas(ruta), 'inicio': None, 'respuestas': [], 'ediciones': 0}
    vistos: dict[str, dict] = {}
    ultima_herr = None   # última herramienta pedida (nombre, entrada) hasta ahora
    ultima_t = None      # marca de la última línea de asistente
    with open(ruta, 'rb') as fh:
        for linea in fh:
            if not linea.endswith(b'\n'):
                break  # línea a medias
            if ag['inicio'] is None:
                m = T.RX_MARCA.search(linea)
                if m:
                    ag['inicio'] = T.marca(m.group(1))
            if b'"type":"assistant"' not in linea:
                continue
            try:
                d = json.loads(linea)
            except ValueError:
                continue
            if d.get('type') != 'assistant':
                continue
            msg = d.get('message') or {}
            t = T.marca(d.get('timestamp') or '')
            modelo = msg.get('model') or ''
            clave = d.get('requestId') or msg.get('id')
            if modelo and modelo != '<synthetic>' and clave and clave not in vistos:
                u = msg.get('usage') or {}
                r = {'t': t, 'modelo': modelo, 'fam': T.familia(modelo),
                     'entrada': int(u.get('input_tokens') or 0),
                     'escritura': int(u.get('cache_creation_input_tokens') or 0),
                     'salida': int(u.get('output_tokens') or 0),
                     'lectura': int(u.get('cache_read_input_tokens') or 0),
                     'hueco': (t - ultima_t) if t is not None and ultima_t is not None else None,
                     'herrAntes': ultima_herr}
                vistos[clave] = r
                ag['respuestas'].append(r)
            for b in msg.get('content') or []:
                if isinstance(b, dict) and b.get('type') == 'tool_use':
                    nombre = b.get('name') if isinstance(b.get('name'), str) else ''
                    ent = b.get('input') if isinstance(b.get('input'), dict) else {}
                    ultima_herr = (nombre, ent)
                    if nombre in T.EDICION:
                        ag['ediciones'] += 1
            if t is not None:
                ultima_t = t
    return ag


def perdidas(ag: dict) -> list[tuple[str, float]]:
    """(categoría, sobrecoste en $) de cada turno que pierde la caché."""
    rs = ag['respuestas']
    if len(rs) < 2:
        return []
    mediana = median(r['escritura'] for r in rs)
    res = []
    for prev, r in zip(rs, rs[1:]):
        total = r['entrada'] + r['escritura'] + r['lectura']
        if (r['hueco'] is not None and r['hueco'] > HUECO_S and r['lectura'] < CAIDA_LECTURA * prev['lectura']
                and total and r['escritura'] > PESO_ESCRITURA * total):
            p = PRECIOS.get(r['fam'], (0.0, 0.0))[0]
            res.append((categoria(r['herrAntes']), max(0.0, r['escritura'] - mediana) * ESCRITURA * p / 1e6))
    return res


def coste_agente(ag: dict) -> float:
    return sum(coste(r['fam'], r['entrada'], r['escritura'], r['salida'], r['lectura']) for r in ag['respuestas'])


def prefijo(ag: dict) -> int | None:
    if not ag['respuestas']:
        return None
    r = ag['respuestas'][0]
    return r['entrada'] + r['escritura'] + r['lectura']


def listar_runs(base: str) -> list[tuple[str, str]]:
    """(id, carpeta) de cada run bajo `base`, ordenados por id."""
    res = []
    try:
        proyectos = [e for e in os.scandir(base) if e.is_dir(follow_symlinks=False)]
    except OSError:
        return res
    for p in proyectos:
        try:
            sesiones = [e for e in os.scandir(p.path) if e.is_dir(follow_symlinks=False)]
        except OSError:
            continue
        for s in sesiones:
            wf = os.path.join(s.path, 'subagents', 'workflows')
            try:
                runs = [e for e in os.scandir(wf) if e.is_dir(follow_symlinks=False) and e.name.startswith('wf_')]
            except OSError:
                continue
            res += [(r.name, r.path) for r in runs]
    return sorted(res)


def _agentes_de(carpeta: str) -> list[str]:
    try:
        return sorted(e.path for e in os.scandir(carpeta)
                      if e.is_file() and e.name.startswith('agent-') and e.name.endswith('.jsonl'))
    except OSError:
        return []


def _mtime_max(rutas: list[str]) -> float:
    m = 0.0
    for r in rutas:
        try:
            m = max(m, os.stat(r).st_mtime)
        except OSError:
            pass
    return m


def _vacio() -> dict:
    return {'agentes': 0, 'coste': 0.0, 'porRol': {}, 'porVuelta': {}, 'perdidas': {}, '_prefijos': {},
            '_herramientas': {}}


def _sumar(acc: dict, ag: dict) -> None:
    c = coste_agente(ag)
    acc['agentes'] += 1
    acc['coste'] += c
    rol = acc['porRol'].setdefault(ag['rol'], {'agentes': 0, 'coste': 0.0, 'turnos': 0, 'prefijoMediana': None,
                                              'ediciones': 0, 'herramientas': None, 'vueltaMax': None,
                                              'perdidas': {'n': 0, 'sobrecoste': 0.0}})
    rol['agentes'] += 1
    rol['coste'] += c
    rol['turnos'] += len(ag['respuestas'])
    rol['ediciones'] += ag['ediciones']
    n = numero_vuelta(ag['vuelta'])
    if n is not None:
        rol['vueltaMax'] = n if rol['vueltaMax'] is None else max(rol['vueltaMax'], n)
    pre = prefijo(ag)
    if pre is not None:
        acc['_prefijos'].setdefault(ag['rol'], []).append(pre)
    if ag['herramientas'] is not None:
        acc['_herramientas'].setdefault(ag['rol'], []).append(ag['herramientas'])
    if ag['vuelta']:
        acc['porVuelta'][ag['vuelta']] = acc['porVuelta'].get(ag['vuelta'], 0.0) + c
    for cat, extra in perdidas(ag):
        p = acc['perdidas'].setdefault(cat, {'n': 0, 'sobrecoste': 0.0})
        p['n'] += 1
        p['sobrecoste'] += extra
        rol['perdidas']['n'] += 1
        rol['perdidas']['sobrecoste'] += extra


def _cerrar(acc: dict) -> dict:
    for rol, v in acc['porRol'].items():
        pre = acc['_prefijos'].get(rol)
        v['prefijoMediana'] = median(pre) if pre else None
        h = acc['_herramientas'].get(rol)
        v['herramientas'] = median(h) if h else None
    del acc['_prefijos'], acc['_herramientas']
    return acc


def gasto_run(carpeta: str, rid: str | None = None) -> tuple[dict, list[dict]]:
    agentes = [leer_agente(r) for r in _agentes_de(carpeta)]
    acc = _vacio()
    for ag in agentes:
        _sumar(acc, ag)
    inicios = [a['inicio'] for a in agentes if a['inicio'] is not None]
    run = {'id': rid or os.path.basename(carpeta), 'inicio': _iso(min(inicios)) if inicios else ''}
    run.update(_cerrar(acc))
    return run, agentes


def _iso(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def gasto(base: str, run: str | None = None, desde: str | None = None, antes: str | None = None) -> dict:
    """{runs: [...], total: {...}}. `run`: id exacto o prefijo; `desde`: AAAA-MM-DD (UTC) del inicio;
    `antes`: AAAA-MM-DDTHH:MM:SSZ (UTC), sólo los runs que empiezan estrictamente antes."""
    runs, total = [], _vacio()
    for rid, carpeta in listar_runs(base):
        if run and rid != run and not rid.startswith(run):
            continue
        rutas = _agentes_de(carpeta)
        if not rutas:
            continue
        if desde and _iso(_mtime_max(rutas))[:10] < desde:
            continue  # todo el run es anterior a `desde` (el inicio nunca es posterior al mtime)
        r, agentes = gasto_run(carpeta, rid)
        if desde and (not r['inicio'] or r['inicio'][:10] < desde):
            continue
        if antes and (not r['inicio'] or r['inicio'] >= antes):
            continue
        runs.append(r)
        for ag in agentes:
            _sumar(total, ag)
    runs.sort(key=lambda r: (r['inicio'], r['id']))
    total = _cerrar(total)
    total['runs'] = len(runs)
    return {'runs': runs, 'total': total}


def _redondear(x):
    if isinstance(x, float):
        return round(x, 4)
    if isinstance(x, dict):
        return {k: _redondear(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_redondear(v) for v in x]
    return x


def a_json(res: dict) -> str:
    return json.dumps(_redondear(res), ensure_ascii=False, indent=1)


def _bloque(r: dict, cabecera: str) -> list[str]:
    lin = [cabecera]
    c = r['coste'] or 0.0
    for rol, v in sorted(r['porRol'].items(), key=lambda kv: -kv[1]['coste']):
        pct = 100 * v['coste'] / c if c else 0.0
        pre = '' if v['prefijoMediana'] is None else f'{v["prefijoMediana"]:.0f}'
        lin.append(f'  {rol:<22} {v["agentes"]:>3} ag  ${v["coste"]:>9.2f}  {pct:5.1f} %  '
                   f'{v["turnos"]:>5} turnos  prefijo {pre:>7}  {v["ediciones"]:>4} ediciones')
    if r['porVuelta']:
        lin.append('  vueltas: ' + ', '.join(f'{k} ${v:.2f}' for k, v in sorted(r['porVuelta'].items())))
    if r['perdidas']:
        lin.append('  pérdidas de caché: ' + ', '.join(
            f'{k} {v["n"]} (${v["sobrecoste"]:.2f})' for k, v in sorted(r['perdidas'].items())))
    return lin


def a_texto(res: dict) -> str:
    lin = []
    for r in res['runs']:
        lin += _bloque(r, f'{r["id"]}  {r["inicio"]}  {r["agentes"]} agentes  ${r["coste"]:.2f}')
    t = res['total']
    lin += _bloque(t, f'TOTAL  {t["runs"]} runs  {t["agentes"]} agentes  ${t["coste"]:.2f}')
    return '\n'.join(lin)


SIN_BASE = ('otro', SIN_ETIQUETA)


def buscar_run(base: str, wf: str) -> list[tuple[str, str]]:
    todos = [(i, c) for i, c in listar_runs(base) if _agentes_de(c)]
    exactos = [x for x in todos if x[0] == wf]
    return exactos or [x for x in todos if x[0].startswith(wf)]


def _num(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _num_o_nada(d: dict, k: str) -> bool:
    return d.get(k) is None or _num(d[k])


def _forma_base(d) -> str | None:
    """Lo que falta para que `comparar` pueda leer `d`, o None si tiene la forma de gasto --json."""
    if not (isinstance(d, dict) and isinstance(d.get('runs'), list) and isinstance(d.get('total'), dict)
            and isinstance(d['total'].get('porRol'), dict)):
        return 'faltan runs o total.porRol'
    for i, r in enumerate(d['runs']):
        if not (isinstance(r, dict) and _num(r.get('coste')) and isinstance(r.get('porRol'), dict)
                and (r.get('porVuelta') is None or isinstance(r['porVuelta'], dict))):
            return f'runs[{i}] no es un run con coste, porRol y porVuelta'
        for rol, v in r['porRol'].items():
            if not (isinstance(v, dict) and _num_o_nada(v, 'vueltaMax')):
                return f'runs[{i}].porRol.{rol} no es un rol de gasto'
    for rol, v in d['total']['porRol'].items():
        if not (isinstance(v, dict) and all(_num(v.get(k)) for k in ('agentes', 'coste', 'turnos'))
                and _num_o_nada(v, 'prefijoMediana')):
            return f'total.porRol.{rol} no es un rol de gasto con agentes, coste y turnos'
        p = v.get('perdidas')
        if not (p is None or (isinstance(p, dict) and _num(p.get('n')) and _num(p.get('sobrecoste')))):
            return f'total.porRol.{rol}.perdidas no tiene n y sobrecoste'
    return None


def leer_base(ruta: str) -> dict:
    with open(ruta, encoding='utf-8') as f:
        d = json.load(f)
    falta = _forma_base(d)
    if falta:
        raise ValueError(f'no es una salida de gasto --json ({falta})')
    return d


def _metrica(run, base) -> dict:
    pct = 100 * (run - base) / base if run is not None and base else None
    return {'run': run, 'base': base, 'pct': pct}


def _div(a, b):
    return a / b if a is not None and b else None


def _vueltas_run(r: dict):
    ns = [n for n in (numero_vuelta(k) for k in (r.get('porVuelta') or {})) if n is not None]
    return max(ns) if ns else None


def comparar(run: dict, base: dict) -> dict:
    t = base['total']
    con = [r for r in base['runs'] if 'constructor' in (r.get('porRol') or {})]
    vb = [v for v in (_vueltas_run(r) for r in con) if v is not None]
    res = {'run': {'id': run['id'], 'inicio': run['inicio'], 'agentes': run['agentes']},
           'base': {'runs': t.get('runs', len(base['runs'])), 'agentes': t.get('agentes'),
                    'coste': t.get('coste'), 'runsConstructor': len(con)},
           'resumen': {'coste': _metrica(run['coste'], median([r['coste'] for r in con]) if con else None),
                       'vueltas': _metrica(_vueltas_run(run), median(vb) if vb else None)},
           'porRol': {}}
    for rol, v in sorted(run['porRol'].items(), key=lambda kv: -kv[1]['coste']):
        b = None if rol in SIN_BASE else t['porRol'].get(rol)
        vbr = []
        if b:
            vbr = [x['porRol'][rol]['vueltaMax'] for x in base['runs']
                   if rol in (x.get('porRol') or {}) and x['porRol'][rol].get('vueltaMax') is not None]
        pr = v.get('perdidas') or {'n': 0, 'sobrecoste': 0.0}
        pb = b.get('perdidas') if b else None
        res['porRol'][rol] = {
            'agentes': v['agentes'], 'coste': v['coste'],
            'prefijo': _metrica(v['prefijoMediana'], b.get('prefijoMediana') if b else None),
            'costeTurno': _metrica(_div(v['coste'], v['turnos']), _div(b['coste'], b['turnos']) if b else None),
            'costeAgente': _metrica(_div(v['coste'], v['agentes']), _div(b['coste'], b['agentes']) if b else None),
            'vueltas': _metrica(v.get('vueltaMax'), median(vbr) if vbr else None),
            'perdidasAgente': _metrica(_div(pr['n'], v['agentes']), _div(pb['n'], b['agentes']) if pb else None),
            'sobrecosteAgente': _metrica(_div(pr['sobrecoste'], v['agentes']),
                                         _div(pb['sobrecoste'], b['agentes']) if pb else None)}
    return res


def _par(m: dict, fmt: str) -> str:
    def f(x):
        return '—' if x is None else format(x, fmt)
    s = f'{f(m["run"])}/{f(m["base"])}'
    if m['pct'] is not None:
        s += f' ({m["pct"]:+.1f} %)'
    return s


def a_texto_comparar(c: dict) -> str:
    r, b, rs = c['run'], c['base'], c['resumen']
    lin = [f'COMPARAR {r["id"]}  {r["inicio"]}  {r["agentes"]} agentes  base: {b["runs"]} runs, '
           f'{b["runsConstructor"]} con constructor',
           f'  run (run/base): coste ${_par(rs["coste"], ".2f")}  vueltas {_par(rs["vueltas"], "g")}']
    for rol, v in c['porRol'].items():
        lin.append(f'  {rol:<22} {v["agentes"]:>3} ag  prefijo {_par(v["prefijo"], ".0f")}  '
                   f'$/turno {_par(v["costeTurno"], ".4f")}  $/agente {_par(v["costeAgente"], ".2f")}  '
                   f'vueltas {_par(v["vueltas"], "g")}  pérdidas/ag {_par(v["perdidasAgente"], ".2f")}  '
                   f'sobrecoste/ag {_par(v["sobrecosteAgente"], ".2f")}')
    return '\n'.join(lin)
