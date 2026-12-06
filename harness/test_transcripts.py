import json
import os
import tempfile
import unittest

import pulso_transcripts as T
from ayuda_pruebas import asistente, escribir, titulo, usuario

AHORA = 1796100000.0  # 2026-12-01


def cfg(base: str, proyectos: list[dict], orqs: list[dict] | None = None) -> dict:
    return {'transcripts': base, 'proyectos': proyectos, 'orquestadoras': orqs or [],
            'umbrales': {'pausaMinutos': 5, 'diasCostes': 3650}}


ALFA = {'id': 'alfa', 'nombre': 'Alfa', 'repo': '/repos/alfa'}


class Incremental(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = self.tmp.name
        self.f = os.path.join(self.base, 'carpeta', 's1.jsonl')

    def tearDown(self):
        self.tmp.cleanup()

    def leer(self, cache, proyectos=(ALFA,)):
        return T.leer_transcripts(cfg(self.base, list(proyectos)), cache, AHORA)['sesiones']

    def test_solo_lee_lo_nuevo_y_cuadra(self):
        escribir(self.f, usuario('Haz la pantalla de pagos', '/repos/alfa') + asistente('r1') + asistente('r2', salida=20))
        cache = {}
        s = self.leer(cache)['s1']
        self.assertEqual(s['principal']['claude-opus-5-5'], [30, 10, 4, 2])
        self.assertEqual(s['objetivo'], 'Haz la pantalla de pagos')
        nueva = asistente('r3', salida=5, ts='2026-12-01T10:02:00Z')
        escribir(self.f, nueva, 'a')
        s = self.leer(cache)['s1']
        self.assertEqual(s['bytesLeidos'], len(nueva.encode()))
        self.assertEqual(s['principal']['claude-opus-5-5'][0], 35)
        self.assertEqual(self.leer(cache)['s1']['bytesLeidos'], 0)  # sin cambios no se abre

    def test_truncado_se_relee_entero(self):
        escribir(self.f, usuario('x', '/repos/alfa') + asistente('r1', salida=100) + asistente('r2', salida=100))
        cache = {}
        self.leer(cache)
        escribir(self.f, usuario('x', '/repos/alfa') + asistente('r9', salida=7))
        self.assertEqual(self.leer(cache)['s1']['principal']['claude-opus-5-5'][0], 7)

    def test_linea_a_medias_no_cuenta(self):
        completa = asistente('r2', salida=50)
        escribir(self.f, usuario('x', '/repos/alfa') + asistente('r1') + completa[:30])
        cache = {}
        self.assertEqual(self.leer(cache)['s1']['principal']['claude-opus-5-5'][0], 10)
        escribir(self.f, completa[30:], 'a')
        self.assertEqual(self.leer(cache)['s1']['principal']['claude-opus-5-5'][0], 60)

    def test_peticion_repetida_cuenta_una_vez_entre_lecturas(self):
        escribir(self.f, usuario('x', '/repos/alfa') + asistente('r1') + asistente('r1'))
        cache = {}
        self.leer(cache)
        escribir(self.f, asistente('r1'), 'a')
        s = self.leer(cache)['s1']
        self.assertEqual(s['principal']['claude-opus-5-5'], [10, 5, 2, 1])

    def test_synthetic_no_cuenta_y_desglose(self):
        escribir(self.f, usuario('x', '/repos/alfa') + asistente('r1', modelo='<synthetic>', salida=999)
                 + asistente('r2', modelo='claude-sonnet-5-5', esfuerzo='medium')
                 + asistente('r3', modelo='claude-opus-5-5', salida=30, esfuerzo=None))
        s = self.leer({})['s1']
        self.assertNotIn('<synthetic>', s['principal'])
        self.assertEqual(set(s['principal']), {'claude-sonnet-5-5', 'claude-opus-5-5'})
        self.assertEqual(s['esfuerzos'], {'medium': 1, 'sin_dato': 1})
        self.assertEqual(s['modelo_dominante'], 'opus')

    def test_subagentes_a_cualquier_profundidad_y_otros_ficheros_ignorados(self):
        escribir(self.f, usuario('x', '/repos/alfa') + asistente('r1'))
        sub = os.path.join(self.base, 'carpeta', 's1', 'subagents')
        escribir(os.path.join(sub, 'a', 'agent-1.jsonl'), asistente('q1', modelo='claude-haiku-5-5', salida=3))
        escribir(os.path.join(sub, 'a', 'b', 'c', 'agent-2.jsonl'), asistente('q2', modelo='claude-haiku-5-5', salida=4))
        escribir(os.path.join(sub, 'a', 'agent-1.meta.json'), '{}')
        escribir(os.path.join(sub, 'journal.jsonl'), asistente('q9', salida=1000))
        s = self.leer({})['s1']
        self.assertEqual(s['subagentes'], 2)
        self.assertEqual(s['transcripts'], 3)
        self.assertEqual(s['subagentes_mod']['claude-haiku-5-5'][0], 7)
        self.assertEqual(s['modelo_dominante'], 'opus')  # sólo cuenta el principal


class GuardadoPorTramos(unittest.TestCase):
    def test_una_recogida_cortada_conserva_lo_leido(self):
        with tempfile.TemporaryDirectory() as base:
            for i in range(3):
                escribir(os.path.join(base, 'c', f's{i}.jsonl'),
                         usuario('x', '/repos/alfa', f's{i}') + asistente(f'r{i}', sid=f's{i}', salida=10 + i))
            c = cfg(base, [ALFA])
            instantaneas: list[str] = []
            cache: dict = {}

            class Corte(Exception):
                pass

            def guardar():
                instantaneas.append(json.dumps(cache))  # lo que quedaría en disco
                raise Corte  # el proceso muere justo después del primer guardado

            with self.assertRaises(Corte):
                T.leer_transcripts(c, cache, AHORA, guardar=guardar, cada_s=0)
            self.assertEqual(len(instantaneas), 1)
            guardada = json.loads(instantaneas[0])
            leidos_antes = sum(1 for e in guardada.values() if e['offset'] > 0)
            self.assertEqual(leidos_antes, 1)  # un fichero completo, coherente
            ses = T.leer_transcripts(c, guardada, AHORA)['sesiones']  # la recogida siguiente sigue
            self.assertEqual(sorted(s['principal']['claude-opus-5-5'][0] for s in ses.values()), [10, 11, 12])
            self.assertEqual(sum(1 for s in ses.values() if s['bytesLeidos'] == 0), 1)  # ése no se relee


class Atribucion(unittest.TestCase):
    P = [{'id': 'alfa', 'nombre': 'A', 'repo': '/repos/alfa', 'otrosCheckouts': ['/otros/alfa-copia']},
         {'id': 'beta', 'nombre': 'B', 'repo': '/repos/beta'},
         {'id': 'beta-web', 'nombre': 'BW', 'repo': '/repos/beta', 'subcarpeta': 'web/app'}]

    def test_reglas(self):
        a = lambda c: T.atribuir(c, self.P)
        self.assertEqual(a('/repos/alfa/.claude/worktrees/borrado-123'), 'alfa')  # worktree borrado
        self.assertEqual(a('/OTROS/alfa-copia/src'), 'alfa')
        self.assertEqual(a('/repos/beta'), 'beta')
        self.assertEqual(a('/repos/beta/web/app/src'), 'beta-web')
        self.assertEqual(a('/repos/beta/.claude/worktrees/x/web/app'), 'beta-web')
        self.assertEqual(a('/repos/beta/.claude/worktrees/x/api'), 'beta')
        self.assertIsNone(a('/repos/alfabeto'))

    def test_orquestadora_sin_proyecto_y_repo_compartido(self):
        with tempfile.TemporaryDirectory() as base:
            escribir(os.path.join(base, 'c1', 'o1.jsonl'), titulo('Coordinar', 'o1') + usuario('x', '/repos/alfa/.claude/worktrees/o', 'o1') + asistente('a', sid='o1'))
            escribir(os.path.join(base, 'c1', 'o2.jsonl'), usuario('x', '/coordina', 'o2') + asistente('b', sid='o2'))
            escribir(os.path.join(base, 'c2', 'w1.jsonl'), usuario('x', '/repos/beta/web/app', 'w1') + asistente('c', sid='w1'))
            escribir(os.path.join(base, 'c3', 'n1.jsonl'), usuario('x', '/otra/cosa', 'n1') + asistente('d', sid='n1'))
            escribir(os.path.join(base, 'c3', 'n1', 'subagents', 'agent-z.jsonl'), asistente('e', sid='n1'))
            c = cfg(base, self.P, [{'titulo': 'Coordinar'}, {'cwd': '/coordina'}])
            ses = T.leer_transcripts(c, {}, AHORA)['sesiones']
            self.assertEqual(ses['o1']['clase'], 'orquestadora')  # por título
            self.assertEqual(ses['o2']['clase'], 'orquestadora')  # por cwd
            self.assertEqual((ses['w1']['clase'], ses['w1']['proyecto']), ('proyecto', 'beta-web'))
            self.assertEqual(ses['n1']['clase'], 'sinProyecto')
            self.assertEqual(ses['n1']['subagentes'], 1)
            self.assertEqual(ses['n1']['subagentes_mod'], {})  # de una sesión sin proyecto no se leen
            self.assertEqual(sum(1 for s in ses.values() if s['proyecto']), 1)  # una sola vez


def cfg_asig(base: str, proyectos: list[dict], orqs=None, asignaciones=None) -> dict:
    c = cfg(base, proyectos, orqs)
    c['asignaciones'] = asignaciones or []
    return c


def principal(base: str, sid: str, cwd: str, *lineas: str, tit: str | None = None) -> str:
    ruta = os.path.join(base, 'c', f'{sid}.jsonl')
    escribir(ruta, (titulo(tit, sid) if tit else '') + usuario('x', cwd, sid) + ''.join(lineas))
    return ruta


def subagente(base: str, sid: str, nombre: str, *lineas: str) -> str:
    ruta = os.path.join(base, 'c', sid, 'subagents', f'agent-{nombre}.jsonl')
    escribir(ruta, ''.join(lineas))
    return ruta


class Destino(unittest.TestCase):
    """§6.2.a.1, a.2 y a.7: orquestadora por título, asignaciones y la clase entre los pasos 2 y 3."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_orquestadora_titulada_no_se_queda_las_sesiones_de_su_carpeta(self):
        principal(self.base, 'x1', '/repos/alfa', asistente('a', sid='x1'), tit='Otra')
        principal(self.base, 'x2', '/coordina', asistente('b', sid='x2'))
        principal(self.base, 'x3', '/repos/alfa', asistente('c', sid='x3'), tit='Coordinar')
        c = cfg(self.base, [ALFA], [{'titulo': 'Coordinar', 'cwd': '/repos/alfa'}, {'cwd': '/coordina'}])
        ses = T.leer_transcripts(c, {}, AHORA)['sesiones']
        self.assertEqual((ses['x1']['clase'], ses['x1']['proyecto']), ('proyecto', 'alfa'))  # mismo cwd, otro título
        self.assertEqual(ses['x2']['clase'], 'orquestadora')  # entrada sin título: por cwd
        self.assertEqual(ses['x3']['clase'], 'orquestadora')  # por título

    def test_asignaciones(self):
        principal(self.base, 'abcdef12aa', '/otra/cosa', asistente('a', sid='abcdef12aa'))
        principal(self.base, 't1', '/repos/alfa', asistente('b', sid='t1'), tit='Textos')
        sub_t1 = subagente(self.base, 't1', 'z', asistente('q', sid='t1'))
        principal(self.base, 'o1', '/repos/alfa', asistente('c', sid='o1'), tit='Vieja')
        principal(self.base, 'c1', '/repos/alfa', asistente('d', sid='c1'), tit='Coordinar')
        asig = [{'id': 'abcdef12', 'destino': 'alfa'}, {'titulo': 'Textos', 'destino': 'sinProyecto'},
                {'titulo': 'Vieja', 'destino': 'orquestadoras'}, {'id': 'c1', 'destino': 'alfa'}]
        c = cfg_asig(self.base, [ALFA], [{'titulo': 'Coordinar'}], asig)
        cache: dict = {}
        ses = T.leer_transcripts(c, cache, AHORA)['sesiones']
        self.assertEqual((ses['abcdef12aa']['clase'], ses['abcdef12aa']['proyecto'], ses['abcdef12aa']['asignacion']),
                         ('proyecto', 'alfa', 0))  # por prefijo de id
        self.assertEqual((ses['t1']['clase'], ses['t1']['asignacion']), ('sinProyecto', 1))  # por título
        self.assertEqual(ses['t1']['subagentes_mod'], {})
        self.assertEqual(cache[sub_t1]['offset'], 0)  # sus subagentes no se leen
        self.assertEqual((ses['o1']['clase'], ses['o1']['asignacion']), ('orquestadora', 2))
        self.assertEqual((ses['c1']['clase'], ses['c1']['proyecto']), ('proyecto', 'alfa'))  # gana a la orquestadora
        self.assertEqual(ses['c1']['asignacion'], 3)

    P2 = [{'id': 'pa', 'nombre': 'A', 'repo': '/r/x', 'subcarpeta': 'a'},
          {'id': 'pb', 'nombre': 'B', 'repo': '/r/x', 'subcarpeta': 'b'}]

    def test_negativa_sin_proyecto_en_el_paso_2_no_se_reatribuye_en_el_3(self):
        principal(self.base, 'm1', '/r/x', asistente('a', sid='m1'))
        sub = subagente(self.base, 'm1', 'z', asistente('q', sid='m1', editar='/r/x/a/f.ts'))
        cache: dict = {}
        s = T.leer_transcripts(cfg(self.base, self.P2), cache, AHORA)['sesiones']['m1']
        self.assertEqual((s['clase'], s['proyecto']), ('sinProyecto', None))
        self.assertEqual(cache[sub]['offset'], 0)
        self.assertEqual(s['subagentes_mod'], {})

    def test_inversa_un_none_en_el_paso_3_conserva_el_proyecto_del_2(self):
        principal(self.base, 'm2', '/r/x', asistente('a', sid='m2', editar='/r/x/a/1.ts'))
        subagente(self.base, 'm2', 'z', asistente('q', sid='m2', editar='/r/x/b/1.ts'),
                  asistente('q2', sid='m2', editar='/r/x/raiz.ts'))
        s = T.leer_transcripts(cfg(self.base, self.P2), {}, AHORA)['sesiones']['m2']
        self.assertEqual((s['clase'], s['proyecto']), ('proyecto', 'pa'))
        self.assertTrue(s['subagentes_mod'])  # leídos: su gasto cuenta


class Desempate(unittest.TestCase):
    """§6.2.a.3: ERP sin subcarpeta y front con front/react en la misma raíz."""
    P = [{'id': 'erp', 'nombre': 'E', 'repo': '/r/erp'},
         {'id': 'front', 'nombre': 'F', 'repo': '/r/erp', 'subcarpeta': 'front/react'}]

    def a(self, cwd, ficheros=(), pista=None):
        return T.atribuir(cwd, self.P, ficheros, pista)

    def test_reglas(self):
        dentro = [f'/r/erp/front/react/{i}.ts' for i in range(3)]
        self.assertEqual(self.a('/r/erp', dentro + ['/r/erp/api/x.go']), 'front')
        self.assertEqual(self.a('/r/erp', dentro[:1] + ['/r/erp/api/x.go', '/r/erp/a.go', '/r/erp/b.go']), 'erp')
        self.assertEqual(self.a('/r/erp/.claude/worktrees/x', ['/r/erp/.claude/worktrees/x/front/react/a.ts']), 'front')
        self.assertEqual(self.a('/r/erp', (), 'front'), 'front')
        self.assertEqual(self.a('/r/erp/front/react/src', (), 'erp'), 'front')  # el cwd manda sobre la pista
        self.assertEqual(self.a('/r/erp', (), 'otro'), 'erp')  # negativa: pista que no es candidata
        self.assertEqual(self.a('/r/erp'), 'erp')

    def test_pista_por_sesion_en_la_recogida(self):
        with tempfile.TemporaryDirectory() as base:
            principal(base, 's1', '/r/erp', asistente('a', sid='s1'))
            principal(base, 's2', '/r/erp', asistente('b', sid='s2'))
            ses = T.leer_transcripts(cfg(base, self.P), {}, AHORA, pistas={'s1': 'front'})['sesiones']
            self.assertEqual((ses['s1']['proyecto'], ses['s2']['proyecto']), ('front', 'erp'))


class Respaldos(unittest.TestCase):
    """§6.2.a.4 y a.6: requestedModel de primer nivel, una vez por petición, sólo en el principal."""

    def leer(self, base, cache=None):
        return T.leer_transcripts(cfg(base, [ALFA]), {} if cache is None else cache, AHORA)['sesiones']

    def test_cuentas(self):
        with tempfile.TemporaryDirectory() as base:
            en_message = json.loads(asistente('r6', modelo='claude-opus-5-5', sid='s1'))
            en_message['message']['requestedModel'] = 'claude-fable-5-2'
            principal(base, 's1', '/repos/alfa',
                      asistente('r1', modelo='claude-opus-5-5', pedido='claude-fable-5-2', sid='s1'),
                      asistente('r1', modelo='claude-opus-5-5', pedido='claude-fable-5-2', sid='s1'),  # repetida
                      asistente('r2', modelo='claude-opus-5-5', pedido='claude-opus-5-5', sid='s1'),  # iguales
                      asistente('r3', modelo='claude-opus-5-5', sid='s1'),  # sin el campo
                      json.dumps(en_message) + '\n')  # sólo dentro de message: no cuenta
            subagente(base, 's1', 'z', asistente('q1', modelo='claude-sonnet-5-5', pedido='claude-fable-5-2', sid='s1'))
            self.assertEqual(self.leer(base)['s1']['respaldos'], 1)

    def test_cli_sin_campo_da_none(self):
        """Una CLI que no escribe requestedModel no mide: None, nunca un 0 falso; con el campo, 0."""
        with tempfile.TemporaryDirectory() as base:
            principal(base, 's1', '/repos/alfa', asistente('r1', modelo='claude-opus-5-5', sid='s1'))
            principal(base, 's2', '/repos/alfa',
                      asistente('r1', modelo='claude-opus-5-5', pedido='claude-opus-5-5', sid='s2'))
            ses = self.leer(base)
            self.assertIsNone(ses['s1']['respaldos'])
            self.assertEqual(ses['s2']['respaldos'], 0)

    def test_entrada_v2_sin_campo_da_none(self):
        with tempfile.TemporaryDirectory() as base:
            ruta = principal(base, 's1', '/repos/alfa', asistente('r1', sid='s1'))
            cache: dict = {}
            self.leer(base, cache)
            for k in ('respaldos', 'respaldosParcial', 'versiones'):
                del cache[ruta][k]  # como la dejó la versión anterior
            offset = cache[ruta]['offset']
            self.assertIsNone(self.leer(base, cache)['s1']['respaldos'])  # sin nuevos: None
            nueva = asistente('r2', sid='s1', version='2.1.334', ts='2026-12-01T10:01:00Z')
            escribir(ruta, nueva, 'a')
            s = self.leer(base, cache)['s1']  # incremental, sin error
            self.assertEqual(s['bytesLeidos'], len(nueva.encode()))
            self.assertEqual(cache[ruta]['offset'], offset + len(nueva.encode()))
            self.assertIsNone(s['respaldos'])  # parcial y sin ninguno: nunca un 0 sin medir
            self.assertEqual(cache[ruta]['versiones'], ['2.1.334'])


class Versiones(unittest.TestCase):
    """§6.2.a.5: versión de primer nivel, una por menor, en orden numérico y como mucho 20."""

    def res(self, *lineas):
        with tempfile.TemporaryDirectory() as base:
            principal(base, 's1', '/repos/alfa', *lineas)
            return T.leer_transcripts(cfg(base, [ALFA]), {}, AHORA)

    def test_primer_nivel_y_formato(self):
        falsa = [{'type': 'tool_use', 'name': 'Bash', 'input': {'version': '0.16.1', 'command': '"version":"0.16.1"'}}]
        r = self.res(asistente('r1', sid='s1', version='2.1.334', contenido_extra=falsa),
                     asistente('r2', sid='s1', version='2.1'), asistente('r3', sid='s1', version='v2.1.9'),
                     asistente('r4', sid='s1', modelo='<synthetic>', version='2.1.334'))
        self.assertEqual(r['versiones'], ['2.1.334'])
        self.assertEqual(r['modelos'], ['claude-opus-5-5'])  # <synthetic> no entra

    def test_una_por_menor_y_las_20_mas_altas(self):
        r = self.res(*[asistente(f'p{i}', sid='s1', version=f'2.1.{i}') for i in range(30)],
                     asistente('n', sid='s1', version='2.2.0'))
        self.assertEqual(r['versiones'], ['2.1.29', '2.2.0'])
        r = self.res(*[asistente(f'm{i}', sid='s1', version=f'1.{i}.0') for i in range(25)],
                     asistente('n', sid='s1', version='2.2.0'))
        self.assertEqual(len(r['versiones']), 20)
        self.assertIn('2.2.0', r['versiones'])
        self.assertNotIn('1.0.0', r['versiones'])
        self.assertNotIn('1.5.0', r['versiones'])
        self.assertEqual(T.fusionar_versiones(['2.10.0'], '2.9.0'), ['2.9.0', '2.10.0'])


class Desajuste(unittest.TestCase):
    def test_familias(self):
        self.assertEqual(T.familia('claude-opus-5-5'), 'opus')
        self.assertEqual(T.familia('modelo-raro'), 'otro')
        self.assertEqual(T.desajuste('opus', 'haiku'), 'caro')
        self.assertEqual(T.desajuste('haiku', 'fable'), 'corto')
        self.assertIsNone(T.desajuste('sonnet', 'sonnet'))
        self.assertIsNone(T.desajuste('otro', 'opus'))


if __name__ == '__main__':
    unittest.main()
