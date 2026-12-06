import io
import json
import os
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

import pulso as P
from ayuda_pruebas import asistente, escribir, repo_ejemplo, titulo, usuario


def config(datos: str, proyectos: list[dict], **extra) -> dict:
    cfg = {'version': 2, 'transcripts': os.path.join(datos, 'transcripts'), 'orquestadoras': [],
           'proyectos': proyectos, **extra}
    escribir(os.path.join(datos, 'config.json'), json.dumps(cfg))
    return cfg


def leer(ruta: str):
    with open(ruta, encoding='utf-8') as f:
        return json.load(f)


def ejecutar(argv: list[str], entrada: str = '') -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with mock.patch.object(sys, 'stdin', io.TextIOWrapper(io.BytesIO(entrada.encode()))), \
            redirect_stdout(out), redirect_stderr(err):
        codigo = P.main(argv)
    return codigo, out.getvalue(), err.getvalue()


class Informe(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name
        config(self.d, [{'id': 'alfa', 'nombre': 'Alfa', 'repo': '/repos/alfa'}])

    def tearDown(self):
        self.tmp.cleanup()

    def buzon(self):
        c = os.path.join(self.d, 'buzon', 'alfa')
        return sorted(os.listdir(c)) if os.path.isdir(c) else []

    def test_valido_escribe_y_devuelve_el_id(self):
        cod, out, _ = ejecutar(['informe', '--datos', self.d], json.dumps(
            {'proyecto': 'alfa', 'sesion': 'Pagos: fase/2', 'tipo': 'estado', 'texto': 'Empiezo', 'avance': 10,
             'complejidad': 'C3'}))
        self.assertEqual(cod, 0)
        self.assertRegex(out.strip(), r'^pagos-fase-2-\d{14}-[a-z0-9]{4}$')
        self.assertEqual(self.buzon(), [out.strip() + '.json'])

    def test_proyecto_deducido_del_cwd(self):
        cod, out, _ = ejecutar(['informe', '--datos', self.d, '--cwd', '/repos/alfa/.claude/worktrees/x'],
                               json.dumps({'sesion': 's', 'tipo': 'kpi', 'texto': 't', 'valor': 1, 'total': 2}))
        self.assertEqual(cod, 0)

    def test_invalidos_no_escriben(self):
        malos = [
            {'proyecto': 'alfa', 'sesion': 's', 'tipo': 'estado', 'texto': 't', 'avance': 120},
            {'proyecto': 'gamma', 'sesion': 's', 'tipo': 'estado', 'texto': 't'},
            {'proyecto': 'alfa', 'sesion': 's', 'tipo': 'estado', 'texto': 't', 'complejidad': 'C6'},
            {'proyecto': 'alfa', 'sesion': 's', 'tipo': 'estado', 'texto': 't',
             'complejidad': {'alcance': 3, 'ambiguedad': 0, 'riesgo': 0, 'novedad': 0, 'verificacion': 0}},
            {'sesion': 's', 'tipo': 'estado', 'texto': 't'},
            {'proyecto': 'alfa', 'sesion': 's', 'tipo': 'otro', 'texto': 't'},
            {'proyecto': 'alfa', 'sesion': 's', 'tipo': 'estado', 'texto': 't', 'clave': 'x'},
        ]
        for m in malos:
            cod, out, err = ejecutar(['informe', '--datos', self.d], json.dumps(m))
            self.assertEqual(cod, 1, m)
            self.assertIn('rechazado', err)
        self.assertEqual(ejecutar(['informe', '--datos', self.d], '{no es json')[0], 1)
        self.assertEqual(self.buzon(), [])

    def test_niveles_por_ejes(self):
        n = P.nivel_de({'alcance': 0, 'ambiguedad': 0, 'riesgo': 2, 'novedad': 1, 'verificacion': 0})
        self.assertEqual((n['nivel'], n['suma']), ('C4', 3))
        n = P.nivel_de({'alcance': 2, 'ambiguedad': 2, 'riesgo': 1, 'novedad': 2, 'verificacion': 2})
        self.assertEqual(n['nivel'], 'C5')
        self.assertEqual(P.nivel_de('C2'), {'nivel': 'C2'})

    def test_sin_datos_sale_con_2(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('PULSO_DATOS', None)
            with self.assertRaises(SystemExit) as c, redirect_stderr(io.StringIO()):
                P.main(['validar'])
            self.assertEqual(c.exception.code, 2)


class Buzon(unittest.TestCase):
    def test_volcado_rechazo_archivo_y_ref(self):
        with tempfile.TemporaryDirectory() as d:
            config(d, [{'id': 'alfa', 'nombre': 'Alfa', 'repo': '/repos/alfa'}])
            cfg = P.cargar_config(d)
            b = os.path.join(d, 'buzon', 'alfa')
            escribir(os.path.join(b, 'err.json'), json.dumps({'proyecto': 'alfa', 'sesion': 'S', 'tipo': 'error',
                                                              'texto': 'falla', 'fecha': '2026-12-01T00:00:00Z'}))
            escribir(os.path.join(b, 'sol.json'), json.dumps({'proyecto': 'alfa', 'sesion': 'S', 'tipo': 'solucion',
                                                              'texto': 'ok', 'ref': 'err', 'solucion': 'parche',
                                                              'fecha': '2026-12-01T01:00:00Z'}))
            escribir(os.path.join(b, 'viejo.json'), json.dumps({'proyecto': 'alfa', 'sesion': 'S', 'tipo': 'kpi',
                                                                'texto': 'v', 'fecha': '2026-01-01T00:00:00Z'}))
            escribir(os.path.join(b, 'roto.json'), '{')
            r = P.procesar_buzon(d, cfg, P.datetime(2026, 12, 2, tzinfo=P.timezone.utc))
            self.assertEqual([i['id'] for i in r['informes']['alfa']], ['err', 'sol'])
            self.assertTrue(os.path.exists(os.path.join(b, '..', '_archivo', 'alfa', 'viejo.json')))
            self.assertTrue(os.path.exists(os.path.join(d, 'buzon', '_rechazados', 'alfa--roto.motivo.txt')))
            ap = P.aplicar_informes(r['informes']['alfa'], 'alfa')
            self.assertEqual([(e['estado'], e['solucion']) for e in ap['eventos']], [('Resuelto', 'parche')])


class Desajuste(unittest.TestCase):
    def sesion(self, modelo):
        return {'id': 'x1', 'titulo': 'Uno', 'objetivo': '', 'rama': '', 'inicio': None, 'ultima': None, 'horas': 0,
                'principal': {modelo: [100, 0, 0, 1]}, 'subagentes_mod': {}, 'esfuerzos': {}, 'ficheros': 0,
                'transcripts': 1, 'subagentes': 0, 'cwd': '', 'modelo_dominante': P.T.familia(modelo)}

    def fila(self, modelo, nivel):
        ap = {'estado': {}, 'complejidad': {'uno': {'nivel': nivel}} if nivel else {}}
        return P.filas_sesiones([self.sesion(modelo)], {}, ap, P.BAREMO, 0, P.UMBRALES)[0]

    def test_caro_corto_y_sin_dato(self):
        self.assertEqual(self.fila('claude-opus-5-5', 'C1')['desajuste'], 'caro')
        self.assertEqual(self.fila('claude-haiku-5-5', 'C5')['desajuste'], 'corto')
        self.assertIsNone(self.fila('claude-sonnet-5-5', 'C3')['desajuste'])
        self.assertIsNone(self.fila('claude-opus-5-5', None)['desajuste'])


class Escritura(unittest.TestCase):
    def test_reintenta_y_no_reescribe_lo_igual(self):
        with tempfile.TemporaryDirectory() as d:
            ruta = os.path.join(d, 'a.json')
            fallos = []
            real = os.replace

            def falla_dos(a, b):
                if len(fallos) < 2:
                    fallos.append(1)
                    raise PermissionError('ocupado')
                real(a, b)
            with mock.patch.object(P, 'REEMPLAZAR', falla_dos), mock.patch.object(P.time, 'sleep'):
                self.assertTrue(P.escribir_json(ruta, {'a': 1}))
            self.assertEqual(len(fallos), 2)
            m = os.path.getmtime(ruta)
            time.sleep(0.02)
            self.assertFalse(P.escribir_json(ruta, {'a': 1}))
            self.assertEqual(os.path.getmtime(ruta), m)
            self.assertEqual([f for f in os.listdir(d)], ['a.json'])


class Bloqueo(unittest.TestCase):
    def test_uno_a_la_vez_y_huerfanos(self):
        with tempfile.TemporaryDirectory() as d:
            config(d, [{'id': 'alfa', 'nombre': 'Alfa', 'repo': '/repos/alfa'}])
            ruta = P.tomar_bloqueo(d)
            cod, out, _ = ejecutar(['recoger', '--datos', d])
            self.assertEqual((cod, out.strip()), (0, 'recogida en curso'))
            P.soltar_bloqueo(ruta)
            escribir(ruta, json.dumps({'pid': os.getpid()}))
            viejo = time.time() - 16 * 60
            os.utime(ruta, (viejo, viejo))
            P.soltar_bloqueo(P.tomar_bloqueo(d))  # de 16 minutos: se toma
            escribir(ruta, json.dumps({'pid': 2 ** 30}))
            P.soltar_bloqueo(P.tomar_bloqueo(d))  # de un PID muerto: se toma
            self.assertFalse(os.path.exists(ruta))


class Validar(unittest.TestCase):
    def test_errores_con_su_campo(self):
        with tempfile.TemporaryDirectory() as d:
            config(d, [{'id': 'Alfa', 'nombre': 'A', 'repo': 'relativa', 'pulso': '../x.md', 'subcarpeta': 'sub/../../fuera'},
                       {'id': 'b', 'nombre': 'B', 'repo': os.path.join(d, 'no-existe')},
                       {'id': 'b', 'nombre': 'B2', 'repo': os.path.join(d, 'no-existe')}],
                   orquestadoras=[{}], baremo={'C9': 'opus'}, umbrales={'pausaMinutos': 'x'})
            escribir(os.path.join(d, 'coordinacion.json'), json.dumps({'prioridades': [{'orden': 1}]}))
            cod, out, _ = ejecutar(['validar', '--datos', d])
            self.assertEqual(cod, 1)
            for campo in ('proyectos[0].id', 'proyectos[0].repo', 'proyectos[0].pulso', 'proyectos[0].subcarpeta',
                          'proyectos[2].id', 'orquestadoras[0]', 'baremo.C9', 'umbrales.pausaMinutos',
                          'coordinacion.prioridades[0].proyecto'):
                self.assertIn(campo, out)
            self.assertIn('aviso: proyectos[1].repo', out)


class Recoger(unittest.TestCase):
    def test_recogida_completa_con_un_repo_que_falla(self):
        with tempfile.TemporaryDirectory() as d:
            repo = repo_ejemplo(d)
            datos = os.path.join(d, 'datos')
            t = os.path.join(datos, 'transcripts')
            cwd = repo.replace('\\', '/')
            ahora = P.iso(time.time() - 60)
            escribir(os.path.join(t, 'c', 's1.jsonl'), titulo('Pagos') + usuario('Haz pagos', cwd)
                     + asistente('r1', modelo='claude-opus-5-5', ts=ahora, salida=50))
            escribir(os.path.join(t, 'c', 's1', 'subagents', 'agent-a.jsonl'),
                     asistente('q1', modelo='claude-haiku-5-5', ts=ahora, salida=5))
            escribir(os.path.join(t, 'c', 'o1.jsonl'), titulo('Coordinar', 'o1') + usuario('x', cwd, 'o1')
                     + asistente('r2', sid='o1', ts=ahora))
            config(datos, [{'id': 'alfa', 'nombre': 'Alfa', 'repo': repo, 'pulso': 'docs/PULSO.md'},
                           {'id': 'beta', 'nombre': 'Beta', 'repo': os.path.join(d, 'no-existe')}],
                   orquestadoras=[{'titulo': 'Coordinar'}])
            escribir(os.path.join(datos, 'buzon', 'alfa', 'i.json'), json.dumps(
                {'proyecto': 'alfa', 'sesion': 'Pagos', 'tipo': 'estado', 'texto': 't', 'complejidad': 'C1',
                 'fase': 'F1', 'avance': 40}))
            cod, out, _ = ejecutar(['recoger', '--datos', datos])
            self.assertEqual(cod, 0)
            est = leer(os.path.join(datos, 'estado.json'))
            self.assertTrue(est['proyectos']['alfa']['ok'])
            self.assertFalse(est['proyectos']['beta']['ok'])
            self.assertEqual(est['proyectos']['alfa']['transcripts']['principales'], 1)
            self.assertEqual(est['proyectos']['alfa']['transcripts']['subagentes'], 1)
            self.assertEqual(est['orquestadoras']['principales'], 1)
            ruta_panel = os.path.join(datos, 'proyectos', 'alfa', 'panel.json')
            self.assertLess(os.path.getsize(ruta_panel), 256 * 1024)
            panel = leer(ruta_panel)
            fila = panel['sesiones']['filas'][0]
            self.assertEqual((fila['sesion'], fila['estado'], fila['avance'], fila['nivel'], fila['desajuste']),
                             ('Pagos', 'En marcha', 40, 'C1', 'caro'))
            res = leer(os.path.join(datos, 'resumen.json'))
            alfa = next(p for p in res['proyectos'] if p['id'] == 'alfa')
            self.assertEqual((alfa['pulso']['siguiente'], alfa['pulso']['espera']), ('Exportar a CSV', 1))
            self.assertTrue(next(p for p in res['proyectos'] if p['id'] == 'beta')['error'])
            orq = leer(os.path.join(datos, 'orquestadoras.json'))
            self.assertEqual(orq['orquestadoras'][0]['sesionIds'], ['o1'])
            medido = leer(os.path.join(datos, 'proyectos', 'alfa', 'medido.json'))
            self.assertEqual(set(medido), {'meta', 'ref', 'commit', 'pulso', 'tablas'})
            fm = medido['tablas']['sesiones'][0]
            self.assertFalse([k for k in fm if k.startswith('_')] + [k for k in ('cwd',) if k in fm])
            self.assertEqual(fm['modelos']['claude-opus-5-5']['principal']['tokens_salida'], 50)
            self.assertEqual(fm['modelos']['claude-haiku-5-5']['subagentes']['tokens_salida'], 5)
            self.assertEqual((fm['complejidad']['nivel'], fm['nivel_modelo']), ('C1', 'haiku'))
            self.assertEqual([x['familia'] for x in fila['mezcla']], ['opus'])
            self.assertEqual([x['familia'] for x in fila['mezclaSub']], ['haiku'])
            m = os.path.getmtime(ruta_panel)
            time.sleep(0.05)
            ejecutar(['recoger', '--datos', datos])
            self.assertEqual(os.path.getmtime(ruta_panel), m)  # sin cambios no se reescribe

    def test_recogida_fallida_sale_con_1_y_lo_deja_en_estado(self):
        for contenido in ('{ esto no es json', json.dumps({'version': 2, 'proyectos': [
                {'id': 'alfa', 'nombre': 'A', 'repo': os.path.abspath('/repos/alfa'), 'pulso': os.path.abspath('/x.md')}]})):
            with self.subTest(contenido=contenido[:20]), tempfile.TemporaryDirectory() as d:
                escribir(os.path.join(d, 'config.json'), contenido)
                cod, out, err = ejecutar(['recoger', '--datos', d])
                self.assertEqual(cod, 1)
                self.assertIn('Recogida fallida', err)
                est = leer(os.path.join(d, 'estado.json'))
                self.assertFalse(est['ultimaRecogida']['ok'])
                self.assertTrue(est['ultimaRecogida']['motivo'])
                self.assertFalse(os.path.exists(os.path.join(d, '.bloqueo')))  # el bloqueo se suelta


class ValidarArreglos(unittest.TestCase):
    """§6.2.b.1: asignaciones y guarda (errores de forma, avisos y el título inexistente como aviso)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name
        self.plantilla = os.path.join(self.d, 'FORMA.md')
        escribir(self.plantilla, '## 8. Guarda de versiones\n')
        self.alfa = {'id': 'alfa', 'nombre': 'Alfa', 'repo': self.d}

    def tearDown(self):
        self.tmp.cleanup()

    def validar(self, **extra):
        config(self.d, [self.alfa], **extra)
        return ejecutar(['validar', '--datos', self.d])

    def test_errores_de_asignaciones(self):
        cod, out, _ = self.validar(asignaciones=[
            {'id': 'abcdef12', 'titulo': 'x', 'destino': 'alfa'}, {'destino': 'alfa'},
            {'id': 'ABC', 'destino': 'alfa'}, {'id': 'abcdef12', 'destino': 'gamma'}])
        self.assertEqual(cod, 1)
        for k in ('asignaciones[0]:', 'asignaciones[1]:', 'asignaciones[2].id', 'asignaciones[3].destino'):
            self.assertIn(f'error: {k}', out)
        self.assertIn('error: asignaciones: debe ser una lista', self.validar(asignaciones={})[1])

    def test_errores_de_guarda(self):
        self.assertIn('error: guarda: debe ser un objeto', self.validar(guarda='x')[1])
        cod, out, _ = self.validar(guarda={'orquestadora': 3, 'modo': 'otro', 'plantilla': '', 'enPrompt': 'sí'})
        self.assertEqual(cod, 1)
        for k in ('guarda.orquestadora', 'guarda.modo', 'guarda.plantilla', 'guarda.enPrompt'):
            self.assertIn(f'error: {k}', out)
        self.assertIn('error: guarda.orquestadora', self.validar(guarda={'plantilla': self.plantilla})[1])

    def test_avisos(self):
        cod, out, _ = self.validar(
            orquestadoras=[{'titulo': 'Coordina', 'cwd': self.d}],
            asignaciones=[{'titulo': 'Coordina', 'destino': 'sinProyecto'}, {'titulo': 'Coordina', 'destino': 'alfa'}],
            guarda={'orquestadora': 'Coordina', 'plantilla': os.path.join(self.d, 'no-existe.md')})
        self.assertEqual(cod, 0, out)
        self.assertIn('aviso: orquestadoras[0]: con «titulo», el «cwd» solo sirve', out)
        self.assertIn('aviso: asignaciones[0].titulo: «Coordina» es el título de una orquestadora', out)
        self.assertIn('aviso: asignaciones[1]: asignación repetida', out)
        self.assertIn('aviso: guarda.plantilla: no existe el fichero', out)

    def test_titulo_inexistente_es_aviso_y_la_recogida_sigue(self):
        cod, out, _ = self.validar(orquestadoras=[{'titulo': 'Coordina'}],
                                   guarda={'orquestadora': 'Renombrada', 'plantilla': self.plantilla})
        self.assertEqual(cod, 0, out)
        self.assertIn('aviso: guarda.orquestadora: «Renombrada» no es el título de ninguna orquestadora', out)
        self.assertNotIn('error:', out)
        cod, _, err = ejecutar(['recoger', '--datos', self.d])
        self.assertEqual(cod, 0, err)
        self.assertTrue(os.path.exists(os.path.join(self.d, 'resumen.json')))

    def test_buena_dice_la_guarda(self):
        cod, out, _ = self.validar(orquestadoras=[{'titulo': 'Coordina'}],
                                   asignaciones=[{'id': 'abcdef12', 'destino': 'orquestadoras', 'nota': 'vieja'}],
                                   guarda={'orquestadora': 'Coordina', 'modo': 'proponer', 'plantilla': self.plantilla,
                                           'enPrompt': False})
        self.assertEqual(cod, 0, out)
        self.assertNotIn('aviso: guarda', out)
        self.assertIn('1 asignaciones', out)
        self.assertEqual(out.strip().splitlines()[-1], 'guarda: Coordina (proponer)')
        self.assertEqual(self.validar()[1].strip().splitlines()[-1], 'guarda: sin configurar')


class InformeArreglos(unittest.TestCase):
    """§6.2.b.2: --sesion-id, --agente-id, deducido y asignaciones."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name
        config(self.d, [{'id': 'alfa', 'nombre': 'Alfa', 'repo': '/repos/alfa'},
                        {'id': 'beta', 'nombre': 'Beta', 'repo': '/repos/beta'}],
               asignaciones=[{'id': 'abcdef12', 'destino': 'beta'}, {'id': 'fedcba98', 'destino': 'sinProyecto'}])

    def tearDown(self):
        self.tmp.cleanup()

    def informe(self, inf, *extra):
        cod, out, err = ejecutar(['informe', '--datos', self.d, *extra], json.dumps(inf))
        if cod != 0:
            return cod, err
        pid = inf.get('proyecto') or next(p for p in ('alfa', 'beta')
                                          if os.path.exists(os.path.join(self.d, 'buzon', p, out.strip() + '.json')))
        return cod, leer(os.path.join(self.d, 'buzon', pid, out.strip() + '.json'))

    def test_ids_y_deducido(self):
        cod, inf = self.informe({'proyecto': 'alfa', 'sesion': 's', 'tipo': 'estado', 'texto': 't'},
                                '--sesion-id', 'sid-1', '--agente-id', 'ag-1')
        self.assertEqual(cod, 0)
        self.assertEqual((inf['sesionId'], inf['agenteId']), ('sid-1', 'ag-1'))
        self.assertNotIn('deducido', inf)  # escrito por la sesión
        cod, inf = self.informe({'sesion': 's', 'tipo': 'estado', 'texto': 't'}, '--cwd', '/repos/alfa/src')
        self.assertEqual((cod, inf['proyecto'], inf['deducido']), (0, 'alfa', True))

    def test_asignaciones(self):
        cod, inf = self.informe({'sesion': 's', 'tipo': 'estado', 'texto': 't'},
                                '--sesion-id', 'abcdef12-0000', '--cwd', '/repos/alfa')
        self.assertEqual((cod, inf['proyecto'], inf['deducido']), (0, 'beta', True))  # la asignación gana al cwd
        cod, err = self.informe({'sesion': 's', 'tipo': 'estado', 'texto': 't'},
                                '--sesion-id', 'fedcba98-0000', '--cwd', '/repos/alfa')
        self.assertEqual(cod, 1)
        self.assertIn('proyecto: falta y la sesión está asignada a sinProyecto', err)

    def test_campos_internos_de_la_entrada_se_descartan(self):
        cod, inf = self.informe({'proyecto': 'alfa', 'sesion': 's', 'tipo': 'estado', 'texto': 't',
                                 'sesionId': 'falso', 'agenteId': 'falso', 'deducido': False})
        self.assertEqual(cod, 0)
        self.assertFalse({'sesionId', 'agenteId', 'deducido'} & set(inf))


class RecogerArreglos(unittest.TestCase):
    """§6.2.b.3: orquestadoras por título, filas históricas, pendientes, respaldo y pistas del buzón."""

    def preparar(self, d, sesiones, proyectos=None, **extra):
        repo = repo_ejemplo(d)
        datos = os.path.join(d, 'datos')
        t = os.path.join(datos, 'transcripts')
        cwd = repo.replace('\\', '/')
        ts = P.iso(time.time() - 60)
        for sid, tit in sesiones:
            escribir(os.path.join(t, 'c', f'{sid}.jsonl'), (titulo(tit, sid) if tit else '') + usuario('x', cwd, sid)
                     + asistente(f'r-{sid}', sid=sid, ts=ts))
        config(datos, proyectos or [{'id': 'alfa', 'nombre': 'Alfa', 'repo': repo}], **extra)
        return repo, datos

    def test_orquestadoras_vivas_e_historicas(self):
        with tempfile.TemporaryDirectory() as d:
            repo, datos = self.preparar(d, [('o1', 'Coordina'), ('abcdef12aa', 'Coordina'), ('s1', 'Otra')],
                                        orquestadoras=[{'titulo': 'Coordina', 'cwd': os.path.join(d, 'otro')}],
                                        asignaciones=[{'id': 'abcdef12', 'destino': 'orquestadoras', 'nota': 'Vieja'}])
            self.assertEqual(ejecutar(['recoger', '--datos', datos])[0], 0)
            orq = leer(os.path.join(datos, 'orquestadoras.json'))['orquestadoras']
            self.assertEqual(orq, [{'titulo': 'Coordina', 'cwdNorm': '', 'sesionIds': ['o1']}])
            res = leer(os.path.join(datos, 'resumen.json'))['orquestadoras']
            self.assertEqual([(o['titulo'], o['sesionIds'], o.get('historica', False)) for o in res],
                             [('Coordina', ['o1'], False), ('Vieja', ['abcdef12aa'], True)])  # una sola vez
            est = leer(os.path.join(datos, 'estado.json'))
            self.assertEqual(est['orquestadoras']['principales'], 2)
            self.assertEqual(est['proyectos']['alfa']['transcripts']['principales'], 1)  # s1, en su proyecto

    def test_pendientes_configurados(self):
        with tempfile.TemporaryDirectory() as d:
            repo, datos = self.preparar(d, [('s1', None)])
            ejecutar(['recoger', '--datos', datos])
            self.assertEqual(leer(os.path.join(datos, 'resumen.json'))['cabecera']['pendientesConfigurados'], 0)
            config(datos, [{'id': 'alfa', 'nombre': 'Alfa', 'repo': repo, 'pendientes': {'fichero': 'BACKLOG.md'}}])
            ejecutar(['recoger', '--datos', datos])
            self.assertEqual(leer(os.path.join(datos, 'resumen.json'))['cabecera']['pendientesConfigurados'], 1)

    def test_pista_del_buzon(self):
        for caso, extra, esperado in (('explícito', {'sesionId': 's1'}, 'front'),
                                      ('sin sesionId', {}, 'erp'),
                                      ('deducido', {'sesionId': 's1', 'deducido': True}, 'erp')):
            with self.subTest(caso), tempfile.TemporaryDirectory() as d:
                repo = os.path.join(d, 'alfa')
                proys = [{'id': 'erp', 'nombre': 'ERP', 'repo': repo},
                         {'id': 'front', 'nombre': 'Front', 'repo': repo, 'subcarpeta': 'web/app'}]
                _, datos = self.preparar(d, [('s1', 'Pagos')], proys)
                escribir(os.path.join(datos, 'buzon', 'front', 'i.json'), json.dumps(
                    {'proyecto': 'front', 'sesion': 'Pagos', 'tipo': 'estado', 'texto': 't',
                     'recibido': P.iso(time.time()), **extra}))
                self.assertEqual(ejecutar(['recoger', '--datos', datos])[0], 0)
                est = leer(os.path.join(datos, 'estado.json'))['proyectos']
                self.assertEqual(est[esperado]['transcripts']['principales'], 1)


class Respaldo(unittest.TestCase):
    def test_respaldo_frente_a_corto(self):
        base = Desajuste().sesion('claude-opus-5-5')
        ap = {'estado': {}, 'complejidad': {'uno': {'nivel': 'C5'}}}
        fila = lambda r: P.filas_sesiones([{**base, 'respaldos': r}], {}, ap, P.BAREMO, 0, P.UMBRALES)[0]
        self.assertEqual((fila(2)['desajuste'], fila(2)['respaldos']), ('respaldo', 2))
        self.assertEqual(fila(0)['desajuste'], 'corto')
        self.assertEqual((fila(None)['desajuste'], fila(None)['respaldos']), ('corto', None))


class Guarda(unittest.TestCase):
    """§6.2.c: guarda de versiones (siembra, novedades, visto y validación de ids)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name
        self.f = os.path.join(self.d, 'transcripts', 'c', 's1.jsonl')
        escribir(self.f, usuario('x', '/trabajo/s1'))
        self.n = 0
        config(self.d, [{'id': 'alfa', 'nombre': 'Alfa', 'repo': self.d}])

    def tearDown(self):
        self.tmp.cleanup()

    def linea(self, modelo='claude-opus-5-5', version=None):
        self.n += 1
        escribir(self.f, asistente(f'r{self.n}', modelo=modelo, version=version), 'a')

    def recoger(self):
        cod, _, err = ejecutar(['recoger', '--datos', self.d])
        self.assertEqual(cod, 0, err)
        return leer(os.path.join(self.d, 'resumen.json'))

    def conocidos(self):
        return leer(os.path.join(self.d, 'conocidos.json'))

    def bytes_conocidos(self):
        with open(os.path.join(self.d, 'conocidos.json'), 'rb') as f:
            return f.read()

    def test_siembra_y_modelo_nuevo(self):
        self.linea(version='2.1.334')
        self.assertEqual(self.recoger()['novedades'], [])
        c = self.conocidos()
        self.assertEqual((c['modelos'], c['menoresCli'], c['vistas'], c['version']), (['claude-opus-5-5'], ['2.1'], [], 1))
        antes = self.bytes_conocidos()
        self.linea('claude-opus-5-6')
        self.assertEqual(self.recoger()['novedades'], [{'tipo': 'modelo', 'valor': 'claude-opus-5-6'}])
        self.assertEqual(self.bytes_conocidos(), antes)  # la recogida no lo pasa a conocidos
        self.assertEqual(self.recoger()['novedades'], [{'tipo': 'modelo', 'valor': 'claude-opus-5-6'}])  # sin duplicar

    def test_cli_por_version_menor(self):
        self.linea(version='2.1.334')
        self.recoger()
        self.linea(version='2.1.400')
        self.assertEqual(self.recoger()['novedades'], [])  # un parche no avisa
        self.linea(version='2.0.9')
        self.assertEqual(self.recoger()['novedades'], [])  # negativa: una menor más vieja tampoco
        self.linea(version='2.2.0')
        self.assertEqual(self.recoger()['novedades'], [{'tipo': 'cli', 'valor': '2.2'}])

    def test_menor_sembrada_en_silencio(self):
        self.linea()
        self.recoger()
        self.assertNotIn('menoresCli', self.conocidos())
        self.linea(version='2.1.334')
        self.assertEqual(self.recoger()['novedades'], [])
        self.assertEqual(self.conocidos()['menoresCli'], ['2.1'])

    def test_conocidos_corrupto(self):
        escribir(os.path.join(self.d, 'conocidos.json'), '{"modelos": 3}')
        self.linea()
        res = self.recoger()
        self.assertEqual(res['novedades'], [])
        self.assertTrue(os.path.exists(os.path.join(self.d, 'conocidos.json.corrupto')))
        self.assertEqual(self.conocidos()['modelos'], ['claude-opus-5-5'])
        self.assertIn('conocidos.json no era válido: apartado y vuelto a sembrar', [a['texto'] for a in res['alertas']])

    def test_visto(self):
        self.linea(version='2.1.334')
        self.recoger()
        self.linea('claude-opus-5-6', version='2.2.1')
        self.assertEqual(len(self.recoger()['novedades']), 2)
        cod, out, _ = ejecutar(['visto', '--datos', self.d])
        self.assertEqual((cod, out.strip()), (0, '2 novedades marcadas como vistas.'))
        c = self.conocidos()
        self.assertIn('claude-opus-5-6', c['modelos'])
        self.assertIn('2.2', c['menoresCli'])
        self.assertEqual([(v['tipo'], v['valor']) for v in c['vistas']], [('cli', '2.2'), ('modelo', 'claude-opus-5-6')])
        self.assertEqual(leer(os.path.join(self.d, 'resumen.json'))['novedades'], [])
        self.assertEqual(self.recoger()['novedades'], [])  # la siguiente ya no las da
        self.assertEqual(ejecutar(['visto', '--datos', self.d])[:2], (0, 'No hay novedades sin ver.\n'))

    def test_visto_con_recogida_en_curso(self):
        ruta = P.tomar_bloqueo(self.d)  # pid vivo: el de esta prueba
        try:
            cod, _, err = ejecutar(['visto', '--datos', self.d, '--espera', '1'])
        finally:
            P.soltar_bloqueo(ruta)
        self.assertEqual(cod, 1)
        self.assertIn('recogida en curso', err)

    def test_ids_que_no_casan_con_el_patron(self):
        for m in ('claude-opus-5-5', 'claude x', 'a"b', 'Opus'):
            self.linea(m)
        self.recoger()
        self.assertEqual(self.conocidos()['modelos'], ['claude-opus-5-5'])  # no se siembran
        for m in ('claude x', 'a"b', 'Opus', 'claude-nuevo-1'):
            self.linea(m)
        self.assertEqual(self.recoger()['novedades'], [{'tipo': 'modelo', 'valor': 'claude-nuevo-1'}])


class MemoriaGuarda(unittest.TestCase):
    """La línea de memoria del panel: memoria del sistema y reservas vivas de la guarda de memoria."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = os.path.join(self.tmp.name, 'guarda')
        self.tabla = os.path.join(self.tmp.name, 'estimaciones.json')
        self.env = mock.patch.dict(os.environ, {'GUARDA_MEMORIA_DIR': self.dir, 'GUARDA_MEMORIA_TABLA': self.tabla})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def reservas(self, lista):
        escribir(os.path.join(self.dir, 'reservas.json'), json.dumps(lista))

    def test_reservas_vivas_con_quien_las_tiene(self):
        t = 1_800_000_000
        self.reservas([
            {'toolUseId': 'a', 'sesion': 'sesion-uno-123456', 'cwd': 'C:/Git/x', 'orden': 'go test ./...', 'tipo': 'go test',
             'gb': 4, 'fondo': False, 'inicio': t - 60, 'caduca': t + 300},
            {'toolUseId': 'b', 'sesion': 'otra', 'cwd': 'C:/Git/y', 'orden': 'dotnet build', 'tipo': 'dotnet',
             'gb': 3, 'fondo': True, 'inicio': t - 900, 'caduca': t - 1},
            'basura', {'gb': 'mucho', 'caduca': 'luego'},
        ])
        escribir(self.tabla, json.dumps({'minRamGB': 10, 'minComprometidaGB': 5}))
        m = P.memoria_guarda({'sesion-uno-123456': {'titulo': 'Carril pagos'}}, t, {'ram': 20.04, 'comprometida': 15.0})
        self.assertEqual(m['ramLibreGb'], 20.0)
        self.assertEqual(m['comprometidaLibreGb'], 15.0)
        self.assertEqual((m['minRamGb'], m['minComprometidaGb']), (10, 5))
        self.assertTrue(m['guardaInstalada'])
        self.assertEqual(len(m['reservas']), 1)
        r = m['reservas'][0]
        self.assertEqual((r['tipo'], r['gb'], r['sesion'], r['quien'], r['cwd']), ('go test', 4.0, 'sesion-u', 'Carril pagos', 'C:/Git/x'))
        self.assertEqual(r['caduca'], P.iso(t + 300))

    def test_sin_guarda_ni_reservas(self):
        m = P.memoria_guarda({}, 1_800_000_000, {'ram': 30, 'comprometida': 20})
        self.assertEqual(m['reservas'], [])
        self.assertFalse(m['guardaInstalada'])
        self.assertEqual((m['minRamGb'], m['minComprometidaGb']), (8, 6))
        self.assertIsNone(P.memoria_guarda({}, 1_800_000_000, None))

    def test_reservas_rotas(self):
        escribir(os.path.join(self.dir, 'reservas.json'), '{roto')
        self.assertEqual(P.memoria_guarda({}, 1, {'ram': 1, 'comprometida': 1})['reservas'], [])

    def test_la_recogida_la_deja_en_el_resumen(self):
        with tempfile.TemporaryDirectory() as d:
            datos = os.path.join(d, 'datos')
            config(datos, [{'id': 'alfa', 'nombre': 'Alfa', 'repo': os.path.join(d, 'no-existe')}])
            ahora = time.time()
            self.reservas([{'sesion': 's', 'cwd': 'C:/Git/x', 'orden': 'go test', 'tipo': 'go test', 'gb': 4,
                            'inicio': ahora, 'caduca': ahora + 300}])
            with mock.patch.object(P.G, 'memoria_sistema', return_value={'ram': 12.0, 'ramTotal': 64.0, 'comprometida': 9.0, 'comprometidaTotal': 80.0}):
                cod, _, err = ejecutar(['recoger', '--datos', datos])
            self.assertEqual(cod, 0, err)
            mem = leer(os.path.join(datos, 'resumen.json'))['memoria']
            self.assertEqual((mem['ramLibreGb'], len(mem['reservas'])), (12.0, 1))
            recursos = {r['recurso']: r['valor'] for r in leer(os.path.join(datos, 'resumen.json'))['recursos']}
            self.assertEqual((recursos['Memoria libre'], recursos['Memoria comprometida libre']), (12.0, 9.0))


if __name__ == '__main__':
    unittest.main()
