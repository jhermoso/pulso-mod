#!/usr/bin/env python3
"""pulso: harness local del panel de coordinación.

Subcomandos: recoger, informe, validar, vigilar, visto, gasto. Sólo biblioteca estándar.
Lee los repositorios (nunca escribe en ellos ni usa la red) y escribe sólo en la
carpeta de datos, siempre de forma atómica.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import string
import sys
import time
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pulso_gasto as GA  # noqa: E402
import pulso_git as G  # noqa: E402
import pulso_transcripts as T  # noqa: E402

VERSION = 3
TIPOS = ('estado', 'error', 'solucion', 'sugerencia', 'kpi')
EJES = ('alcance', 'ambiguedad', 'riesgo', 'novedad', 'verificacion')
NIVELES = ('C1', 'C2', 'C3', 'C4', 'C5')
CAMPOS_INFORME = {'proyecto', 'sesion', 'tipo', 'fase', 'avance', 'modulos', 'texto', 'solucion',
                  'ref', 'indicador', 'valor', 'total', 'fecha', 'complejidad'}
CAMPOS_INTERNOS = {'recibido', 'sesionId', 'agenteId', 'deducido'}  # los pone el harness, nunca la entrada
DESTINOS_ESPECIALES = ('orquestadoras', 'sinProyecto')
RX_ASIG_ID = re.compile(r'^[0-9a-f][0-9a-f-]{7,35}$')
MODOS_GUARDA = ('lanzar', 'proponer')
# Guarda de versiones: ids de modelo con un patrón cerrado (acaban en el prompt de una sesión) y
# versiones menores de Claude Code.
MODELO_RE = re.compile(r'^[a-z0-9][a-z0-9._-]{0,63}$')
MENOR_RE = re.compile(r'^\d+\.\d+$')
CONOCIDOS_MAX = 200
VISTAS_MAX = 50
UMBRALES = {'enMarchaMinutos': 15, 'recienteHoras': 24, 'pausaMinutos': 5, 'diasCorrecciones': 21,
            'diasCostes': 30, 'memoriaLibreGbAviso': 2, 'discoLibreGbAviso': 40, 'discoLibreGbCritico': 20}
FORMATO = {'actualizado': 'Actualizado:', 'hecho': 'Hecho', 'enCurso': 'En curso',
           'falta': 'Falta', 'espera': 'Espera', 'demo': 'Demo'}
BAREMO = {'C1': 'haiku', 'C2': 'sonnet', 'C3': 'sonnet', 'C4': 'opus', 'C5': 'fable'}
LISTA_MAX = 200
DIAS_ARCHIVO = 30
BLOQUEO_MAX_S = 15 * 60
GUARDAR_CADA_S = 20.0  # tramos de guardado de la caché de transcripts durante una recogida
REEMPLAZAR = os.replace  # las pruebas lo sustituyen para simular fallos


class Fallo(Exception):
    """Error que se cuenta al usuario tal cual y sale con código 1."""


# ------------------------------------------------------------------ utilidades

def ahora() -> datetime:
    return datetime.now(timezone.utc)


def iso(t: float | datetime | None) -> str:
    if t is None:
        return ''
    if not isinstance(t, datetime):
        t = datetime.fromtimestamp(t, timezone.utc)
    return t.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def leer_json(ruta: str, defecto=None):
    try:
        with open(ruta, encoding='utf-8-sig') as f:
            return json.load(f)
    except FileNotFoundError:
        return defecto
    except (OSError, ValueError):
        return defecto


def escribir_json(ruta: str, obj, compacto: bool = False) -> bool:
    """Escritura atómica: temporal en la misma carpeta, fsync y os.replace.
    No reescribe si el contenido es idéntico. Devuelve si escribió."""
    texto = (json.dumps(obj, ensure_ascii=False, separators=(',', ':')) if compacto
             else json.dumps(obj, ensure_ascii=False, indent=1)).encode('utf-8')
    try:
        with open(ruta, 'rb') as f:
            if f.read() == texto:
                return False
    except OSError:
        pass
    carpeta = os.path.dirname(ruta) or '.'
    os.makedirs(carpeta, exist_ok=True)
    tmp = os.path.join(carpeta, f'.{os.path.basename(ruta)}.{os.getpid()}.{random.randrange(1 << 30)}.tmp')
    with open(tmp, 'wb') as f:
        f.write(texto)
        f.flush()
        os.fsync(f.fileno())
    for intento in range(6):
        try:
            REEMPLAZAR(tmp, ruta)
            return True
        except PermissionError:
            if intento == 5:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
                raise
            time.sleep(0.05)
    return True


normalizar_sesion = T.normalizar_sesion  # vive en pulso_transcripts: la usa también la atribución


def pid_vivo(pid) -> bool:
    if not isinstance(pid, int) or pid <= 0:
        return False
    if sys.platform == 'win32':
        import ctypes
        from ctypes import wintypes
        k = ctypes.WinDLL('kernel32', use_last_error=True)
        k.OpenProcess.restype = wintypes.HANDLE
        k.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        k.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
        k.CloseHandle.argtypes = (wintypes.HANDLE,)
        h = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return ctypes.get_last_error() == 5  # acceso denegado: existe
        try:
            codigo = wintypes.DWORD()
            if not k.GetExitCodeProcess(h, ctypes.byref(codigo)):
                return True
            return codigo.value == 259  # STILL_ACTIVE
        finally:
            k.CloseHandle(h)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


class Ocupado(Exception):
    pass


def tomar_bloqueo(datos: str) -> str:
    ruta = os.path.join(datos, '.bloqueo')
    os.makedirs(datos, exist_ok=True)
    for _ in range(2):
        try:
            fd = os.open(ruta, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            info = leer_json(ruta, {}) or {}
            try:
                edad = time.time() - os.path.getmtime(ruta)
            except OSError:
                continue
            if edad > BLOQUEO_MAX_S or not pid_vivo(info.get('pid')):
                try:
                    os.remove(ruta)
                except OSError:
                    pass
                continue
            raise Ocupado()
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump({'pid': os.getpid(), 'desde': iso(ahora())}, f)
        return ruta
    raise Ocupado()


def soltar_bloqueo(ruta: str) -> None:
    try:
        info = leer_json(ruta, {}) or {}
        if info.get('pid') == os.getpid():
            os.remove(ruta)
    except OSError:
        pass


# ------------------------------------------------------------------ configuración

def carpeta_datos(args) -> str:
    d = getattr(args, 'datos', None) or os.environ.get('PULSO_DATOS')
    if not d:
        print('Falta la carpeta de datos: pasa --datos <carpeta> o define PULSO_DATOS.', file=sys.stderr)
        sys.exit(2)
    return os.path.abspath(os.path.expanduser(d))


def cargar_config(datos: str) -> dict:
    ruta = os.path.join(datos, 'config.json')
    if not os.path.exists(ruta):
        raise Fallo(f'no existe {ruta}')
    try:
        with open(ruta, encoding='utf-8-sig') as f:
            cfg = json.load(f)
    except ValueError as e:
        raise Fallo(f'config.json no es JSON válido: {e}')
    if not isinstance(cfg, dict):
        raise Fallo('config.json: debe ser un objeto')
    if 'orquestadoras' not in cfg and isinstance(cfg.get('orquestadora'), dict):
        cfg['orquestadoras'] = [cfg['orquestadora']]  # forma v1
    cfg.setdefault('orquestadoras', [])
    cfg['umbrales'] = {**UMBRALES, **(cfg.get('umbrales') or {})}
    cfg['formatoPulso'] = {**FORMATO, **(cfg.get('formatoPulso') or {})}
    cfg['baremo'] = {**BAREMO, **(cfg.get('baremo') or {})}
    cfg.setdefault('proyectos', [])
    return cfg


def _relativa_mala(v) -> bool:
    if not isinstance(v, str) or not v.strip():
        return True
    p = v.replace('\\', '/')
    return p.startswith('/') or bool(re.match(r'^[A-Za-z]:', p)) or '..' in p.split('/')


def validar_config(cfg: dict) -> tuple[list[str], list[str]]:
    errores, avisos = [], []
    proys = cfg.get('proyectos')
    if not isinstance(proys, list) or not proys:
        errores.append('proyectos: hace falta una lista con al menos un proyecto')
        proys = []
    vistos = set()
    for i, p in enumerate(proys):
        k = f'proyectos[{i}]'
        if not isinstance(p, dict):
            errores.append(f'{k}: debe ser un objeto')
            continue
        pid = p.get('id')
        if not isinstance(pid, str) or not re.fullmatch(r'[a-z0-9-]+', pid):
            errores.append(f'{k}.id: sólo minúsculas, cifras y guiones')
        elif pid in vistos:
            errores.append(f'{k}.id: «{pid}» repetido')
        vistos.add(pid)
        if not isinstance(p.get('nombre'), str) or not p.get('nombre'):
            errores.append(f'{k}.nombre: falta')
        repo = p.get('repo')
        if not isinstance(repo, str) or not os.path.isabs(repo):
            errores.append(f'{k}.repo: debe ser una ruta absoluta')
        elif not os.path.isdir(repo):
            avisos.append(f'{k}.repo: no existe {repo} (en la recogida será un error de ese proyecto)')
        for campo in ('pulso', 'subcarpeta'):
            if campo in p and _relativa_mala(p[campo]):
                errores.append(f'{k}.{campo}: debe ser una ruta relativa al repositorio, sin «..»')
        for j, o in enumerate(p.get('otrosCheckouts') or []):
            if not isinstance(o, str) or not os.path.isabs(o):
                errores.append(f'{k}.otrosCheckouts[{j}]: debe ser una ruta absoluta')
        if 'moduloProfundidad' in p and not (isinstance(p['moduloProfundidad'], int) and p['moduloProfundidad'] >= 1):
            errores.append(f'{k}.moduloProfundidad: entero mayor que 0')
        pend = p.get('pendientes')
        if pend is not None:
            if not isinstance(pend, dict) or _relativa_mala(pend.get('fichero')):
                errores.append(f'{k}.pendientes.fichero: ruta relativa al repositorio')
            elif 'abiertaSi' in pend:
                try:
                    re.compile(pend['abiertaSi'])
                except re.error as e:
                    errores.append(f'{k}.pendientes.abiertaSi: expresión no válida ({e})')
        for campo in ('planes', 'tests'):
            for j, x in enumerate(p.get(campo) or []):
                if not isinstance(x, dict) or not isinstance(x.get('glob'), str):
                    errores.append(f'{k}.{campo}[{j}].glob: falta')
                elif campo == 'tests' and 'patron' in x:
                    try:
                        re.compile(x['patron'])
                    except re.error as e:
                        errores.append(f'{k}.tests[{j}].patron: expresión no válida ({e})')
    orqs = cfg.get('orquestadoras')
    if not isinstance(orqs, list):
        errores.append('orquestadoras: debe ser una lista')
    else:
        for i, o in enumerate(orqs):
            if not isinstance(o, dict) or not (o.get('cwd') or o.get('titulo')):
                errores.append(f'orquestadoras[{i}]: hace falta «cwd» o «titulo»')
            elif o.get('cwd') and not os.path.isabs(o['cwd']):
                errores.append(f'orquestadoras[{i}].cwd: debe ser una ruta absoluta')
            elif o.get('cwd') and o.get('titulo'):
                avisos.append(f'orquestadoras[{i}]: con «titulo», el «cwd» solo sirve hasta que una recogida ligue '
                              'la sesión; quítalo cuando orquestadoras.json tenga sus ids')
    titulos_orq = {o.get('titulo') for o in (orqs if isinstance(orqs, list) else [])
                   if isinstance(o, dict) and o.get('titulo')}
    _validar_asignaciones(cfg.get('asignaciones'), vistos, titulos_orq, errores, avisos)
    _validar_guarda(cfg.get('guarda'), titulos_orq, errores, avisos)
    for k, v in (cfg.get('umbrales') or {}).items():
        if not isinstance(v, (int, float)) or isinstance(v, bool) or v < 0:
            errores.append(f'umbrales.{k}: debe ser un número no negativo')
    for k, v in (cfg.get('baremo') or {}).items():
        if k not in NIVELES:
            errores.append(f'baremo.{k}: los niveles son C1 a C5')
        elif not isinstance(v, str) or not v:
            errores.append(f'baremo.{k}: falta el modelo')
    for k, v in (cfg.get('formatoPulso') or {}).items():
        if not isinstance(v, str) or not v:
            errores.append(f'formatoPulso.{k}: debe ser un texto')
    t = cfg.get('transcripts')
    if t is not None and not isinstance(t, str):
        errores.append('transcripts: debe ser una ruta')
    return errores, avisos


def _validar_asignaciones(asig, ids: set, titulos_orq: set, errores: list, avisos: list) -> None:
    if asig is None:
        return
    if not isinstance(asig, list):
        errores.append('asignaciones: debe ser una lista')
        return
    vistas = set()
    for i, a in enumerate(asig):
        k = f'asignaciones[{i}]'
        if not isinstance(a, dict) or ('id' in a) == ('titulo' in a):
            errores.append(f'{k}: un objeto con exactamente una de «id» o «titulo»')
            continue
        if 'id' in a and not (isinstance(a['id'], str) and RX_ASIG_ID.match(a['id'])):
            errores.append(f'{k}.id: hexadecimal en minúsculas con guiones, de 8 a 36 caracteres')
            continue
        if 'titulo' in a and not (isinstance(a['titulo'], str) and a['titulo'].strip()):
            errores.append(f'{k}.titulo: texto no vacío')
            continue
        d = a.get('destino')
        if not isinstance(d, str) or (d not in ids and d not in DESTINOS_ESPECIALES):
            errores.append(f'{k}.destino: un id de proyecto, «orquestadoras» o «sinProyecto»')
        if 'nota' in a and not isinstance(a['nota'], str):
            errores.append(f'{k}.nota: texto')
        clave = ('id', a['id']) if 'id' in a else ('titulo', a['titulo'])
        if clave in vistas:
            avisos.append(f'{k}: asignación repetida ({clave[0]} «{clave[1]}»); gana la primera')
        vistas.add(clave)
        if 'titulo' in a and a['titulo'] in titulos_orq:
            avisos.append(f'{k}.titulo: «{a["titulo"]}» es el título de una orquestadora; la asignación gana')


def _validar_guarda(g, titulos_orq: set, errores: list, avisos: list) -> None:
    if g is None:
        return
    if not isinstance(g, dict):
        errores.append('guarda: debe ser un objeto')
        return
    o = g.get('orquestadora')
    if not isinstance(o, str) or not o.strip():
        errores.append('guarda.orquestadora: falta el título de la orquestadora que vigila')
    elif o not in titulos_orq:
        # Aviso, no error: un título renombrado no debe tumbar la recogida (la guarda se queda en el panel).
        avisos.append(f'guarda.orquestadora: «{o}» no es el título de ninguna orquestadora; '
                      'la guarda solo avisa en el panel')
    if 'modo' in g and g['modo'] not in MODOS_GUARDA:
        errores.append('guarda.modo: «lanzar» o «proponer»')
    pl = g.get('plantilla')
    if not isinstance(pl, str) or not pl.strip():
        errores.append('guarda.plantilla: falta la ruta del documento con la sección «Guarda de versiones»')
    elif not os.path.isfile(pl):
        avisos.append(f'guarda.plantilla: no existe el fichero {pl}')
    if 'enPrompt' in g and not isinstance(g['enPrompt'], bool):
        errores.append('guarda.enPrompt: true o false')


def asignacion_de(cfg: dict, sesion_id: str | None, titulo: str | None) -> dict | None:
    """Primera asignación que casa por prefijo del id de sesión o por título (normalizado)."""
    t = T.normalizar_sesion(titulo) if titulo else None
    for a in cfg.get('asignaciones') or []:
        if not isinstance(a, dict):
            continue
        if sesion_id and isinstance(a.get('id'), str) and sesion_id.startswith(a['id']):
            return a
        if t and isinstance(a.get('titulo'), str) and T.normalizar_sesion(a['titulo']) == t:
            return a
    return None


LISTAS_COORD = {
    'prioridades': ({'orden', 'proyecto', 'prioridad', 'estado'},
                    {'En curso', 'Pendiente', 'Bloqueada', 'Espera decisión', 'Hecha'}),
    'eventos': ({'fecha', 'proyecto', 'tipo', 'descripcion', 'estado'}, {'Abierto', 'Mitigado', 'Resuelto'}),
    'sugerencias': ({'fecha', 'proyecto', 'sugerencia', 'estado'}, {'Propuesta', 'Aceptada', 'Descartada'}),
    'kpis': ({'fecha', 'proyecto', 'indicador', 'valor'}, None),
}


def validar_coordinacion(coord) -> list[str]:
    if coord is None:
        return []
    if not isinstance(coord, dict):
        return ['coordinacion.json: debe ser un objeto']
    errores = []
    for lista, (obligatorios, estados) in LISTAS_COORD.items():
        filas = coord.get(lista, [])
        if not isinstance(filas, list):
            errores.append(f'coordinacion.{lista}: debe ser una lista')
            continue
        for i, f in enumerate(filas):
            if not isinstance(f, dict):
                errores.append(f'coordinacion.{lista}[{i}]: debe ser un objeto')
                continue
            for c in sorted(obligatorios - set(f)):
                errores.append(f'coordinacion.{lista}[{i}].{c}: falta')
            if estados and 'estado' in f and f['estado'] not in estados:
                errores.append(f'coordinacion.{lista}[{i}].estado: «{f["estado"]}» no es uno de {", ".join(sorted(estados))}')
    return errores


# ------------------------------------------------------------------ informes

def nivel_de(c) -> dict:
    """`complejidad` → {nivel, ejes?, suma?}. Lanza ValueError si no es válida."""
    if isinstance(c, str):
        if c not in NIVELES:
            raise ValueError('complejidad: debe ser C1 a C5 o un objeto con los cinco ejes')
        return {'nivel': c}
    if isinstance(c, dict):
        if set(c) != set(EJES):
            raise ValueError('complejidad: hacen falta exactamente los ejes ' + ', '.join(EJES))
        for e in EJES:
            v = c[e]
            if not isinstance(v, int) or isinstance(v, bool) or not 0 <= v <= 2:
                raise ValueError(f'complejidad.{e}: entero de 0 a 2')
        suma = sum(c.values())
        n = 1 if suma <= 1 else 2 if suma <= 3 else 3 if suma <= 5 else 4 if suma <= 7 else 5
        if c['riesgo'] == 2:
            n = max(n, 4)
        return {'nivel': f'C{n}', 'ejes': dict(c), 'suma': suma}
    raise ValueError('complejidad: debe ser C1 a C5 o un objeto con los cinco ejes')


def validar_informe(inf, ids: set[str]) -> list[str]:
    if not isinstance(inf, dict):
        return ['el informe debe ser un objeto JSON']
    e = []
    for c in sorted(set(inf) - CAMPOS_INFORME - CAMPOS_INTERNOS):
        e.append(f'{c}: campo desconocido')
    for c in ('sesionId', 'agenteId'):
        if c in inf and not isinstance(inf[c], str):
            e.append(f'{c}: texto')
    if 'deducido' in inf and not isinstance(inf['deducido'], bool):
        e.append('deducido: booleano')
    for c in ('proyecto', 'sesion', 'tipo', 'texto'):
        if not isinstance(inf.get(c), str) or not inf.get(c).strip():
            e.append(f'{c}: obligatorio')
    if isinstance(inf.get('proyecto'), str) and inf['proyecto'] and inf['proyecto'] not in ids:
        e.append(f'proyecto: «{inf["proyecto"]}» no es un id de config.json')
    if 'tipo' in inf and inf['tipo'] not in TIPOS:
        e.append(f'tipo: uno de {", ".join(TIPOS)}')
    if 'avance' in inf and (not isinstance(inf['avance'], (int, float)) or isinstance(inf['avance'], bool)
                            or not 0 <= inf['avance'] <= 100):
        e.append('avance: número de 0 a 100')
    for c in ('valor', 'total'):
        if c in inf and (not isinstance(inf[c], (int, float)) or isinstance(inf[c], bool)):
            e.append(f'{c}: número')
    if 'modulos' in inf and (not isinstance(inf['modulos'], list) or not all(isinstance(m, str) for m in inf['modulos'])):
        e.append('modulos: lista de textos')
    for c in ('fase', 'solucion', 'ref', 'indicador'):
        if c in inf and not isinstance(inf[c], str):
            e.append(f'{c}: texto')
    if isinstance(inf.get('texto'), str) and len(inf['texto']) > 2000:
        e.append('texto: como mucho 2000 caracteres')
    if 'fecha' in inf and (not isinstance(inf['fecha'], str) or T.marca(inf['fecha']) is None):
        e.append('fecha: ISO 8601')
    if 'complejidad' in inf:
        try:
            nivel_de(inf['complejidad'])
        except ValueError as x:
            e.append(str(x))
    return e


def cmd_informe(args) -> int:
    datos = carpeta_datos(args)
    try:
        cfg = cargar_config(datos)
        texto = sys.stdin.buffer.read().decode('utf-8-sig')
        try:
            inf = json.loads(texto)
        except ValueError as x:
            raise Fallo(f'el informe no es JSON válido: {x}')
        if isinstance(inf, dict):
            for c in ('sesionId', 'agenteId', 'deducido'):  # sólo los pone el harness
                inf.pop(c, None)
            if not inf.get('proyecto'):
                a = asignacion_de(cfg, args.sesion_id, inf.get('sesion') if isinstance(inf.get('sesion'), str) else None)
                if a is not None:
                    if a.get('destino') in DESTINOS_ESPECIALES:
                        raise Fallo(f'proyecto: falta y la sesión está asignada a {a.get("destino")}')
                    inf['proyecto'] = a['destino']
                    inf['deducido'] = True
                elif args.cwd:
                    pid = T.atribuir(args.cwd, cfg['proyectos'])
                    if not pid:
                        raise Fallo(f'proyecto: falta y no se deduce de {args.cwd}')
                    inf['proyecto'] = pid
                    inf['deducido'] = True
            if args.sesion_id:
                inf['sesionId'] = args.sesion_id
            if args.agente_id:
                inf['agenteId'] = args.agente_id
        errores = validar_informe(inf, {p['id'] for p in cfg['proyectos']})
        if errores:
            raise Fallo('; '.join(errores))
        t = ahora()
        inf.setdefault('fecha', iso(t))
        inf['recibido'] = iso(t)
        carpeta = os.path.join(datos, 'buzon', inf['proyecto'])
        os.makedirs(carpeta, exist_ok=True)
        for _ in range(20):
            sufijo = ''.join(random.choice(string.ascii_lowercase + string.digits) for _ in range(4))
            nombre = f'{normalizar_sesion(inf["sesion"])}-{t:%Y%m%d%H%M%S}-{sufijo}'
            ruta = os.path.join(carpeta, nombre + '.json')
            if not os.path.exists(ruta):
                escribir_json(ruta, inf)
                print(nombre)
                return 0
        raise Fallo('no se pudo elegir un nombre libre para el informe')
    except Fallo as x:
        print(f'Informe rechazado: {x}', file=sys.stderr)
        return 1


def procesar_buzon(datos: str, cfg: dict, t: datetime) -> dict:
    """Valida, archiva y devuelve los informes vigentes por proyecto."""
    ids = {p['id'] for p in cfg['proyectos']}
    raiz = os.path.join(datos, 'buzon')
    rech = os.path.join(raiz, '_rechazados')
    res = {pid: [] for pid in ids}
    nuevos_rechazados = 0
    if os.path.isdir(raiz):
        for pid in sorted(os.listdir(raiz)):
            carpeta = os.path.join(raiz, pid)
            if pid.startswith('_') or pid not in ids or not os.path.isdir(carpeta):
                continue
            for nombre in sorted(os.listdir(carpeta)):
                if not nombre.endswith('.json'):
                    continue
                ruta = os.path.join(carpeta, nombre)
                inf = leer_json(ruta, None)
                errores = ['no es JSON válido'] if inf is None else validar_informe(inf, ids)
                if not errores and inf.get('proyecto') != pid:
                    errores = [f'proyecto «{inf.get("proyecto")}» en la carpeta de {pid}']
                if errores:
                    os.makedirs(rech, exist_ok=True)
                    destino = os.path.join(rech, f'{pid}--{nombre}')
                    try:
                        os.replace(ruta, destino)
                        with open(destino[:-5] + '.motivo.txt', 'w', encoding='utf-8') as f:
                            f.write('\n'.join(errores) + '\n')
                        nuevos_rechazados += 1
                    except OSError:
                        pass
                    continue
                fecha = T.marca(inf.get('recibido') or inf.get('fecha') or '') or 0
                if fecha and t.timestamp() - fecha > DIAS_ARCHIVO * 86400:
                    arch = os.path.join(raiz, '_archivo', pid)
                    os.makedirs(arch, exist_ok=True)
                    try:
                        os.replace(ruta, os.path.join(arch, nombre))
                    except OSError:
                        pass
                    continue
                inf['id'] = nombre[:-5]
                res[pid].append(inf)
    rechazados = []
    if os.path.isdir(rech):
        rechazados = sorted((f for f in os.listdir(rech) if f.endswith('.json')),
                            key=lambda f: os.path.getmtime(os.path.join(rech, f)), reverse=True)
    for pid in res:
        res[pid].sort(key=lambda i: (i.get('recibido') or i.get('fecha') or '', i['id']))
    return {'informes': res, 'rechazados': rechazados, 'nuevosRechazados': nuevos_rechazados}


def pistas_de(buzon: dict) -> dict[str, str]:
    """{sessionId: proyecto} de los informes vigentes que la sesión escribió con su proyecto (sin
    `deducido`) y casados por id de sesión; gana el último recibido."""
    todos = [i for lista in buzon['informes'].values() for i in lista
             if isinstance(i.get('sesionId'), str) and i['sesionId'] and not i.get('deducido')]
    todos.sort(key=lambda i: (i.get('recibido') or i.get('fecha') or '', i['id']))
    return {i['sesionId']: i['proyecto'] for i in todos}


def aplicar_informes(informes: list[dict], pid: str) -> dict:
    estado: dict[str, dict] = {}
    complejidad: dict[str, dict] = {}
    eventos, sugerencias, kpis = [], [], []
    errores_por_id: dict[str, dict] = {}
    for inf in informes:
        clave = normalizar_sesion(inf['sesion'])
        if 'complejidad' in inf:
            complejidad[clave] = {**nivel_de(inf['complejidad']), 'informe': inf['id']}
        tipo = inf['tipo']
        base = {'fecha': inf.get('fecha', ''), 'proyecto': pid, 'origen': inf['sesion'], 'id': inf['id']}
        if tipo == 'estado':
            estado[clave] = {'fase': inf.get('fase'), 'avance': inf.get('avance'), 'modulos': inf.get('modulos')}
        elif tipo == 'error':
            sol = inf.get('solucion') or ''
            fila = {**base, 'tipo': 'Error', 'descripcion': inf['texto'], 'solucion': sol,
                    'estado': 'Resuelto' if sol and not re.search(r'(?i)pendiente', sol) else 'Abierto'}
            eventos.append(fila)
            errores_por_id[inf['id']] = fila
        elif tipo == 'solucion':
            ref = inf.get('ref')
            if ref and ref in errores_por_id:
                errores_por_id[ref].update(estado='Resuelto', solucion=inf.get('solucion') or inf['texto'])
            else:
                eventos.append({**base, 'tipo': 'Solución', 'descripcion': inf['texto'],
                                'solucion': inf.get('solucion') or '', 'estado': 'Resuelto'})
        elif tipo == 'sugerencia':
            sugerencias.append({**base, 'sugerencia': inf['texto'], 'motivo': '', 'estado': 'Propuesta'})
        elif tipo == 'kpi':
            kpis.append({**base, 'sesion': inf['sesion'], 'indicador': inf.get('indicador') or inf['texto'],
                         'valor': inf.get('valor'), 'total': inf.get('total'), 'nota': inf['texto']})
    return {'estado': estado, 'complejidad': complejidad, 'eventos': eventos,
            'sugerencias': sugerencias, 'kpis': kpis}


# ------------------------------------------------------------------ guarda de versiones

def _clave_menor(m: str) -> tuple[int, int]:
    a, b = m.split('.')
    return int(a), int(b)


def _menor(v: str) -> str | None:
    if not isinstance(v, str) or not T.RX_VERSION.match(v):
        return None
    a, b, _ = v.split('.')
    return f'{int(a)}.{int(b)}'


def _conocidos_valido(c) -> bool:
    if not isinstance(c, dict):
        return False
    for k in ('modelos', 'menoresCli'):
        if k in c and not (isinstance(c[k], list) and all(isinstance(x, str) for x in c[k])):
            return False
    return 'vistas' not in c or (isinstance(c['vistas'], list) and all(isinstance(x, dict) for x in c['vistas']))


def cargar_conocidos(datos: str) -> tuple[dict, list[dict]]:
    """`conocidos.json`, o {} si falta; si no es válido se aparta a `.corrupto` (con una alerta)."""
    ruta = os.path.join(datos, 'conocidos.json')
    if not os.path.exists(ruta):
        return {}, []
    c = leer_json(ruta, None)
    if _conocidos_valido(c):
        return c, []
    try:
        os.replace(ruta, ruta + '.corrupto')
    except OSError:
        pass
    return {}, [{'nivel': 'aviso', 'texto': 'conocidos.json no era válido: apartado y vuelto a sembrar'}]


def _recortar_conocidos(c: dict) -> None:
    for k in ('modelos', 'menoresCli'):
        if k in c:
            c[k] = c[k][-CONOCIDOS_MAX:]
    if 'vistas' in c:
        c['vistas'] = c['vistas'][-VISTAS_MAX:]


def guarda_versiones(datos: str, modelos: list, versiones: list, t: datetime) -> tuple[list[dict], list[dict]]:
    """Novedades de modelo (id nunca visto) y de Claude Code (versión menor mayor que la mayor conocida).

    La recogida sólo escribe `conocidos.json` al sembrar; lo demás lo pasa `visto`. Las novedades se
    recalculan en cada recogida hasta que alguien las marca como vistas. Se llama con el bloqueo tomado.
    """
    c, alertas = cargar_conocidos(datos)
    ms = {m for m in modelos or [] if isinstance(m, str) and MODELO_RE.match(m)}
    menores = {x for x in (_menor(v) for v in versiones or []) if x}
    cambio = False
    if not c.get('modelos') and ms:
        c['modelos'] = sorted(ms)
        cambio = True
    if not c.get('menoresCli') and menores:
        c['menoresCli'] = sorted(menores, key=_clave_menor)
        cambio = True
    if cambio:
        c.setdefault('sembrado', iso(t))
        c['version'] = 1
        c.setdefault('vistas', [])
        _recortar_conocidos(c)
        escribir_json(os.path.join(datos, 'conocidos.json'), c)
    novedades = [{'tipo': 'modelo', 'valor': m} for m in ms - set(c.get('modelos') or [])]
    conocidas = [_clave_menor(x) for x in c.get('menoresCli') or [] if MENOR_RE.match(x)]
    if conocidas:
        tope = max(conocidas)
        novedades += [{'tipo': 'cli', 'valor': x} for x in menores if _clave_menor(x) > tope]
    novedades.sort(key=lambda n: (n['tipo'], n['valor']))
    return novedades, alertas


def cmd_visto(args) -> int:
    """Pasa las novedades de resumen.json a conocidos.json (y a `vistas`) y las vacía."""
    datos = carpeta_datos(args)
    limite = time.monotonic() + max(0.0, float(args.espera))
    while True:
        try:
            bloqueo = tomar_bloqueo(datos)
            break
        except Ocupado:
            if time.monotonic() >= limite:
                print('recogida en curso: prueba de nuevo en un momento', file=sys.stderr)
                return 1
            time.sleep(0.5)
    try:
        ruta_r = os.path.join(datos, 'resumen.json')
        resumen = leer_json(ruta_r, None)
        novedades = (resumen or {}).get('novedades') if isinstance(resumen, dict) else None
        validas = [n for n in novedades or [] if isinstance(n, dict) and (
            (n.get('tipo') == 'modelo' and isinstance(n.get('valor'), str) and MODELO_RE.match(n['valor']))
            or (n.get('tipo') == 'cli' and isinstance(n.get('valor'), str) and MENOR_RE.match(n['valor'])))]
        if not novedades:
            print('No hay novedades sin ver.')
            return 0
        c, _ = cargar_conocidos(datos)
        t = iso(ahora())
        c.setdefault('sembrado', t)
        c['version'] = 1
        for n in validas:
            lista = c.setdefault('modelos' if n['tipo'] == 'modelo' else 'menoresCli', [])
            if n['valor'] not in lista:
                lista.append(n['valor'])
            c.setdefault('vistas', []).append({'tipo': n['tipo'], 'valor': n['valor'], 'vista': t})
        c.setdefault('vistas', [])
        _recortar_conocidos(c)
        escribir_json(os.path.join(datos, 'conocidos.json'), c)
        resumen['novedades'] = []
        escribir_json(ruta_r, resumen, compacto=True)
        print(f'{len(validas)} novedades marcadas como vistas.')
        return 0
    finally:
        soltar_bloqueo(bloqueo)


# ------------------------------------------------------------------ recogida

def _recorta(lista: list, n: int = LISTA_MAX) -> dict:
    return {'filas': lista[:n], 'total': len(lista)}


def _estado_sesion(ultima: float | None, t: float, u: dict) -> str:
    if ultima is None:
        return 'Inactiva'
    edad = t - ultima
    if edad < u['enMarchaMinutos'] * 60:
        return 'En marcha'
    if edad < u['recienteHoras'] * 3600:
        return 'Reciente'
    return 'Inactiva'


def _mezcla(modelos: dict, lado: str) -> list[dict]:
    """Reparto por familia de los tokens de salida de `modelos[*][lado]` (principal o subagentes)."""
    por: dict[str, int] = {}
    for m, v in modelos.items():
        if not v[lado]['respuestas']:
            continue  # el modelo sólo aparece en el otro lado
        f = T.familia(m)
        por[f] = por.get(f, 0) + v[lado]['tokens_salida']
    total = sum(por.values())
    return [{'familia': f, 'pct': round(100 * n / total) if total else 0, 'tokens': n}
            for f, n in sorted(por.items(), key=lambda x: -x[1])]


def _desajuste(dom: str, esperado: str | None, respaldos) -> str | None:
    """`corto` pasa a `respaldo` si el motor respondió con otro modelo que el pedido (D6)."""
    d = T.desajuste(dom, esperado)
    return 'respaldo' if d == 'corto' and isinstance(respaldos, int) and respaldos > 0 else d


def filas_sesiones(sesiones: list[dict], p: dict, aplicados: dict, baremo: dict, t: float, u: dict) -> list[dict]:
    filas = []
    for s in sesiones:
        etiqueta = s['titulo'] or p.get('sesion') or s['id'][:8]
        clave = normalizar_sesion(etiqueta)
        est = aplicados['estado'].get(clave, {})
        comp = aplicados['complejidad'].get(clave)
        esperado = baremo.get(comp['nivel']) if comp else None
        esperado_f = T.familia(esperado) if esperado else None
        dom = s['modelo_dominante']
        tot = [0, 0, 0, 0]
        for mods in (s['principal'], s['subagentes_mod']):
            for v in mods.values():
                for i in range(4):
                    tot[i] += v[i]
        filas.append({
            'id': s['id'], 'sesion': etiqueta, 'estado': _estado_sesion(s['ultima'], t, u),
            'rama': s['rama'] or '', 'objetivo': s['objetivo'] or '', 'inicio': iso(s['inicio']),
            'ultima_actividad': iso(s['ultima']), 'horas_activas': s['horas'],
            'tokens_salida': tot[0], 'tokens_entrada': tot[1], 'tokens_cache_leidos': tot[2],
            'respuestas': tot[3], 'ficheros_tocados': s['ficheros'], 'transcripts': s['transcripts'],
            'subagentes': s['subagentes'], 'fase': est.get('fase'), 'avance': est.get('avance'),
            'modulos': est.get('modulos'),
            'modelo_dominante': dom,
            'modelos': {m: {'principal': dict(zip(('tokens_salida', 'tokens_entrada', 'tokens_cache_leidos', 'respuestas'),
                                                  s['principal'].get(m, [0, 0, 0, 0]))),
                            'subagentes': dict(zip(('tokens_salida', 'tokens_entrada', 'tokens_cache_leidos', 'respuestas'),
                                                   s['subagentes_mod'].get(m, [0, 0, 0, 0])))}
                        for m in sorted(set(s['principal']) | set(s['subagentes_mod']))},
            'esfuerzos': dict(sorted(s['esfuerzos'].items())),
            'complejidad': comp, 'nivel_modelo': esperado_f,
            'desajuste': _desajuste(dom, esperado_f, s.get('respaldos')) if (comp and dom) else None,
            'respaldos': s.get('respaldos'),
        })
    filas.sort(key=lambda f: f['ultima_actividad'], reverse=True)
    return filas


def costes_dia(sesiones: list[dict], etiquetas: dict) -> list[dict]:
    filas = []
    for s in sesiones:
        for dia, porm in s['dias'].items():
            for m, v in porm.items():
                filas.append({'dia': dia, 'sesion_id': s['id'], 'sesion': etiquetas.get(s['id'], s['id'][:8]),
                              'modelo': m, 'tokens_salida': v[0], 'tokens_entrada': v[1], 'tokens_cache_leidos': v[2]})
    filas.sort(key=lambda f: (f['dia'], f['sesion_id'], f['modelo']))
    return filas


def _coord(coord: dict, lista: str, pid: str) -> list[dict]:
    return [{**f, 'origen': 'coordinador'} for f in (coord.get(lista) or [])
            if isinstance(f, dict) and f.get('proyecto') in (pid, '*')]


def armar_panel(p: dict, medido: dict, aplicados: dict, coord: dict, buzon: dict, compartido: list[str],
                t: datetime) -> dict:
    tab = medido['tablas']
    hoy = t.strftime('%Y-%m-%d')
    ses = tab['sesiones']
    activas = [s for s in ses if s['estado'] != 'Inactiva']
    pend = tab['pendientes'] or []
    abiertos = [x for x in pend if x['abierta']]
    altos = [x for x in abiertos if G.SEVERIDAD_ALTA.search(x['severidad'] or '')]
    wts = tab['worktrees']
    eventos = _coord(coord, 'eventos', p['id']) + aplicados['eventos']
    eventos.sort(key=lambda e: e.get('fecha', ''), reverse=True)
    sugerencias = [s for s in _coord(coord, 'sugerencias', p['id']) + aplicados['sugerencias']
                   if s.get('estado') != 'Descartada']
    kpis = sorted(_coord(coord, 'kpis', p['id']) + aplicados['kpis'], key=lambda k: k.get('fecha', ''), reverse=True)
    prioridades = sorted(_coord(coord, 'prioridades', p['id']),
                         key=lambda x: (x.get('orden') if isinstance(x.get('orden'), (int, float)) else 1e9))
    por_dia: dict[str, int] = {}
    por_fam: dict[str, int] = {}
    por_ses: dict[str, int] = {}
    for c in tab['costes_dia']:
        por_dia[c['dia']] = por_dia.get(c['dia'], 0) + c['tokens_salida']
        f = T.familia(c['modelo'])
        por_fam[f] = por_fam.get(f, 0) + c['tokens_salida']
        por_ses[c['sesion_id']] = por_ses.get(c['sesion_id'], 0) + c['tokens_salida']
    etiquetas = {s['id']: s['sesion'] for s in ses}
    mods_por_ses: dict[str, dict[str, int]] = {}
    for m in tab['modulos_sesion']:
        mods_por_ses.setdefault(m['sesion_id'], {})[m['modulo']] = m['ficheros']
    activos_ids = {s['id'] for s in activas}
    choque: dict[str, list[str]] = {}
    for sid, mods in mods_por_ses.items():
        if sid in activos_ids:
            for m in mods:
                choque.setdefault(m, []).append(etiquetas.get(sid, sid[:8]))
    severidades: dict[str, int] = {}
    for x in abiertos:
        severidades[x['severidad'] or '—'] = severidades.get(x['severidad'] or '—', 0) + 1
    filas_ses = []
    for s in ses:
        f = {k: v for k, v in s.items() if k not in ('modelos', 'complejidad', 'tokens_entrada', 'tokens_cache_leidos')}
        f['mezcla'] = _mezcla(s['modelos'], 'principal')
        f['mezclaSub'] = _mezcla(s['modelos'], 'subagentes')
        f['nivel'] = s['complejidad']['nivel'] if s['complejidad'] else None
        filas_ses.append(f)
    buz_informes = buzon['informes'].get(p['id'], [])
    return {
        # Sin hora ni duración: un panel.json sólo se reescribe si cambia lo que se dibuja
        # (la hora de medición va en resumen.json).
        'version': VERSION, 'id': p['id'], 'nombre': p['nombre'], 'errores': medido['meta']['errores'],
        'repoCompartidoCon': compartido, 'ref': medido.get('ref', ''), 'commit': medido.get('commit', ''),
        'pulso': medido.get('pulso'),
        'cifras': {
            'sesionesActivas': len(activas), 'sesionesTotal': len(ses),
            'pendientesConfigurados': p.get('pendientes') is not None,
            'pendientesAbiertos': len(abiertos), 'pendientesAltos': len(altos), 'pendientesTotal': len(pend),
            'worktrees': len(wts), 'worktreesIntegrados': sum(1 for w in wts if w['integrada']),
            'worktreesGb': round(sum(w['mb'] or 0 for w in wts) / 1024, 1),
            'tokensSalida': sum(s['tokens_salida'] for s in ses),
            'tokensSalidaHoy': sum(c['tokens_salida'] for c in tab['costes_dia'] if c['dia'] == hoy),
            'eventosAbiertos': sum(1 for e in eventos if e.get('estado') == 'Abierto'),
            'desajustes': sum(1 for s in ses if s['desajuste']),
        },
        'sesiones': _recorta(filas_ses),
        'costes': {
            'porDia': [{'dia': d, 'tokens': n} for d, n in sorted(por_dia.items())][-60:],
            'porFamilia': [{'familia': f, 'tokens': n} for f, n in sorted(por_fam.items(), key=lambda x: -x[1])],
            'topSesiones': [{'id': sid, 'sesion': etiquetas.get(sid, sid[:8]), 'tokens': n}
                            for sid, n in sorted(por_ses.items(), key=lambda x: -x[1])[:10]],
        },
        'contexto': {
            'choques': [{'modulo': m, 'sesiones': ss} for m, ss in sorted(choque.items()) if len(ss) > 1],
            'porSesion': [{'sesion': etiquetas.get(sid, sid[:8]),
                           'modulos': [{'modulo': m, 'ficheros': n} for m, n in sorted(mods.items(), key=lambda x: -x[1])[:6]]}
                          for sid, mods in mods_por_ses.items() if sid in activos_ids],
            'distribucion': tab['estructura'][:40],
        },
        'pendiente': {
            'configurado': p.get('pendientes') is not None, 'total': len(pend), 'cerrados': len(pend) - len(abiertos),
            'porSeveridad': [{'severidad': k, 'n': v} for k, v in sorted(severidades.items(), key=lambda x: -x[1])],
            'abiertos': _recorta(sorted(abiertos, key=lambda x: 0 if G.SEVERIDAD_ALTA.search(x['severidad'] or '') else 1)),
            'ramas': _recorta(tab['ramas_sin_integrar']),
            'planesConfigurados': bool(p.get('planes')), 'planes': _recorta(tab['planes']),
        },
        'calidad': {
            'testsConfigurados': bool(p.get('tests')), 'tests': tab['tests'][:LISTA_MAX],
            'kpis': kpis[:50], 'eventos': _recorta(eventos, 100), 'soluciones': tab['soluciones'][:50],
        },
        'recursos': {'worktrees': _recorta(sorted(wts, key=lambda w: -(w['mb'] or 0)))},
        'buzon': {
            'sugerencias': sugerencias[:50],
            'ultimos': [{'id': i['id'], 'fecha': i.get('fecha', ''), 'sesion': i['sesion'], 'tipo': i['tipo'],
                         'texto': i['texto'][:200]} for i in buz_informes[-15:][::-1]],
            'rechazados': sum(1 for r in buzon['rechazados'] if r.startswith(p['id'] + '--')),
            'rechazadosUltimos': [r for r in buzon['rechazados'] if r.startswith(p['id'] + '--')][:5],
        },
        'prioridades': prioridades[:50],
    }


def _resumen_pulso(pul: dict | None) -> dict | None:
    if pul is None:
        return None
    en = pul.get('enCurso') or []
    return {'fichero': pul['fichero'], 'ref': pul['ref'], 'existe': pul['existe'],
            'actualizado': pul.get('actualizado', ''), 'enCurso': en[0] if en else '',
            'enCursoMas': max(0, len(en) - 1), 'siguiente': pul.get('siguiente', ''),
            'espera': len(pul.get('espera') or [])}


def carpeta_guarda_memoria() -> str:
    """Carpeta de datos de la guarda de memoria (hook de usuario): reservas.json y registro.jsonl."""
    return os.environ.get('GUARDA_MEMORIA_DIR') or os.path.join(os.path.expanduser('~'), '.claude', 'guarda-memoria')


def tabla_guarda_memoria() -> str:
    return os.environ.get('GUARDA_MEMORIA_TABLA') or os.path.join(
        os.path.expanduser('~'), '.claude', 'hooks', 'guarda-memoria', 'estimaciones.json')


def memoria_guarda(sesiones: dict, tnum: float, mem: dict | None) -> dict | None:
    """Memoria libre y reservas vivas de la guarda de memoria, con quién las tiene (título de la sesión).

    Sólo lee: la guarda es quien escribe reservas.json. None si no se sabe la memoria ni hay reservas.
    """
    crudas = leer_json(os.path.join(carpeta_guarda_memoria(), 'reservas.json'), [])
    tabla = leer_json(tabla_guarda_memoria(), {})
    tabla = tabla if isinstance(tabla, dict) else {}
    reservas = []
    for r in crudas if isinstance(crudas, list) else []:
        if not isinstance(r, dict):
            continue
        try:
            gb, inicio, caduca = float(r.get('gb') or 0), float(r.get('inicio') or 0), float(r.get('caduca') or 0)
        except (TypeError, ValueError):
            continue
        if caduca <= tnum or gb <= 0:
            continue
        sid = str(r.get('sesion') or '')
        s = sesiones.get(sid) or {}
        reservas.append({
            'tipo': str(r.get('tipo') or '')[:40], 'gb': round(gb, 1), 'orden': str(r.get('orden') or '')[:160],
            'cwd': str(r.get('cwd') or ''), 'sesion': sid[:8], 'quien': str(s.get('titulo') or '')[:80],
            'inicio': iso(inicio), 'caduca': iso(caduca), 'fondo': bool(r.get('fondo')),
        })
    if mem is None and not reservas:
        return None
    reservas.sort(key=lambda x: x['caduca'])

    def umbral(clave: str, defecto: float) -> float:
        v = tabla.get(clave)
        return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else defecto

    return {
        'ramLibreGb': round(mem['ram'], 1) if mem else None,
        'comprometidaLibreGb': round(mem['comprometida'], 1) if mem else None,
        'minRamGb': umbral('minRamGB', 8), 'minComprometidaGb': umbral('minComprometidaGB', 6),
        'guardaInstalada': os.path.isfile(tabla_guarda_memoria()),
        'reservas': reservas[:20],
    }


def recoger(datos: str, solo: str | None = None, completo: bool = False) -> dict:
    t0 = time.time()
    t = ahora()
    tnum = t.timestamp()
    estado = leer_json(os.path.join(datos, 'estado.json'), {}) or {}
    try:
        cfg = cargar_config(datos)
        errores, _ = validar_config(cfg)
        if errores:
            raise Fallo('config.json no es válido: ' + '; '.join(errores[:5]))
    except Fallo as x:
        estado.update(version=VERSION, ultimaRecogida={'inicio': iso(t), 'fin': iso(ahora()), 'ok': False,
                                                       'duracionMs': int((time.time() - t0) * 1000), 'motivo': str(x)})
        escribir_json(os.path.join(datos, 'estado.json'), estado)
        return estado
    u = cfg['umbrales']
    proyectos = cfg['proyectos']
    cache_dir = os.path.join(datos, 'cache')
    ruta_ct = os.path.join(cache_dir, 'transcripts.json')
    cache_t = leer_json(ruta_ct, {}) or {}
    # El buzón va antes: los informes que la propia sesión escribió desempatan su proyecto (D4).
    buzon = procesar_buzon(datos, cfg, t)
    # La caché se guarda también por tramos: una recogida en frío que se corte conserva lo leído.
    res_t = T.leer_transcripts(cfg, cache_t, tnum,
                               guardar=lambda: escribir_json(ruta_ct, cache_t, compacto=True), cada_s=GUARDAR_CADA_S,
                               pistas=pistas_de(buzon))
    escribir_json(ruta_ct, cache_t, compacto=True)
    sesiones = res_t['sesiones']
    novedades, alertas_guarda = guarda_versiones(datos, res_t.get('modelos', []), res_t.get('versiones', []), t)

    coord_raw = leer_json(os.path.join(datos, 'coordinacion.json'), None)
    err_coord = validar_coordinacion(coord_raw)
    coord = coord_raw if isinstance(coord_raw, dict) and not err_coord else {}
    recursos = G.recursos([p['repo'] for p in proyectos], bool((cfg.get('recursos') or {}).get('docker')))

    por_repo: dict[str, list[str]] = {}
    for p in proyectos:
        por_repo.setdefault(T.norm(p['repo']), []).append(p['id'])
    comunes: dict[str, dict | Exception] = {}
    caches_git: dict[str, tuple[str, dict]] = {}
    previo = leer_json(os.path.join(datos, 'resumen.json'), {}) or {}
    filas_previas = {f['id']: f for f in previo.get('proyectos', []) if isinstance(f, dict) and 'id' in f}
    filas_resumen = []
    est_proy = estado.get('proyectos', {}) if solo else {}
    for p in proyectos:
        pid = p['id']
        if solo and pid != solo:
            if pid in filas_previas:
                filas_resumen.append(filas_previas[pid])
            continue
        tp = time.time()
        errores_p: list[str] = []
        mias = [s for s in sesiones.values() if s['clase'] == 'proyecto' and s['proyecto'] == pid]
        aplicados = aplicar_informes(buzon['informes'].get(pid, []), pid)
        filas = filas_sesiones(mias, p, aplicados, cfg['baremo'], tnum, u)
        etiquetas = {f['id']: f['sesion'] for f in filas}
        clave_repo = T.norm(p['repo'])
        if clave_repo not in caches_git:
            ruta_cg = os.path.join(cache_dir, 'git-' + hashlib.sha1(clave_repo.encode()).hexdigest()[:12] + '.json')
            caches_git[clave_repo] = (ruta_cg, leer_json(ruta_cg, {}) or {})
        cg = caches_git[clave_repo][1]
        if clave_repo not in comunes:
            try:
                comunes[clave_repo] = G.leer_repo(p['repo'], p.get('ramaPrincipal', 'main'), cg, t, completo, u)
            except Exception as x:  # noqa: BLE001 - un repo que falla no detiene a los demás
                comunes[clave_repo] = x
        comun = comunes[clave_repo]
        git_p: dict = {}
        if isinstance(comun, Exception):
            errores_p.append(str(comun))
        else:
            ramas = [(f['id'], f['sesion'], f['rama']) for f in filas if f['estado'] != 'Inactiva' and f['rama']]
            try:
                git_p = G.leer_proyecto(p, comun, cg.setdefault('p:' + pid, {}), t, u, cfg['formatoPulso'], ramas)
            except Exception as x:  # noqa: BLE001
                errores_p.append(f'git: {x}')
        wts = []
        if not isinstance(comun, Exception):
            cwd_ses = {T.norm(s['cwd']): s for s in mias if s.get('cwd')}
            for w in comun['worktrees']:
                s = cwd_ses.get(T.norm(w['worktree']))
                wts.append({**w, 'sesion_id': s['id'] if s else None,
                            'sesion': etiquetas.get(s['id']) if s else None})
        medido = {
            'meta': {'proyecto': pid, 'medido': iso(t), 'duracionMs': 0, 'errores': errores_p},
            'ref': git_p.get('ref', ''), 'commit': git_p.get('commit', ''), 'pulso': git_p.get('pulso'),
            'tablas': {
                'sesiones': filas, 'costes_dia': costes_dia(mias, etiquetas),
                'modulos_sesion': git_p.get('modulos_sesion', []), 'worktrees': wts,
                'ramas_sin_integrar': [] if isinstance(comun, Exception) else comun['ramas_sin_integrar'],
                'pendientes': git_p.get('pendientes'), 'planes': git_p.get('planes', []),
                'estructura': git_p.get('estructura', []), 'tests': git_p.get('tests', []),
                'soluciones': git_p.get('soluciones', []),
            },
        }
        if medido['pulso'] is None and p.get('pulso'):
            medido['pulso'] = {'fichero': p['pulso'], 'ref': '', 'commit': '', 'existe': False, 'texto': '', 'log': []}
        medido['meta']['duracionMs'] = int((time.time() - tp) * 1000)
        compartido = [x for x in por_repo[clave_repo] if x != pid]
        panel = armar_panel(p, medido, aplicados, coord, buzon, compartido, t)
        carpeta = os.path.join(datos, 'proyectos', pid)
        escribir_json(os.path.join(carpeta, 'medido.json'), medido, compacto=True)
        escribir_json(os.path.join(carpeta, 'panel.json'), panel, compacto=True)
        c = panel['cifras']
        filas_resumen.append({
            'id': pid, 'nombre': p['nombre'], 'medido': iso(t), 'error': '; '.join(errores_p),
            'repoCompartidoCon': compartido, 'pulso': _resumen_pulso(medido['pulso']),
            'sesionesEnMarcha': sum(1 for f in filas if f['estado'] == 'En marcha'),
            'sesionesRecientes': sum(1 for f in filas if f['estado'] == 'Reciente'),
            'pendientesConfigurados': c['pendientesConfigurados'],
            'pendientesAbiertos': c['pendientesAbiertos'], 'pendientesAltos': c['pendientesAltos'],
            'worktrees': c['worktrees'], 'worktreesIntegrados': c['worktreesIntegrados'],
            'worktreesGb': c['worktreesGb'], 'tokensSalida': c['tokensSalida'],
            'tokensSalidaHoy': c['tokensSalidaHoy'], 'eventosAbiertos': c['eventosAbiertos'],
            'desajustes': c['desajustes'], '_eventos': [e for e in panel['calidad']['eventos']['filas']
                                                        if e.get('estado') == 'Abierto'][:5],
        })
        transcripts = {'principales': sum(1 for s in mias if s['transcripts'] > s['subagentes']),
                       'subagentes': sum(s['subagentes'] for s in mias),
                       'bytesLeidos': sum(s['bytesLeidos'] for s in mias)}
        est_proy[pid] = {'ok': not errores_p, 'duracionMs': medido['meta']['duracionMs'], 'errores': errores_p,
                         'transcripts': transcripts}
        # La caché de git también se guarda por tramos (tras cada proyecto): con la caché fría, los
        # tamaños de worktree tardan minutos, y una recogida cortada no debe perderlos.
        escribir_json(caches_git[clave_repo][0], caches_git[clave_repo][1], compacto=True)
    for ruta_cg, cg in caches_git.values():
        escribir_json(ruta_cg, cg, compacto=True)

    # orquestadoras: las vivas sólo con sesiones sin asignación; las asignadas, en filas históricas
    orq_ses = [s for s in sesiones.values() if s['clase'] == 'orquestadora']
    orq_vivas = [s for s in orq_ses if s.get('asignacion') is None]
    hoy = t.strftime('%Y-%m-%d')

    def fila_orq(titulo: str, cwd: str, mias: list[dict]) -> dict:
        fam: dict[str, int] = {}
        for s in mias:
            for m, v in s['principal'].items():
                fam[T.familia(m)] = fam.get(T.familia(m), 0) + v[0]
        return {
            'titulo': titulo, 'cwd': cwd, 'sesionIds': sorted(s['id'] for s in mias),
            'ultimaActividad': iso(max((s['ultima'] for s in mias if s['ultima']), default=None)),
            'tokensSalida': sum(v[0] for s in mias for mods in (s['principal'], s['subagentes_mod']) for v in mods.values()),
            'tokensSalidaHoy': sum(v[0] for s in mias for porm in [s['dias'].get(hoy, {})] for v in porm.values()),
            'modeloDominante': max(fam, key=fam.get) if fam else None,
        }

    orq_json, orq_resumen = [], []
    for o in cfg['orquestadoras']:
        if o.get('titulo'):
            cwdn = ''  # con título se reconoce por título; el cwd sólo valía hasta ligar la sesión
            mias = [s for s in orq_vivas if s['titulo'] == o['titulo']]
        else:
            cwdn = T.norm(o['cwd']) if o.get('cwd') else ''
            mias = [s for s in orq_vivas if cwdn and s.get('cwd') and T.norm(s['cwd']) == cwdn]
        orq_json.append({'titulo': o.get('titulo', ''), 'cwdNorm': cwdn, 'sesionIds': sorted(s['id'] for s in mias)})
        orq_resumen.append(fila_orq(o.get('titulo', ''), o.get('cwd', ''), mias))
    for i, a in enumerate(cfg.get('asignaciones') or []):
        if not isinstance(a, dict) or a.get('destino') != 'orquestadoras':
            continue
        mias = [s for s in orq_ses if s.get('asignacion') == i]
        if mias:
            titulo = a.get('nota') or mias[0].get('titulo') or (a.get('id') or a.get('titulo') or '')[:8]
            orq_resumen.append({**fila_orq(titulo, '', mias), 'historica': True})
    escribir_json(os.path.join(datos, 'orquestadoras.json'),
                  {'version': 1, 'generado': iso(t), 'orquestadoras': orq_json})

    # resumen global
    alertas = list(alertas_guarda)
    for r in recursos:
        if r['recurso'] == 'Memoria libre' and r['valor'] < u['memoriaLibreGbAviso']:
            alertas.append({'nivel': 'aviso', 'texto': f'Memoria libre: {r["valor"]} GB'})
        if r['recurso'].startswith('Disco libre'):
            if r['valor'] < u['discoLibreGbCritico']:
                alertas.append({'nivel': 'mal', 'texto': f'{r["recurso"]}: {r["valor"]} GB'})
            elif r['valor'] < u['discoLibreGbAviso']:
                alertas.append({'nivel': 'aviso', 'texto': f'{r["recurso"]}: {r["valor"]} GB'})
        if r['recurso'] == 'Contenedores en marcha' and r['valor']:
            alertas.append({'nivel': 'aviso', 'texto': f'{r["valor"]} contenedores en marcha'})
    for f in filas_resumen:
        for e in f.pop('_eventos', []):
            alertas.append({'nivel': 'mal', 'texto': f'{f["nombre"]}: {e.get("tipo", "Evento")} abierto: {e.get("descripcion", "")[:120]}'})
        if f.get('error'):
            alertas.append({'nivel': 'mal', 'texto': f'{f["nombre"]}: {f["error"][:160]}'})
    if err_coord:
        alertas.append({'nivel': 'mal', 'texto': 'coordinacion.json: ' + '; '.join(err_coord[:3])})
    espera = [{'proyecto': x.get('proyecto'), 'prioridad': x.get('prioridad', ''), 'nota': x.get('nota', '')}
              for x in (coord.get('prioridades') or []) if isinstance(x, dict) and x.get('estado') == 'Espera decisión']
    gb_por_repo: dict[str, float] = {}
    for f in filas_resumen:
        p = next((x for x in proyectos if x['id'] == f['id']), None)
        if p:
            gb_por_repo[T.norm(p['repo'])] = f['worktreesGb']
    activas_24h = sum(1 for s in sesiones.values() if s['clase'] == 'proyecto' and s['ultima']
                      and tnum - s['ultima'] < 86400)
    resumen = {
        'version': VERSION, 'medido': iso(t), 'duracionMs': int((time.time() - t0) * 1000),
        'coordinacion': {'actualizado': (coord.get('actualizado') or '') if coord else ''},
        'cabecera': {'sesiones24h': activas_24h,
                     'pendientesAbiertos': sum(f['pendientesAbiertos'] for f in filas_resumen),
                     'pendientesAltos': sum(f['pendientesAltos'] for f in filas_resumen),
                     'pendientesConfigurados': sum(1 for f in filas_resumen if f['pendientesConfigurados']),
                     'teEspera': len(espera) + sum((f['pulso'] or {}).get('espera', 0) for f in filas_resumen),
                     'desajustes': sum(f['desajustes'] for f in filas_resumen),
                     'worktreesGb': round(sum(gb_por_repo.values()), 1)},
        'proyectos': filas_resumen, 'esperaDecision': espera, 'alertas': alertas[:40],
        'recursos': recursos, 'orquestadoras': orq_resumen, 'novedades': novedades,
        'memoria': memoria_guarda(sesiones, tnum, G.memoria_sistema()),
    }
    escribir_json(os.path.join(datos, 'resumen.json'), resumen, compacto=True)
    duracion = int((time.time() - t0) * 1000)
    cuenta = {'sinProyecto': {'principales': 0, 'subagentes': 0}, 'orquestadoras': {'principales': 0, 'subagentes': 0}}
    for s in sesiones.values():
        clase = {'sinProyecto': 'sinProyecto', 'orquestadora': 'orquestadoras'}.get(s['clase'])
        if clase:
            cuenta[clase]['principales'] += 1 if s['transcripts'] > s['subagentes'] else 0
            cuenta[clase]['subagentes'] += s['subagentes']
    estado = {
        'version': VERSION,
        'ultimaRecogida': {'inicio': iso(t), 'fin': iso(ahora()), 'duracionMs': duracion, 'ok': True},
        'proyectos': est_proy, **cuenta,
        'rechazados': len(buzon['rechazados']),
    }
    escribir_json(os.path.join(datos, 'estado.json'), estado)
    return estado


def cmd_recoger(args) -> int:
    datos = carpeta_datos(args)
    try:
        bloqueo = tomar_bloqueo(datos)
    except Ocupado:
        print('recogida en curso')
        return 0
    try:
        e = recoger(datos, args.proyecto, args.completo)
    finally:
        soltar_bloqueo(bloqueo)
    u = e.get('ultimaRecogida', {})
    if not u.get('ok'):
        # Código distinto de 0: el mod lo enseña como aviso («No se pudo recoger: …»).
        print(f'Recogida fallida: {u.get("motivo", "")}', file=sys.stderr)
        return 1
    malos = [k for k, v in e.get('proyectos', {}).items() if not v.get('ok')]
    print(f'Recogida en {u.get("duracionMs")} ms' + (f'; con errores: {", ".join(malos)}' if malos else ''))
    return 0


def cmd_validar(args) -> int:
    datos = carpeta_datos(args)
    try:
        cfg = cargar_config(datos)
    except Fallo as x:
        print(f'config.json: {x}')
        return 1
    errores, avisos = validar_config(cfg)
    coord = leer_json(os.path.join(datos, 'coordinacion.json'), None)
    if coord is None and os.path.exists(os.path.join(datos, 'coordinacion.json')):
        errores.append('coordinacion.json: no es JSON válido')
    errores += validar_coordinacion(coord)
    try:
        if G.git(None, 'version', timeout=10).returncode != 0:
            avisos.append('git no responde a «git version»')
    except Exception:  # noqa: BLE001
        avisos.append('git no está en el PATH')
    for a in avisos:
        print(f'aviso: {a}')
    for e in errores:
        print(f'error: {e}')
    if errores:
        return 1
    g = cfg.get('guarda')
    print(f'config.json y coordinacion.json correctos ({len(cfg["proyectos"])} proyectos, '
          f'{len(cfg["orquestadoras"])} orquestadoras, {len(cfg.get("asignaciones") or [])} asignaciones); '
          f'python {sys.version.split()[0]}')
    print(f'guarda: {g["orquestadora"]} ({g.get("modo", "lanzar")})' if isinstance(g, dict) else 'guarda: sin configurar')
    return 0


def cmd_vigilar(args) -> int:
    print(f'Vigilando cada {args.cada} s (Ctrl+C para salir)')
    try:
        while True:
            cmd_recoger(args)
            time.sleep(max(5, args.cada))
    except KeyboardInterrupt:
        print('Fin de la vigilancia.')
        return 0


def base_por_defecto(datos: str | None = None) -> str:
    """Línea base de gasto --comparar: docs/trabajo/ahorro-arnes/linea-base-v2.json del repositorio que contiene mod/.

    Una copia instalada del mod no está dentro del repositorio: entonces vale linea-base-v2.json de la
    carpeta de datos, si existe. Si no está en ningún sitio devuelve la del repositorio (para el aviso).
    """
    raiz = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    repo = os.path.join(raiz, 'docs', 'trabajo', 'ahorro-arnes', 'linea-base-v2.json')
    if not os.path.isfile(repo) and datos:
        en_datos = os.path.join(datos, 'linea-base-v2.json')
        if os.path.isfile(en_datos):
            return en_datos
    return repo


def cmd_gasto(args) -> int:
    """Gasto de los runs del arnés (sólo lee los transcripts; escribe sólo en la salida estándar)."""
    datos = carpeta_datos(args)
    try:
        cfg = cargar_config(datos)
    except Fallo as x:
        print(f'config.json: {x}', file=sys.stderr)
        return 2
    base = cfg.get('transcripts')
    if not isinstance(base, str) or not os.path.isdir(base):
        print(f'no existe la carpeta de transcripts: {base}', file=sys.stderr)
        return 2
    if args.base and not args.comparar:
        print('--base: sólo con --comparar', file=sys.stderr)
        return 2
    if args.comparar:
        if args.run:
            print('--comparar: no se junta con --run', file=sys.stderr)
            return 2
        if args.desde or args.antes:
            print('--comparar: no admite --desde ni --antes', file=sys.stderr)
            return 2
        ruta = args.base or base_por_defecto(datos)
        try:
            lb = GA.leer_base(ruta)
        except (OSError, ValueError) as x:
            print(f'--base {ruta}: {x} (usa --base <fichero>)', file=sys.stderr)
            return 2
        hits = GA.buscar_run(base, args.comparar)
        if not hits:
            print('no aparece ningún run', file=sys.stderr)
            return 2
        if len(hits) > 1:
            print(f'--comparar {args.comparar}: casan varios runs: ' + ', '.join(i for i, _ in hits),
                  file=sys.stderr)
            return 2
        rid, carpeta = hits[0]
        run, _ = GA.gasto_run(carpeta, rid)
        c = GA.comparar(run, lb)
        print(GA.a_json(c) if args.json else GA.a_texto_comparar(c))
        return 0
    if args.desde and not re.match(r'^\d{4}-\d{2}-\d{2}$', args.desde):
        print('--desde: usa AAAA-MM-DD', file=sys.stderr)
        return 2
    if args.antes and not re.match(r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$', args.antes):
        print('--antes: usa AAAA-MM-DDTHH:MM:SSZ (UTC)', file=sys.stderr)
        return 2
    res = GA.gasto(base, args.run, args.desde, args.antes)
    if not res['runs']:
        print('no aparece ningún run', file=sys.stderr)
        return 2
    print(GA.a_json(res) if args.json else GA.a_texto(res))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog='pulso.py', description='Harness del panel pulso')
    sub = ap.add_subparsers(dest='orden', required=True)
    r = sub.add_parser('recoger', help='mide y escribe los JSON')
    r.add_argument('--proyecto')
    r.add_argument('--completo', action='store_true')
    i = sub.add_parser('informe', help='lee un informe JSON por la entrada estándar y lo deja en el buzón')
    i.add_argument('--cwd', help='directorio de trabajo de la sesión, para deducir el proyecto')
    i.add_argument('--sesion-id', dest='sesion_id', help='id de la sesión que informa (pista de su proyecto)')
    i.add_argument('--agente-id', dest='agente_id', help='id del subagente que informa (sólo diagnóstico)')
    sub.add_parser('validar', help='comprueba config.json y coordinacion.json')
    vi = sub.add_parser('visto', help='marca como vistas las novedades de la guarda de versiones')
    vi.add_argument('--espera', type=float, default=60, help='segundos de espera si hay una recogida en curso')
    v = sub.add_parser('vigilar', help='repite recoger en bucle')
    v.add_argument('--cada', type=int, default=300)
    v.add_argument('--proyecto')
    v.add_argument('--completo', action='store_true')
    ga = sub.add_parser('gasto', help='gasto de los runs del arnés por rol, vuelta y modelo')
    ga.add_argument('--run', help='id del run (wf_…) o su prefijo')
    ga.add_argument('--desde', help='sólo los runs que empiezan desde esta fecha (AAAA-MM-DD, UTC)')
    ga.add_argument('--antes', help='sólo los runs que empiezan antes de este instante (AAAA-MM-DDTHH:MM:SSZ, UTC)')
    ga.add_argument('--comparar', help='compara un run (id o prefijo) con la línea base, por rol')
    ga.add_argument('--base', help='salida guardada de gasto --json que hace de línea base (por defecto, '
                    'docs/trabajo/ahorro-arnes/linea-base-v2.json del repositorio; desde una copia instalada, '
                    'linea-base-v2.json de la carpeta de datos)')
    ga.add_argument('--json', action='store_true')
    for x in (r, i, v, vi, ga, sub.choices['validar']):
        x.add_argument('--datos')
    args = ap.parse_args(argv)
    for flujo in (sys.stdout, sys.stderr):
        if hasattr(flujo, 'reconfigure'):
            flujo.reconfigure(encoding='utf-8')
    return {'recoger': cmd_recoger, 'informe': cmd_informe, 'validar': cmd_validar,
            'vigilar': cmd_vigilar, 'visto': cmd_visto, 'gasto': cmd_gasto}[args.orden](args)


if __name__ == '__main__':
    sys.exit(main())
