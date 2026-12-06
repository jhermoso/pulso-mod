"""Lectura incremental de los transcripts locales de Claude Code.

Cada fichero se lee sólo desde el desplazamiento guardado, en binario y hasta el
último salto de línea completo. Sólo se pasan por `json.loads` las líneas que
hacen falta (asistente, título y, hasta tener el objetivo, usuario).
"""

from __future__ import annotations

import json
import os
import re
import time
import unicodedata
from datetime import datetime, timezone

RX_MARCA = re.compile(rb'"timestamp":"([^"]+)"')
RX_CWD = re.compile(rb'"cwd":"((?:[^"\\]|\\.)*)"')
RX_RAMA = re.compile(rb'"gitBranch":"((?:[^"\\]|\\.)*)"')
EDICION = {'Edit', 'Write', 'MultiEdit', 'NotebookEdit'}
FAMILIAS = ('haiku', 'sonnet', 'opus', 'fable')
ESFUERZOS = ('low', 'medium', 'high', 'xhigh', 'max')
CAMPOS_CACHE = 2  # versión del formato de la caché (no se sube: obligaría a releer todo en frío)
RX_VERSION = re.compile(r'^\d+\.\d+\.\d+$')
VERSIONES_MAX = 20


def norm(ruta: str) -> str:
    return ruta.replace('\\', '/').rstrip('/').lower()


def familia(modelo: str) -> str:
    m = (modelo or '').lower()
    return next((f for f in FAMILIAS if f in m), 'otro')


def desajuste(dominante: str, esperada: str | None) -> str | None:
    """`caro` si el modelo dominante está por encima del que pide el baremo, `corto` si por debajo."""
    if not esperada or dominante not in FAMILIAS or esperada not in FAMILIAS:
        return None
    a, b = FAMILIAS.index(dominante), FAMILIAS.index(esperada)
    return 'caro' if a > b else 'corto' if a < b else None


def marca(s: bytes | str) -> float | None:
    try:
        if isinstance(s, bytes):
            s = s.decode()
        return datetime.fromisoformat(s.replace('Z', '+00:00')).timestamp()
    except Exception:
        return None


def raices(p: dict) -> list[str]:
    return [norm(p['repo'])] + [norm(x) for x in p.get('otrosCheckouts') or []]


def normalizar_sesion(nombre: str) -> str:
    s = unicodedata.normalize('NFKD', nombre or '')
    s = ''.join(c for c in s if not unicodedata.combining(c)).lower()
    s = re.sub(r'[^a-z0-9-]', '-', s)
    s = re.sub(r'-{2,}', '-', s).strip('-')[:40].strip('-')
    return s or 'sesion'


def _relativa(c: str, r: str) -> str:
    """`c` relativa a la raíz `r` (ya normalizadas), sin el `.claude/worktrees/<x>/` del principio."""
    rel = c[len(r) + 1:] if c != r else ''
    m = re.match(r'\.claude/worktrees/[^/]+/?', rel)
    return rel[m.end():] if m else rel


def _sub(p: dict) -> str:
    return (p.get('subcarpeta') or '').replace('\\', '/').strip('/').lower()


def _dentro(rel: str, sub: str) -> bool:
    return bool(sub) and (rel == sub or rel.startswith(sub + '/'))


def atribuir(cwd: str | None, proyectos: list[dict], ficheros=(), pista: str | None = None) -> str | None:
    """Proyecto de un directorio de trabajo.

    1. Candidatos: los proyectos con la raíz (repo u otrosCheckouts) más larga que contiene el cwd.
    2. Si el cwd cae en la subcarpeta de alguno, gana el de subcarpeta más larga.
    3. Con un solo candidato: él si no tiene subcarpeta; si la tiene (y el cwd está fuera), ninguno.
    4. Con varios: la pista (informe de la sesión), después la mayoría de los ficheros editados
       bajo la raíz que caen en la subcarpeta de uno, después el primero sin subcarpeta.
    """
    if not cwd:
        return None
    c = norm(cwd)
    largo, raiz, cands = -1, '', []
    for p in proyectos:
        rs = [r for r in raices(p) if c == r or c.startswith(r + '/')]
        if not rs:
            continue
        r = max(rs, key=len)
        if len(r) > largo:
            largo, raiz, cands = len(r), r, [p]
        elif len(r) == largo:
            cands.append(p)
    if not cands:
        return None
    rel = _relativa(c, raiz)
    dentro = [p for p in cands if _dentro(rel, _sub(p))]
    if dentro:
        return max(dentro, key=lambda p: len(_sub(p)))['id']  # a igualdad, el primero
    if len(cands) == 1:
        return None if _sub(cands[0]) else cands[0]['id']
    if pista and any(p['id'] == pista for p in cands):
        return pista
    total, n = 0, {p['id']: 0 for p in cands}
    for f in ficheros or ():
        if not isinstance(f, str):
            continue
        fn = norm(f)
        if fn != raiz and not fn.startswith(raiz + '/'):
            continue
        total += 1
        rf = _relativa(fn, raiz)
        for p in cands:
            if _dentro(rf, _sub(p)):
                n[p['id']] += 1
    ganadores = [p for p in cands if _sub(p) and n[p['id']] > 0 and 2 * n[p['id']] > total]
    if ganadores:
        return max(ganadores, key=lambda p: (n[p['id']], len(_sub(p))))['id']
    return next((p['id'] for p in cands if not _sub(p)), None)


def _clave_version(v: str) -> tuple[int, int, int]:
    a, b, c = v.split('.')
    return int(a), int(b), int(c)


def fusionar_versiones(lista: list[str], nueva: str) -> list[str]:
    """Una versión por menor (a.b), la de parche más alto; en orden numérico y como mucho las 20 últimas."""
    por_menor: dict[tuple[int, int], str] = {}
    for v in list(lista) + [nueva]:
        if not isinstance(v, str) or not RX_VERSION.match(v):
            continue
        k = _clave_version(v)
        previa = por_menor.get(k[:2])
        if previa is None or _clave_version(previa) < k:
            por_menor[k[:2]] = v
    return sorted(por_menor.values(), key=_clave_version)[-VERSIONES_MAX:]


def _vacia(ruta: str, madre: str, sub: bool) -> dict:
    return {'v': CAMPOS_CACHE, 'size': 0, 'mtimeNs': 0, 'offset': 0, 'madre': madre, 'sub': sub,
            'cwd': None, 'titulo': None, 'objetivo': None, 'rama': None, 'primera': None, 'ultima': None,
            'seg': 0.0, 'ultAct': None, 'pausa': None, 'dias': {}, 'modelos': {}, 'esfuerzos': {},
            'ficheros': [], 'reqs': [], 'versiones': [], 'respaldos': 0, 'respaldosParcial': False}


def _texto_usuario(d: dict) -> str | None:
    if d.get('isMeta'):
        return None
    c = (d.get('message') or {}).get('content')
    if isinstance(c, list):
        c = next((b.get('text') for b in c if isinstance(b, dict) and b.get('type') == 'text'), None)
    if not isinstance(c, str):
        return None
    c = c.strip()
    if not c or c.startswith('<'):
        return None
    return ' '.join(c.split())[:160]


def leer_fichero(ruta: str, e: dict, pausa_s: float) -> int:
    """Lee lo nuevo de un transcript y actualiza su entrada de caché. Devuelve bytes leídos."""
    leidos = 0
    if 'respaldos' not in e:  # entrada de una versión anterior: lo ya leído no se relee (D12)
        e['respaldos'] = 0
        e['respaldosParcial'] = True
    e.setdefault('versiones', [])
    vistos = set(e['reqs'])
    nuevos: list[str] = []
    ficheros = set(e['ficheros'])
    with open(ruta, 'rb') as fh:
        fh.seek(e['offset'])
        pos = e['offset']
        for linea in fh:
            if not linea.endswith(b'\n'):
                break  # línea a medias: se lee en la próxima recogida
            pos += len(linea)
            leidos += len(linea)
            if e['cwd'] is None:
                m = RX_CWD.search(linea)
                if m:
                    try:
                        e['cwd'] = json.loads(b'"' + m.group(1) + b'"')
                    except Exception:
                        pass

            m = RX_MARCA.search(linea)
            t = marca(m.group(1)) if m else None
            if t is not None:
                if e['primera'] is None or t < e['primera']:
                    e['primera'] = t
                if e['ultima'] is None or t > e['ultima']:
                    e['ultima'] = t
                if not e['sub']:
                    prev = e['ultAct']
                    if prev is not None and 0 < t - prev <= pausa_s:
                        e['seg'] += t - prev
                    if prev is None or t > prev:
                        e['ultAct'] = t
            if b'"type":"custom-title"' in linea:
                try:
                    titulo = json.loads(linea).get('customTitle')
                    if titulo:
                        e['titulo'] = titulo
                except Exception:
                    pass
                continue
            if b'"type":"user"' in linea and e['objetivo'] is None and not e['sub']:
                try:
                    e['objetivo'] = _texto_usuario(json.loads(linea))
                except Exception:
                    pass
                continue
            if b'"type":"assistant"' not in linea:
                continue
            try:
                d = json.loads(linea)
            except Exception:
                continue
            if d.get('type') != 'assistant':
                continue
            ver = d.get('version')  # sólo el campo de primer nivel, nunca lo que haya en los bytes
            if isinstance(ver, str) and RX_VERSION.match(ver) and ver not in e['versiones']:
                e['versiones'] = fusionar_versiones(e['versiones'], ver)
            msg = d.get('message') or {}
            for b in msg.get('content') or []:
                if isinstance(b, dict) and b.get('type') == 'tool_use' and b.get('name') in EDICION:
                    fp = (b.get('input') or {}).get('file_path') or (b.get('input') or {}).get('notebook_path')
                    if isinstance(fp, str):
                        ficheros.add(fp)
            rama = d.get('gitBranch')
            if isinstance(rama, str) and rama:
                e['rama'] = rama
            modelo = msg.get('model') or ''
            if modelo == '<synthetic>' or not modelo:
                continue
            req = d.get('requestId') or msg.get('id')
            if not req or req in vistos:
                continue
            vistos.add(req)
            nuevos.append(req)
            if not e['sub']:
                pedido = d.get('requestedModel')  # primer nivel: el modelo que se pidió
                if not isinstance(pedido, str) or not pedido:
                    e['respaldosParcial'] = True  # CLI sin el campo (anterior a 2.1.295): sin medir
                elif pedido != modelo:
                    e['respaldos'] += 1  # respondió otro: respaldo del motor
            u = msg.get('usage') or {}
            fila = [int(u.get('output_tokens') or 0), int(u.get('input_tokens') or 0),
                    int(u.get('cache_read_input_tokens') or 0), 1]
            dia = (d.get('timestamp') or '')[:10]
            por_dia = e['dias'].setdefault(dia, {}).setdefault(modelo, [0, 0, 0, 0])
            total = e['modelos'].setdefault(modelo, [0, 0, 0, 0])
            for i in range(4):
                por_dia[i] += fila[i]
                total[i] += fila[i]
            esf = d.get('effort') if isinstance(d.get('effort'), str) else d.get('perTurnEffort')
            esf = esf if isinstance(esf, str) and esf else 'sin_dato'
            e['esfuerzos'][esf] = e['esfuerzos'].get(esf, 0) + 1
        e['offset'] = pos
    e['reqs'] = (e['reqs'] + nuevos)[-200:]
    e['ficheros'] = sorted(ficheros)
    return leidos


def listar(base: str) -> list[tuple[str, str, bool]]:
    """(ruta, id de la sesión madre, es subagente) de cada transcript bajo `base`."""
    res: list[tuple[str, str, bool]] = []
    try:
        carpetas = list(os.scandir(base))
    except OSError:
        return res
    for c in carpetas:
        if not c.is_dir(follow_symlinks=False):
            continue
        try:
            hijos = list(os.scandir(c.path))
        except OSError:
            continue
        for h in hijos:
            if h.is_file(follow_symlinks=False) and h.name.endswith('.jsonl'):
                res.append((h.path, h.name[:-6], False))
            elif h.is_dir(follow_symlinks=False):
                sub = os.path.join(h.path, 'subagents')
                if os.path.isdir(sub):
                    for raiz, _, nombres in os.walk(sub):
                        for n in nombres:
                            if n.startswith('agent-') and n.endswith('.jsonl'):
                                res.append((os.path.join(raiz, n), h.name, True))
    return res


def leer_transcripts(cfg: dict, cache: dict, ahora: float, guardar=None, cada_s: float = 20.0,
                     pistas: dict | None = None) -> dict:
    """Recorre los transcripts, actualiza `cache` (por ruta) y devuelve las sesiones agregadas,
    los ids de modelo vistos (`modelos`) y las versiones de Claude Code (`versiones`).

    Si se pasa `guardar`, se llama cada `cada_s` segundos entre fichero y fichero, para que una
    recogida en frío que se corte (tiempo máximo agotado, proceso matado) no pierda lo ya leído.
    Entre fichero y fichero cada entrada de la caché es coherente: offset y totales van juntos.
    `pistas` es {sessionId: proyecto} de los informes que la propia sesión escribió (desempate).
    """
    pistas = pistas or {}
    ultimo_guardado = time.monotonic()

    def quiza_guardar():
        nonlocal ultimo_guardado
        if guardar is not None and time.monotonic() - ultimo_guardado >= cada_s:
            guardar()
            ultimo_guardado = time.monotonic()

    base = os.path.expanduser(cfg.get('transcripts') or '~/.claude/projects')
    proyectos = cfg['proyectos']
    umbrales = cfg.get('umbrales', {})
    pausa_s = float(umbrales.get('pausaMinutos', 5)) * 60
    dias_costes = int(umbrales.get('diasCostes', 30))
    orqs = cfg.get('orquestadoras') or []
    # Orquestadora por título; por cwd sólo las entradas sin título (en una carpeta trabajan varias sesiones).
    titulos_orq = {o.get('titulo') for o in orqs if isinstance(o, dict) and o.get('titulo')}
    cwds_orq = {norm(o['cwd']) for o in orqs if isinstance(o, dict) and o.get('cwd') and not o.get('titulo')}
    asignaciones = [a for a in (cfg.get('asignaciones') or [])]
    ficheros = listar(base)
    vivos = {r for r, _, _ in ficheros}
    for r in list(cache):
        if r not in vivos:
            del cache[r]

    def stat(r: str):
        try:
            return os.stat(r)
        except OSError:
            return None

    # 1) principales: hace falta su cwd y su título para atribuir
    principales = [(r, s) for r, s, sub in ficheros if not sub]
    bytes_leidos: dict[str, int] = {}
    madres: dict[str, dict] = {}
    for r, sid in principales:
        st = stat(r)
        if st is None:
            continue
        e = cache.get(r)
        if (e is None or e.get('v') != CAMPOS_CACHE or st.st_size < e['offset'] or st.st_mtime_ns < e['mtimeNs']
                or e.get('pausa') != pausa_s):
            e = cache[r] = _vacia(r, sid, False)
            e['pausa'] = pausa_s
        madres[sid] = e
        if e['cwd'] is None or (st.st_size != e['size'] or st.st_mtime_ns != e['mtimeNs']):
            bytes_leidos[sid] = bytes_leidos.get(sid, 0) + _leer_si(r, e, st, pausa_s)
            quiza_guardar()

    def destino(e: dict, fich) -> tuple[str, str | None, int | None]:
        """(clase, proyecto, índice de la asignación): asignaciones, orquestadoras, atribución."""
        sid = e.get('madre') or ''
        for i, a in enumerate(asignaciones):
            if not isinstance(a, dict):
                continue
            if (a.get('id') and sid.startswith(a['id'])) or (a.get('titulo') and e.get('titulo') == a['titulo']):
                d = a.get('destino')
                if d == 'orquestadoras':
                    return 'orquestadora', None, i
                if d == 'sinProyecto':
                    return 'sinProyecto', None, i
                return 'proyecto', d, i
        if e.get('titulo') in titulos_orq:
            return 'orquestadora', None, None
        if e.get('cwd') and norm(e['cwd']) in cwds_orq:
            return 'orquestadora', None, None
        p = atribuir(e.get('cwd'), proyectos, fich, pistas.get(sid))
        return ('proyecto', p, None) if p else ('sinProyecto', None, None)

    # La clase la decide el paso 2 con la madre; el paso 3 la conserva (hallazgo 9).
    clases: dict[str, tuple[str, str | None, int | None]] = {}

    def clase_madre(sid: str) -> tuple[str, str | None, int | None]:
        if sid not in clases:
            m = madres[sid]
            clases[sid] = destino(m, m.get('ficheros') or [])
        return clases[sid]

    # 2) subagentes, con su madre
    hijos: dict[str, list[dict]] = {}
    for r, sid, sub in ficheros:
        if not sub:
            continue
        st = stat(r)
        if st is None:
            continue
        madre = madres.get(sid)
        e = cache.get(r)
        if e is None or e.get('v') != CAMPOS_CACHE or st.st_size < e['offset'] or st.st_mtime_ns < e['mtimeNs']:
            e = cache[r] = _vacia(r, sid, True)
        clase = clase_madre(sid)[0] if madre is not None else None
        if clase == 'sinProyecto':
            hijos.setdefault(sid, []).append(e)  # de una sesión sin proyecto: se cuenta, no se lee
            continue
        if st.st_size != e['size'] or st.st_mtime_ns != e['mtimeNs']:
            bytes_leidos[sid] = bytes_leidos.get(sid, 0) + _leer_si(r, e, st, pausa_s)
            quiza_guardar()
        hijos.setdefault(sid, []).append(e)

    # 3) agregar por sesión
    dia_min = datetime.fromtimestamp(ahora - (dias_costes + 1) * 86400, timezone.utc).strftime('%Y-%m-%d')
    sesiones: dict[str, dict] = {}
    ids = set(madres) | set(hijos)
    for sid in ids:
        m = madres.get(sid)
        subs = hijos.get(sid, [])
        ref = m if m is not None else (subs[0] if subs else None)
        if ref is None:
            continue
        if ref.get('cwd') is None:
            ref = next((s for s in subs if s.get('cwd')), ref)
        union = set(m.get('ficheros') or []) if m else set()
        for x in subs:
            union.update(x.get('ficheros') or [])
        if m is not None:
            clase, pid, asig = clase_madre(sid)
            if clase == 'proyecto' and asig is None and subs:
                # Con los ficheros de los subagentes: puede cambiar de proyecto, pero un None no
                # deshace el del paso 2 (los subagentes ya se leyeron y su gasto cuenta).
                otro = atribuir(ref.get('cwd'), proyectos, sorted(union), pistas.get(sid))
                if otro:
                    pid = otro
        else:
            clase, pid, asig = destino(ref, sorted(union))
        if m is None:
            respaldos = 0
        else:
            parcial = m.get('respaldosParcial', 'respaldos' not in m)
            r_m = m.get('respaldos') or 0
            respaldos = r_m if (r_m > 0 or not parcial) else None
        s = {'id': sid, 'clase': clase, 'proyecto': pid, 'asignacion': asig, 'respaldos': respaldos,
             'cwd': ref.get('cwd'),
             'titulo': m.get('titulo') if m else None, 'objetivo': m.get('objetivo') if m else None,
             'rama': (m or ref).get('rama'), 'inicio': None, 'ultima': None,
             'horas': round((m['seg'] if m else 0) / 3600, 2), 'principal': {}, 'subagentes_mod': {},
             'esfuerzos': {}, 'dias': {}, 'ficheros': set(), 'transcripts': (1 if m else 0) + len(subs),
             'subagentes': len(subs), 'bytesLeidos': bytes_leidos.get(sid, 0)}
        for e, clave in ([(m, 'principal')] if m else []) + [(x, 'subagentes_mod') for x in subs]:
            if e.get('primera') and (s['inicio'] is None or e['primera'] < s['inicio']):
                s['inicio'] = e['primera']
            if e.get('ultima') and (s['ultima'] is None or e['ultima'] > s['ultima']):
                s['ultima'] = e['ultima']
            for mod, v in e['modelos'].items():
                t = s[clave].setdefault(mod, [0, 0, 0, 0])
                for i in range(4):
                    t[i] += v[i]
            for k, v in e['esfuerzos'].items():
                s['esfuerzos'][k] = s['esfuerzos'].get(k, 0) + v
            for dia, porm in e['dias'].items():
                if dia < dia_min:
                    continue
                for mod, v in porm.items():
                    t = s['dias'].setdefault(dia, {}).setdefault(mod, [0, 0, 0, 0])
                    for i in range(4):
                        t[i] += v[i]
            s['ficheros'].update(e['ficheros'])
        s['ficheros'] = len(s['ficheros'])
        por_fam: dict[str, int] = {}
        for mod, v in s['principal'].items():
            por_fam[familia(mod)] = por_fam.get(familia(mod), 0) + v[0]
        s['modelo_dominante'] = max(por_fam, key=por_fam.get) if por_fam else None
        sesiones[sid] = s

    # Recorte de la caché: los días viejos ya no hacen falta.
    modelos: set[str] = set()
    versiones: set[str] = set()
    for e in cache.values():
        for dia in [d for d in e['dias'] if d < dia_min]:
            del e['dias'][dia]
        modelos.update(e.get('modelos') or {})
        versiones.update(v for v in (e.get('versiones') or []) if isinstance(v, str) and RX_VERSION.match(v))
    # `modelos` va sin filtrar: lo filtra la guarda de versiones con su patrón cerrado.
    return {'sesiones': sesiones, 'modelos': sorted(modelos), 'versiones': sorted(versiones, key=_clave_version)}


def _leer_si(ruta: str, e: dict, st: os.stat_result, pausa_s: float) -> int:
    try:
        n = leer_fichero(ruta, e, pausa_s)
    except OSError:
        return 0
    e['size'], e['mtimeNs'] = st.st_size, st.st_mtime_ns
    return n
