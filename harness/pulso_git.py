"""Lectura de git para el harness de pulso: sólo lectura, sin red.

Todas las llamadas pasan por `git()`, que sólo admite subórdenes de lectura y
añade `--no-optional-locks`, `GIT_TERMINAL_PROMPT=0` y un tiempo máximo.
"""

from __future__ import annotations

import ctypes
import os
import re
import shutil
import stat
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

# Subórdenes permitidas. Cualquier otra (fetch, pull, checkout, switch, reset,
# gc, commit, worktree add/remove/prune, update-ref, config...) lanza ValueError.
PERMITIDAS = {
    'for-each-ref', 'cat-file', 'ls-tree', 'log', 'rev-list', 'rev-parse',
    'status', 'diff', 'show', 'symbolic-ref', 'version', 'worktree',
}
LLAMADAS: list[list[str]] = []  # registro de llamadas (lo usan las pruebas)
TIEMPO_MAXIMO = 30


def git(repo: str | None, *args: str, entrada: bytes | None = None,
        timeout: float = TIEMPO_MAXIMO) -> subprocess.CompletedProcess:
    """Ejecuta git en `repo` sólo para leer. Devuelve el proceso completado (bytes)."""
    if not args:
        raise ValueError('git sin suborden')
    sub = args[0]
    if sub not in PERMITIDAS:
        raise ValueError(f'git {sub}: suborden no permitida (el harness sólo lee)')
    if sub == 'worktree' and (len(args) < 2 or args[1] != 'list'):
        raise ValueError('git worktree: sólo se admite «list»')
    cmd = ['git', '--no-optional-locks']
    if repo is not None:
        cmd += ['-C', repo]
    cmd += list(args)
    LLAMADAS.append(cmd)
    env = dict(os.environ, GIT_TERMINAL_PROMPT='0', GIT_OPTIONAL_LOCKS='0', LC_ALL='C')
    banderas = 0x08000000 if sys.platform == 'win32' else 0  # CREATE_NO_WINDOW
    return subprocess.run(cmd, input=entrada, capture_output=True, timeout=timeout,
                          env=env, creationflags=banderas)


def git_texto(repo: str, *args: str, timeout: float = TIEMPO_MAXIMO) -> str:
    r = git(repo, *args, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(f'git {" ".join(args[:2])}: {r.stderr.decode("utf-8", "replace").strip()[:200]}')
    return r.stdout.decode('utf-8', 'replace')


_VERSION: tuple[int, int] | None = None


def version_git() -> tuple[int, int]:
    global _VERSION
    if _VERSION is None:
        try:
            salida = git(None, 'version', timeout=10).stdout.decode()
            m = re.search(r'(\d+)\.(\d+)', salida)
            _VERSION = (int(m.group(1)), int(m.group(2))) if m else (0, 0)
        except Exception:
            _VERSION = (0, 0)
    return _VERSION


def norm(ruta: str) -> str:
    return ruta.replace('\\', '/').rstrip('/').lower()


# ---------------------------------------------------------------- utilidades

def cat_file(repo: str, specs: list[str]) -> dict[str, bytes | None]:
    """Contenido de varios `<commit>:<ruta>` con una sola llamada a cat-file --batch."""
    if not specs:
        return {}
    entrada = ''.join(s + '\n' for s in specs).encode('utf-8')
    r = git(repo, 'cat-file', '--batch', entrada=entrada)
    datos = r.stdout
    res: dict[str, bytes | None] = {}
    pos = 0
    for spec in specs:
        fin = datos.find(b'\n', pos)
        if fin < 0:
            res[spec] = None
            continue
        cabecera = datos[pos:fin].split()
        pos = fin + 1
        if len(cabecera) == 3 and cabecera[1] in (b'blob', b'tree', b'commit', b'tag'):
            n = int(cabecera[2])
            res[spec] = datos[pos:pos + n] if cabecera[1] == b'blob' else None
            pos += n + 1
        else:
            res[spec] = None
    return res


def glob_a_regex(patron: str) -> re.Pattern:
    i, out = 0, ''
    while i < len(patron):
        c = patron[i]
        if patron.startswith('**/', i):
            out += '(?:.*/)?'
            i += 3
            continue
        if patron.startswith('**', i):
            out += '.*'
            i += 2
            continue
        out += '[^/]*' if c == '*' else '[^/]' if c == '?' else re.escape(c)
        i += 1
    return re.compile(out + r'\Z')


def modulo_de(ruta: str, profundidad: int) -> str:
    partes = ruta.split('/')
    if len(partes) <= 1:
        return '(raíz)'
    return '/'.join(partes[:max(1, min(profundidad, len(partes) - 1))])


def es_enlace(entrada: os.DirEntry) -> bool:
    try:
        if entrada.is_symlink():
            return True
        if sys.platform == 'win32':
            st = entrada.stat(follow_symlinks=False)
            return bool(getattr(st, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
        isj = getattr(os.path, 'isjunction', None)
        return bool(isj and isj(entrada.path))
    except OSError:
        return True


def tamano_mb(ruta: str) -> float:
    """Suma de ficheros regulares sin seguir enlaces simbólicos ni junctions."""
    total = 0
    pila = [ruta]
    while pila:
        carpeta = pila.pop()
        try:
            with os.scandir(carpeta) as it:
                for e in it:
                    if es_enlace(e):
                        continue
                    try:
                        if e.is_dir(follow_symlinks=False):
                            pila.append(e.path)
                        elif e.is_file(follow_symlinks=False):
                            total += e.stat(follow_symlinks=False).st_size
                    except OSError:
                        pass
        except OSError:
            pass
    return round(total / 1048576, 1)


# ---------------------------------------------------------------- el pulso

def _seccion(lineas: list[str], titulo: str) -> list[str]:
    t = '## ' + titulo.lower()
    inicio = next((i for i, l in enumerate(lineas) if l.strip().lower().startswith(t)), -1)
    if inicio < 0:
        return []
    res = []
    for l in lineas[inicio + 1:]:
        if l.startswith('## '):
            break
        l = l.strip()
        if l:
            res.append(re.sub(r'^(\d+\.|[-*])\s*', '', l))
    return res


VACIOS = {'nada', 'ninguna', 'ninguno', '—', '-', 'nada.', 'ninguna.'}


def parsear_pulso(texto: str, formato: dict) -> dict:
    lineas = texto.splitlines()
    pref = re.escape(formato.get('actualizado', 'Actualizado:'))
    m = re.search(r'^' + pref + r'\s*(\d{4}-\d{2}-\d{2})', texto, re.M)
    por = re.search(r'por:\s*([^·\n]+)', texto)
    espera = [l for l in _seccion(lineas, formato.get('espera', 'Espera')) if l.strip().lower() not in VACIOS]
    falta = _seccion(lineas, formato.get('falta', 'Falta'))
    return {
        'actualizado': m.group(1) if m else '',
        'por': por.group(1).strip() if por else '',
        'hecho': _seccion(lineas, formato.get('hecho', 'Hecho')),
        'enCurso': [l for l in _seccion(lineas, formato.get('enCurso', 'En curso')) if l.strip().lower() not in VACIOS],
        'falta': falta,
        'siguiente': falta[0] if falta else '',
        'espera': espera,
        'demo': _seccion(lineas, formato.get('demo', 'Demo')),
    }


# ---------------------------------------------------------------- recursos

def memoria_sistema() -> dict | None:
    """RAM disponible y memoria comprometida libre (límite menos carga), en GB; None si no se sabe."""
    try:
        if sys.platform == 'win32':
            class MS(ctypes.Structure):
                _fields_ = [('dwLength', ctypes.c_ulong), ('dwMemoryLoad', ctypes.c_ulong),
                            ('ullTotalPhys', ctypes.c_ulonglong), ('ullAvailPhys', ctypes.c_ulonglong),
                            ('ullTotalPageFile', ctypes.c_ulonglong), ('ullAvailPageFile', ctypes.c_ulonglong),
                            ('ullTotalVirtual', ctypes.c_ulonglong), ('ullAvailVirtual', ctypes.c_ulonglong),
                            ('ullAvailExtendedVirtual', ctypes.c_ulonglong)]
            ms = MS()
            ms.dwLength = ctypes.sizeof(MS)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms)):
                return {'ram': ms.ullAvailPhys / 2**30, 'ramTotal': ms.ullTotalPhys / 2**30,
                        'comprometida': ms.ullAvailPageFile / 2**30, 'comprometidaTotal': ms.ullTotalPageFile / 2**30}
        elif os.path.exists('/proc/meminfo'):
            info = {}
            with open('/proc/meminfo') as f:
                for l in f:
                    k, _, v = l.partition(':')
                    info[k] = int(v.split()[0]) if v.split() else 0
            limite = info.get('CommitLimit', 0)
            return {'ram': info.get('MemAvailable', 0) / 2**20, 'ramTotal': info.get('MemTotal', 0) / 2**20,
                    'comprometida': max(0, limite - info.get('Committed_AS', 0)) / 2**20, 'comprometidaTotal': limite / 2**20}
    except Exception:
        pass
    return None


def recursos(repos: list[str], docker: bool) -> list[dict]:
    filas: list[dict] = []
    m = memoria_sistema()
    if m:
        filas.append({'recurso': 'Memoria libre', 'valor': round(m['ram'], 1), 'unidad': 'GB', 'total': round(m['ramTotal'], 1)})
        filas.append({'recurso': 'Memoria comprometida libre', 'valor': round(m['comprometida'], 1), 'unidad': 'GB',
                      'total': round(m['comprometidaTotal'], 1)})
    vistos = set()
    for repo in repos:
        if not os.path.isdir(repo):
            continue
        raiz = os.path.splitdrive(os.path.abspath(repo))[0] + os.sep if sys.platform == 'win32' else '/'
        if sys.platform != 'win32':
            try:
                dev = os.stat(repo).st_dev
            except OSError:
                continue
            if dev in vistos:
                continue
            vistos.add(dev)
            raiz = repo
        elif raiz in vistos:
            continue
        vistos.add(raiz)
        try:
            u = shutil.disk_usage(raiz)
            filas.append({'recurso': f'Disco libre ({raiz})', 'valor': round(u.free / 2**30, 1),
                          'unidad': 'GB', 'total': round(u.total / 2**30, 1)})
        except OSError:
            pass
    if docker and shutil.which('docker'):
        try:
            r = subprocess.run(['docker', 'ps', '-q'], capture_output=True, timeout=5,
                               creationflags=0x08000000 if sys.platform == 'win32' else 0)
            if r.returncode == 0:
                n = len([l for l in r.stdout.splitlines() if l.strip()])
                filas.append({'recurso': 'Contenedores en marcha', 'valor': n, 'unidad': '', 'total': None})
        except Exception:
            pass
    return filas


# ---------------------------------------------------------------- un repositorio

def _refs(repo: str, principal: str) -> list[dict]:
    """Un solo for-each-ref con commit, fecha y (si git >= 2.41) ahead-behind."""
    con_ab = version_git() >= (2, 41)
    fmt = '%(refname)%00%(objectname)%00%(committerdate:iso-strict)'
    if con_ab:
        fmt += f'%00%(ahead-behind:{principal})'
    salida = git_texto(repo, 'for-each-ref', f'--format={fmt}', 'refs/heads', 'refs/remotes')
    filas = []
    for l in salida.splitlines():
        p = l.split('\x00')
        if len(p) < 3:
            continue
        fila = {'ref': p[0], 'sha': p[1], 'fecha': p[2], 'ahead': None}
        if con_ab and len(p) > 3 and p[3].strip():
            a = p[3].split()
            fila['ahead'] = int(a[0])
        filas.append(fila)
    return filas


def _ahead(repo: str, principal_sha: str, sha: str, cache: dict) -> int:
    clave = f'{principal_sha}..{sha}'
    if clave not in cache:
        cache[clave] = int(git_texto(repo, 'rev-list', '--count', f'{principal_sha}..{sha}').strip() or 0)
    return cache[clave]


def _dentro(ruta: str, sub: str) -> bool:
    return not sub or ruta == sub or ruta.startswith(sub + '/')


def leer_repo(repo: str, rama: str, cache: dict, ahora: datetime, completo: bool,
              umbrales: dict) -> dict:
    """Lo común a todos los proyectos de un repositorio: refs, worktrees y ramas."""
    if not os.path.isdir(repo):
        raise RuntimeError(f'no existe el repositorio {repo}')
    candidatas = git_texto(repo, 'for-each-ref', '--format=%(refname)',
                           f'refs/remotes/origin/{rama}', f'refs/heads/{rama}').split()
    elegida = next((c for c in (f'refs/remotes/origin/{rama}', f'refs/heads/{rama}') if c in candidatas), None)
    if elegida is None:
        raise RuntimeError(f'no hay origin/{rama} ni {rama}')
    refs = _refs(repo, elegida)
    por_ref = {r['ref']: r for r in refs}
    principal = por_ref[elegida]
    ref_nombre = principal['ref'].replace('refs/remotes/', '').replace('refs/heads/', '')
    if any(r['ahead'] is None for r in refs):
        # git anterior a 2.41: sin %(ahead-behind), rev-list --count (en caché por par).
        abc = cache.setdefault('ahead', {})
        for r in refs:
            if r['ahead'] is None:
                r['ahead'] = _ahead(repo, principal['sha'], r['sha'], abc)
    psha = principal['sha']

    # worktrees
    wts = []
    try:
        bloques = git_texto(repo, 'worktree', 'list', '--porcelain').strip().split('\n\n')
    except RuntimeError:
        bloques = []
    cache_wt = cache.setdefault('worktrees', {})
    vivos = set()
    for i, b in enumerate(bloques):
        d: dict = {}
        for l in b.splitlines():
            k, _, v = l.partition(' ')
            d[k] = v
        if 'worktree' not in d or 'bare' in d:
            continue
        ruta = d['worktree']
        vivos.add(ruta)
        head = d.get('HEAD', '')
        rama_wt = d.get('branch', '').replace('refs/heads/', '') or '(sin rama)'
        r = por_ref.get(d.get('branch', ''))
        ahead = r['ahead'] if r else (_ahead(repo, psha, head, cache.setdefault('ahead', {})) if head else 0)
        cw = cache_wt.setdefault(ruta, {})
        existe = os.path.isdir(ruta)
        # cambios sin commit: sólo si cambió HEAD, el index o pasaron 10 minutos
        idx = _index_de(ruta)
        idx_m = os.path.getmtime(idx) if idx and os.path.exists(idx) else 0
        if existe and (cw.get('head') != head or cw.get('index') != idx_m
                       or time.time() - cw.get('cuando', 0) > 600 or completo):
            try:
                st = git(ruta, 'status', '--porcelain', timeout=60)
                cw['cambios'] = len([x for x in st.stdout.splitlines() if x.strip()]) if st.returncode == 0 else None
            except subprocess.TimeoutExpired:
                cw['cambios'] = None
            cw.update(head=head, index=idx_m, cuando=time.time())
        if existe and (completo or time.time() - cw.get('cuandoMb', 0) > 3600):
            cw['mb'] = tamano_mb(ruta)
            cw['cuandoMb'] = time.time()
        fecha = r['fecha'] if r else ''
        if not fecha and head:
            try:
                fecha = git_texto(repo, 'log', '-1', '--format=%cI', head).strip()
            except RuntimeError:
                fecha = ''
        wts.append({
            'worktree': ruta, 'tipo': 'principal' if i == 0 else 'worktree', 'rama': rama_wt,
            'mb': cw.get('mb', 0.0) if existe else 0.0, 'commits_sin_integrar': ahead,
            'cambios_sin_commit': cw.get('cambios') if existe else None,
            'integrada': ahead == 0, 'ultimo_commit': fecha,
            'prunable': 'prunable' in d or not existe,
        })
    for ruta in list(cache_wt):
        if ruta not in vivos:
            del cache_wt[ruta]

    ramas = []
    for r in refs:
        if not r['ref'].startswith('refs/remotes/') or r['ref'].endswith('/HEAD') or r is principal:
            continue
        if r['ahead']:
            ramas.append({'rama': r['ref'].replace('refs/remotes/', ''), 'ultimo_commit': r['fecha'],
                          'commits_sin_integrar': r['ahead']})
    ramas.sort(key=lambda x: x['ultimo_commit'], reverse=True)
    locales = {r['ref'].replace('refs/heads/', ''): r for r in refs if r['ref'].startswith('refs/heads/')}
    return {'ref': ref_nombre, 'commit': psha, 'worktrees': wts, 'ramas_sin_integrar': ramas,
            'locales': {k: v['sha'] for k, v in locales.items()}}


def _index_de(ruta: str) -> str | None:
    g = os.path.join(ruta, '.git')
    if os.path.isdir(g):
        return os.path.join(g, 'index')
    try:
        with open(g, encoding='utf-8') as f:
            l = f.read().strip()
        if l.startswith('gitdir:'):
            return os.path.join(l[7:].strip(), 'index')
    except OSError:
        pass
    return None


def leer_proyecto(p: dict, comun: dict, cache: dict, ahora: datetime, umbrales: dict,
                  formato: dict, ramas_sesiones: list[tuple[str, str, str]]) -> dict:
    """Tablas por commit de un proyecto (pulso, estructura, tests, planes, pendientes,
    soluciones) y módulos por sesión. `cache` es la caché del repositorio."""
    repo, commit = p['repo'], comun['commit']
    sub = (p.get('subcarpeta') or '').strip('/')
    prof = int(p.get('moduloProfundidad', 2))
    res: dict = {'ref': comun['ref'], 'commit': commit}
    porc = cache.setdefault('porCommit', {})
    if porc.get('commit') != commit:
        porc.clear()
        porc['commit'] = commit

    # pulso
    if p.get('pulso'):
        clave = 'pulso:' + p['pulso']
        if clave not in porc:
            spec = f'{commit}:{p["pulso"]}'
            contenido = cat_file(repo, [spec]).get(spec)
            if contenido is None:
                try:
                    log = git_texto(repo, 'log', '-8', '--date=short', '--format=%ad · %s', commit).splitlines()
                except RuntimeError:
                    log = []
                porc[clave] = {'existe': False, 'texto': '', 'log': log}
            else:
                texto = contenido.decode('utf-8', 'replace')
                porc[clave] = {'existe': True, 'texto': texto[:65536], 'log': [], **parsear_pulso(texto, formato)}
        res['pulso'] = {'fichero': p['pulso'], 'ref': comun['ref'], 'commit': commit, **porc[clave]}
    else:
        res['pulso'] = None

    # árbol
    if 'arbol' not in porc:
        porc['arbol'] = git_texto(repo, 'ls-tree', '-r', '--name-only', '-z', commit).split('\x00')
    arbol = [f for f in porc['arbol'] if f and _dentro(f, sub)]
    rel = [f[len(sub) + 1:] if sub else f for f in arbol]

    clave = 'estructura:' + sub
    if clave not in porc:
        cuenta: dict[str, int] = {}
        for f in rel:
            c = f.split('/')[0] if '/' in f else '(raíz)'
            cuenta[c] = cuenta.get(c, 0) + 1
        porc[clave] = sorted(({'carpeta': k, 'ficheros': v} for k, v in cuenta.items()),
                             key=lambda x: -x['ficheros'])
    res['estructura'] = porc[clave]

    # tests
    tests_cfg = p.get('tests') or []
    clave = 'tests:' + repr(tests_cfg) + sub
    if clave not in porc:
        filas: dict[tuple, int] = {}
        for t in tests_cfg:
            rx = glob_a_regex(t['glob'])
            pat = re.compile(t.get('patron', r'\b(it|test)\('))
            casan = [f for f in rel if rx.match(f)][:2000]
            specs = [f'{commit}:{(sub + "/" if sub else "") + f}' for f in casan]
            contenidos = cat_file(repo, specs)
            for f, s in zip(casan, specs):
                c = contenidos.get(s)
                if c is None:
                    continue
                n = len(pat.findall(c.decode('utf-8', 'replace')))
                if n:
                    k = (t.get('tipo', 'Tests'), modulo_de(f, prof))
                    filas[k] = filas.get(k, 0) + n
        porc[clave] = [{'tipo': k[0], 'modulo': k[1], 'tests': v} for k, v in sorted(filas.items())]
    res['tests'] = porc[clave]

    # planes
    planes_cfg = p.get('planes') or []
    clave = 'planes:' + repr(planes_cfg) + sub
    if clave not in porc:
        filas_p = []
        for pl in planes_cfg:
            rx = glob_a_regex(pl['glob'])
            casan = [f for f in rel if rx.match(f)][:200]
            if not casan:
                continue
            rutas = [(sub + '/' if sub else '') + f for f in casan]
            fechas: dict[str, list[str]] = {}
            try:
                salida = git_texto(repo, 'log', '--format=%x00%cI', '--name-only', commit, '--', *rutas)
                actual = ''
                for l in salida.splitlines():
                    if l.startswith('\x00'):
                        actual = l[1:]
                    elif l.strip():
                        fechas.setdefault(l.strip(), []).append(actual)
            except RuntimeError:
                pass
            for f, r in zip(casan, rutas):
                fs = fechas.get(r, [])
                filas_p.append({'documento': os.path.splitext(os.path.basename(f))[0], 'tipo': pl.get('tipo', 'Plan'),
                                'fichero': f, 'fecha': fs[-1] if fs else '', 'ultimo_cambio': fs[0] if fs else ''})
        filas_p.sort(key=lambda x: x['ultimo_cambio'], reverse=True)
        porc[clave] = filas_p
    res['planes'] = porc[clave]

    # pendientes
    pend = p.get('pendientes')
    clave = 'pendientes:' + repr(pend)
    if pend and clave not in porc:
        spec = f'{commit}:{pend["fichero"]}'
        c = cat_file(repo, [spec]).get(spec)
        porc[clave] = parsear_pendientes(c.decode('utf-8', 'replace'), pend) if c is not None else None
    res['pendientes'] = porc.get(clave) if pend else None

    # soluciones (dependen además del día)
    dias = int(umbrales.get('diasCorrecciones', 21))
    clave = f'soluciones:{ahora.date()}:{dias}:{sub}'
    if clave not in porc:
        desde = (ahora - timedelta(days=dias)).strftime('%Y-%m-%d')
        args = ['log', f'--since={desde}', '--format=%x00%H%x00%cI%x00%s', '--name-only', commit]
        if sub:
            args += ['--', sub]
        filas_s = []
        try:
            salida = git_texto(repo, *args)

            actual = None
            for l in salida.splitlines():
                if l.startswith('\x00'):
                    partes = l.split('\x00')
                    actual = {'commit': partes[1][:9], 'fecha': partes[2], 'asunto': partes[3], 'mods': {}}
                    if re.match(r'(?i)fix', actual['asunto']):
                        filas_s.append(actual)
                elif l.strip() and actual is not None:
                    f = l.strip()
                    f = f[len(sub) + 1:] if sub and f.startswith(sub + '/') else f
                    m = modulo_de(f, prof)
                    actual['mods'][m] = actual['mods'].get(m, 0) + 1
        except RuntimeError:
            pass
        for s in filas_s:
            mods = s.pop('mods')
            s['modulo'] = max(mods, key=mods.get) if mods else ''
        porc[clave] = filas_s[:200]
    res['soluciones'] = porc[clave]

    # módulos por sesión (par principal, rama)
    pares = cache.setdefault('diff', {})
    modulos = []
    for sid, sesion, rama in ramas_sesiones:
        sha = comun['locales'].get(rama)
        if not sha or sha == commit:
            continue
        k = f'{commit}...{sha}'
        if k not in pares:
            try:
                pares[k] = [l for l in git_texto(repo, 'diff', '--name-only', f'{commit}...{sha}').splitlines() if l]
            except RuntimeError:
                pares[k] = []
        cuenta: dict[str, int] = {}
        for f in pares[k]:
            if not _dentro(f, sub):
                continue
            f = f[len(sub) + 1:] if sub else f
            m = modulo_de(f, prof)
            cuenta[m] = cuenta.get(m, 0) + 1
        for m, n in cuenta.items():
            modulos.append({'sesion_id': sid, 'sesion': sesion, 'modulo': m, 'ficheros': n})
    if len(pares) > 500:
        for k in list(pares)[:-500]:
            del pares[k]
    res['modulos_sesion'] = modulos
    return res


SEVERIDAD_ALTA = re.compile(r'(?i)\b(alta|high|cr[ií]tica|critical|p0|p1|bloqueante)\b')


def parsear_pendientes(texto: str, cfg: dict) -> list[dict]:
    cols = cfg.get('columnas', {})
    abierta = re.compile(cfg.get('abiertaSi', '^(Abierta|Pendiente)'))
    filas: list[dict] = []
    cab = None
    for l in texto.splitlines():
        l = l.strip()
        if not l.startswith('|'):
            cab = None
            continue
        celdas = [c.strip() for c in l.strip('|').split('|')]
        if all(re.fullmatch(r':?-{2,}:?', c) for c in celdas if c):
            continue
        if cab is None:
            if cols.get('id', 'ID') in celdas or cols.get('titulo', 'Título') in celdas:
                cab = celdas
            continue
        d = dict(zip(cab, celdas))
        estado = d.get(cols.get('estado', 'Estado'), '')
        filas.append({'id': d.get(cols.get('id', 'ID'), ''), 'titulo': d.get(cols.get('titulo', 'Título'), ''),
                      'severidad': d.get(cols.get('severidad', 'Severidad'), ''), 'estado': estado,
                      'abierta': bool(abierta.search(estado))})
    return filas
