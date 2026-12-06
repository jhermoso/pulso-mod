import copy
import json
import os
import tempfile
import unittest
from unittest import mock

import pulso as P
import pulso_gasto as GA
from ayuda_pruebas import escribir, linea
from test_pulso import config, ejecutar


def resp(rid: str, ts: str, entrada: int = 0, escritura: int = 0, salida: int = 0, lectura: int = 0,
         modelo: str = 'claude-opus-5-5', herramienta: dict | None = None, mid: str | None = None) -> str:
    """Línea `assistant` con `usage` completo; `herramienta` añade un bloque tool_use."""
    contenido = [{'type': 'text', 'text': 'hecho'}]
    if herramienta:
        contenido.append({'type': 'tool_use', **herramienta})
    d = {'type': 'assistant', 'timestamp': ts, 'requestId': rid,
         'message': {'id': mid or f'msg-{rid}', 'model': modelo, 'content': contenido,
                     'usage': {'input_tokens': entrada, 'cache_creation_input_tokens': escritura,
                               'output_tokens': salida, 'cache_read_input_tokens': lectura}}}
    return linea(d)


class Gasto(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = os.path.join(self.tmp.name, 'transcripts')

    def tearDown(self):
        self.tmp.cleanup()

    def run_dir(self, rid: str = 'wf_prueba-001', sesion: str = 's1') -> str:
        return os.path.join(self.base, 'proyecto-x', sesion, 'subagents', 'workflows', rid)

    def agente(self, nombre: str, etiqueta: str | None, texto: str, rid: str = 'wf_prueba-001',
               herramientas: list | None = None) -> None:
        d = self.run_dir(rid)
        escribir(os.path.join(d, f'agent-{nombre}.jsonl'), texto)
        if etiqueta is not None:
            escribir(os.path.join(d, f'agent-{nombre}.meta.json'), json.dumps({'description': etiqueta}))
        if herramientas is not None:
            escribir(os.path.join(d, f'agent-{nombre}.prefix.json'),
                     json.dumps({'v': 1, 'state': {'toolNames': herramientas}}))

    def unico(self, **kw) -> dict:
        res = GA.gasto(self.base, **kw)
        self.assertEqual(len(res['runs']), 1)
        return res['runs'][0]

    def test_caso_sintetico_exacto(self):
        # Opus: p = 4, c = 0,20 ($/Mtok); escritura 1,25p = 5; salida 5p = 20.
        self.agente('a', 'constructor v1',
                    resp('r1', '2026-12-01T10:00:00Z', entrada=10, escritura=1000, salida=200) +
                    resp('r2', '2026-12-01T10:01:00Z', entrada=5, escritura=100, salida=50, lectura=2000),
                    herramientas=['Read', 'Edit', 'Bash'])
        self.agente('b', 'auditor-construccion v1',
                    resp('r3', '2026-12-01T10:02:00Z', entrada=3, escritura=3000, salida=100, lectura=500))
        r = self.unico()
        # a: (10·4 + 1000·5 + 200·20) + (5·4 + 100·5 + 50·20 + 2000·0,2) = 9040 + 1920 = 10960
        # b: 3·4 + 3000·5 + 100·20 + 500·0,2 = 17112
        self.assertAlmostEqual(r['porRol']['constructor']['coste'], 10960 / 1e6, delta=1e-9)
        self.assertAlmostEqual(r['porRol']['auditor-construccion']['coste'], 17112 / 1e6, delta=1e-9)
        self.assertAlmostEqual(r['coste'], 28072 / 1e6, delta=1e-9)
        self.assertEqual(r['agentes'], 2)
        self.assertEqual(r['inicio'], '2026-12-01T10:00:00Z')
        self.assertEqual(r['porRol']['constructor']['turnos'], 2)
        self.assertEqual(r['porRol']['constructor']['prefijoMediana'], 1010)
        self.assertEqual(r['porRol']['constructor']['herramientas'], 3)
        self.assertAlmostEqual(r['porVuelta']['v1'], 28072 / 1e6, delta=1e-9)

    def test_lectura_usa_c_y_no_01p(self):
        self.agente('a', 'analista v1', resp('r1', '2026-12-01T10:00:00Z', lectura=1_000_000))
        self.assertAlmostEqual(self.unico()['coste'], 0.20, delta=1e-9)  # no 0,40

    def test_misma_respuesta_en_dos_lineas_cuenta_una_vez(self):
        self.agente('a', 'analista v1',
                    resp('r1', '2026-12-01T10:00:00Z', salida=1000, mid='m1') +
                    resp('r1', '2026-12-01T10:00:01Z', salida=1000, mid='m1',
                         herramienta={'name': 'Edit', 'input': {'file_path': 'x'}}))
        r = self.unico()
        self.assertAlmostEqual(r['coste'], 1000 * 20 / 1e6, delta=1e-9)
        self.assertEqual(r['porRol']['analista']['turnos'], 1)
        self.assertEqual(r['porRol']['analista']['ediciones'], 1)

    def test_synthetic_se_ignora(self):
        self.agente('a', 'analista v1', resp('r1', '2026-12-01T10:00:00Z', salida=1000) +
                    resp('r2', '2026-12-01T10:00:05Z', salida=99999, modelo='<synthetic>'))
        self.assertEqual(self.unico()['porRol']['analista']['turnos'], 1)

    def test_linea_a_medias_no_cuenta(self):
        completa = resp('r2', '2026-12-01T10:01:00Z', salida=5000)
        self.agente('a', 'analista v1', resp('r1', '2026-12-01T10:00:00Z', salida=1000) + completa[:40])
        r = self.unico()
        self.assertAlmostEqual(r['coste'], 1000 * 20 / 1e6, delta=1e-9)

    def test_etiquetas_roles_y_vueltas(self):
        self.agente('a', 'algo raro', resp('r1', '2026-12-01T10:00:00Z', salida=10))
        self.agente('b', 'constructor v2b', resp('r2', '2026-12-01T10:00:00Z', salida=10))
        self.agente('c', 'asesor (fable) ← constructor', resp('r3', '2026-12-01T10:00:00Z', salida=10))
        self.agente('d', 'construir:T1', resp('r4', '2026-12-01T10:00:00Z', salida=10))
        self.agente('e', 'auditor-plan v3', resp('r5', '2026-12-01T10:00:00Z', salida=10))
        r = self.unico()
        self.assertEqual(set(r['porRol']), {'otro', 'constructor', 'asesor', 'ejecutor', 'auditor-plan'})
        self.assertEqual(set(r['porVuelta']), {'v2b', 'v3'})
        self.assertEqual(GA.rol_de('auditor-construccion varbitraje'), 'auditor-construccion')
        self.assertIsNone(GA.vuelta_de('auditor-construccion varbitraje'))

    def test_sin_meta_cuenta_como_sin_etiqueta(self):
        self.agente('a', None, resp('r1', '2026-12-01T10:00:00Z', salida=10))
        self.assertEqual(list(self.unico()['porRol']), ['sin etiqueta'])

    def perdida(self, herramienta: dict, hueco_s: int) -> dict:
        t2 = f'2026-12-01T10:{hueco_s // 60:02d}:{hueco_s % 60:02d}Z'
        self.agente('a', 'constructor v1',
                    resp('r1', '2026-12-01T10:00:00Z', entrada=5, escritura=1000, lectura=50000, salida=10,
                         herramienta=herramienta) +
                    resp('r2', t2, entrada=5, escritura=51000, lectura=0, salida=10))
        return self.unico()['perdidas']

    def test_perdida_tras_sleep_es_espera(self):
        p = self.perdida({'name': 'Bash', 'input': {'command': 'sleep 600'}}, 700)
        self.assertEqual(p['espera']['n'], 1)
        # (51000 − mediana 26000) · 1,25 · 4 / 1e6
        self.assertAlmostEqual(p['espera']['sobrecoste'], 0.125, delta=1e-9)

    def test_perdida_tras_orden_en_segundo_plano(self):
        p = self.perdida({'name': 'Bash', 'input': {'command': 'npm test', 'run_in_background': True}}, 700)
        self.assertEqual(list(p), ['orden_larga_2p'])

    def test_perdida_tras_orden_en_primer_plano_y_otra(self):
        self.assertEqual(list(self.perdida({'name': 'PowerShell', 'input': {'command': 'npm test'}}, 700)),
                         ['orden_larga_1p'])

    def test_categoria_otra(self):
        self.assertEqual(GA.categoria(('Read', {'file_path': 'x'})), 'otra')
        self.assertEqual(GA.categoria(None), 'otra')
        self.assertEqual(GA.categoria(('PowerShell', {'command': 'Start-Sleep 300'})), 'espera')

    def test_hueco_de_200_s_no_es_perdida(self):
        self.assertEqual(self.perdida({'name': 'Bash', 'input': {'command': 'sleep 190'}}, 200), {})

    def test_sin_caida_de_lectura_no_es_perdida(self):
        self.agente('a', 'constructor v1',
                    resp('r1', '2026-12-01T10:00:00Z', escritura=1000, lectura=50000) +
                    resp('r2', '2026-12-01T10:20:00Z', escritura=60000, lectura=40000))
        self.assertEqual(self.unico()['perdidas'], {})

    def test_numero_vuelta(self):
        self.assertEqual(GA.numero_vuelta('v2b'), 2)
        self.assertEqual(GA.numero_vuelta('v10'), 10)
        self.assertIsNone(GA.numero_vuelta(None))
        self.assertIsNone(GA.numero_vuelta('x'))

    def test_vuelta_max_por_rol(self):
        for i, et in enumerate(['constructor v1', 'constructor v2b', 'auditor-plan v3', 'analista']):
            self.agente(f'a{i}', et, resp(f'r{i}', '2026-12-01T10:00:00Z', salida=10))
        pr = self.unico()['porRol']
        self.assertEqual(pr['constructor']['vueltaMax'], 2)
        self.assertEqual(pr['auditor-plan']['vueltaMax'], 3)
        self.assertIsNone(pr['analista']['vueltaMax'])

    def test_perdidas_por_rol(self):
        self.agente('b', 'analista v1', resp('rb', '2026-12-01T10:00:00Z', salida=10))
        self.perdida({'name': 'Bash', 'input': {'command': 'sleep 600'}}, 700)
        r = self.unico()
        self.assertEqual(r['porRol']['constructor']['perdidas']['n'], 1)
        self.assertAlmostEqual(r['porRol']['constructor']['perdidas']['sobrecoste'], 0.125, delta=1e-9)
        self.assertEqual(r['porRol']['analista']['perdidas'], {'n': 0, 'sobrecoste': 0.0})

    def test_total_por_rol_maximo_y_suma(self):
        self.agente('a', 'constructor v1',
                    resp('r1', '2026-12-01T10:00:00Z', entrada=5, escritura=1000, lectura=50000, salida=10,
                         herramienta={'name': 'Bash', 'input': {'command': 'sleep 600'}}) +
                    resp('r2', '2026-12-01T10:11:40Z', entrada=5, escritura=51000, lectura=0, salida=10),
                    rid='wf_a-1')
        self.agente('b', 'constructor v3', resp('r3', '2026-12-01T10:00:00Z', salida=10), rid='wf_b-2')
        t = GA.gasto(self.base)['total']
        self.assertEqual(t['porRol']['constructor']['vueltaMax'], 3)
        self.assertEqual(sum(p['perdidas']['n'] for p in t['porRol'].values()), 1)
        self.assertEqual(sum(p['n'] for p in t['perdidas'].values()), 1)

    def test_filtros_run_y_desde(self):
        self.agente('a', 'analista v1', resp('r1', '2026-10-01T10:00:00Z', salida=10), rid='wf_viejo-1')
        self.agente('b', 'analista v1', resp('r2', '2026-12-01T10:00:00Z', salida=10), rid='wf_nuevo-2')
        self.assertEqual([r['id'] for r in GA.gasto(self.base)['runs']], ['wf_viejo-1', 'wf_nuevo-2'])
        self.assertEqual([r['id'] for r in GA.gasto(self.base, desde='2026-11-01')['runs']], ['wf_nuevo-2'])
        self.assertEqual([r['id'] for r in GA.gasto(self.base, run='wf_viejo')['runs']], ['wf_viejo-1'])
        self.assertEqual([r['id'] for r in GA.gasto(self.base, antes='2026-12-01T10:00:00Z')['runs']], ['wf_viejo-1'])
        self.assertEqual([r['id'] for r in GA.gasto(self.base, antes='2026-12-01T10:00:01Z')['runs']],
                         ['wf_viejo-1', 'wf_nuevo-2'])
        self.assertEqual(GA.gasto(self.base, desde='2026-11-01', antes='2026-12-01T10:00:00Z')['runs'], [])
        self.assertEqual(GA.gasto(self.base, antes='2026-12-01T10:00:00Z')['total']['agentes'], 1)
        self.assertEqual(GA.gasto(self.base)['total']['runs'], 2)
        self.assertEqual(GA.gasto(self.base)['total']['agentes'], 2)

    def test_buscar_run(self):
        for rid in ('wf_x-1', 'wf_x-10', 'wf_y-2'):
            self.agente('a', 'analista v1', resp('r1', '2026-12-01T10:00:00Z', salida=10), rid=rid)
        os.makedirs(self.run_dir('wf_z-3'))
        ids = lambda w: [i for i, _ in GA.buscar_run(self.base, w)]
        self.assertEqual(ids('wf_x-1'), ['wf_x-1'])
        self.assertEqual(ids('wf_x'), ['wf_x-1', 'wf_x-10'])
        self.assertEqual(ids('wf_y'), ['wf_y-2'])
        self.assertEqual(ids('wf_z'), [])
        self.assertEqual(ids('wf_no'), [])


BASE = {'runs': [
    {'id': 'wf_b1', 'coste': 10.0, 'porRol': {'constructor': {'vueltaMax': 1}}, 'porVuelta': {'v1': 10.0}},
    {'id': 'wf_b2', 'coste': 30.0, 'porRol': {'constructor': {'vueltaMax': 3}},
     'porVuelta': {'v1': 1.0, 'v3': 2.0, 'v2b': 1.0}},
    {'id': 'wf_b3', 'coste': 20.0, 'porRol': {'constructor': {'vueltaMax': 2}}, 'porVuelta': {'v2': 1.0}},
    {'id': 'wf_b4', 'coste': 999.0, 'porRol': {'analista': {'vueltaMax': 5}}, 'porVuelta': {'v5': 1.0}}],
    'total': {'runs': 4, 'agentes': 10, 'coste': 1059.0, 'porRol': {
        'constructor': {'agentes': 4, 'coste': 8.0, 'turnos': 80, 'prefijoMediana': 50000,
                        'perdidas': {'n': 2, 'sobrecoste': 1.0}},
        'otro': {'agentes': 1, 'coste': 1.0, 'turnos': 10, 'prefijoMediana': 1000,
                 'perdidas': {'n': 0, 'sobrecoste': 0.0}}}}}
RUN = {'id': 'wf_r-1', 'inicio': '2026-12-04T10:00:00Z', 'agentes': 4, 'coste': 33.0,
       'porVuelta': {'v1': 1.0, 'v2': 1.0}, 'porRol': {
           'constructor': {'agentes': 2, 'coste': 6.0, 'turnos': 40, 'prefijoMediana': 40000, 'vueltaMax': 2,
                           'perdidas': {'n': 1, 'sobrecoste': 0.25}},
           'ejecutor': {'agentes': 1, 'coste': 1.0, 'turnos': 10, 'prefijoMediana': 30000, 'vueltaMax': None,
                        'perdidas': {'n': 0, 'sobrecoste': 0.0}},
           'otro': {'agentes': 1, 'coste': 0.5, 'turnos': 5, 'prefijoMediana': 1000, 'vueltaMax': None,
                    'perdidas': {'n': 0, 'sobrecoste': 0.0}}}}
METRICAS = ('prefijo', 'costeTurno', 'costeAgente', 'vueltas', 'perdidasAgente', 'sobrecosteAgente')
# JSON con runs y total.porRol pero sin la forma de gasto --json: leer_base los rechaza con ValueError
MALAS_BASES = (
    '{"runs": [1], "total": {"porRol": {}}}',
    '{"runs": [], "total": {"porRol": {"constructor": 5}}}',
    '{"runs": [{"id": "x", "porRol": {"constructor": {}}}], "total": {"porRol": {}}}',
    '{"runs": [{"coste": 1, "porRol": {"constructor": 3}}], "total": {"porRol": {}}}',
    '{"runs": [{"coste": 1, "porRol": {}, "porVuelta": []}], "total": {"porRol": {}}}',
    '{"runs": [{"coste": "1", "porRol": {}}], "total": {"porRol": {}}}',
    '{"runs": [], "total": {"porRol": {"constructor": {"agentes": 1, "coste": 1}}}}',
    '{"runs": [], "total": {"porRol": {"constructor": {"agentes": 1, "coste": 1, "turnos": 1,'
    ' "perdidas": 2}}}}',
    '{"runs": [], "total": {"porRol": {"constructor": {"agentes": 1, "coste": 1, "turnos": 1,'
    ' "prefijoMediana": "x"}}}}')


class Comparar(unittest.TestCase):
    def mide(self, m, run, base, pct):
        self.assertAlmostEqual(m['run'], run, delta=1e-9)
        self.assertAlmostEqual(m['base'], base, delta=1e-9)
        self.assertAlmostEqual(m['pct'], pct, delta=1e-9)

    def test_valores(self):
        c = GA.comparar(RUN, BASE)
        self.mide(c['resumen']['coste'], 33, 20, 65.0)
        self.mide(c['resumen']['vueltas'], 2, 2, 0.0)
        self.assertEqual(c['base']['runsConstructor'], 3)
        k = c['porRol']['constructor']
        self.mide(k['prefijo'], 40000, 50000, -20.0)
        self.mide(k['costeTurno'], 0.15, 0.1, 50.0)
        self.mide(k['costeAgente'], 3.0, 2.0, 50.0)
        self.mide(k['vueltas'], 2, 2, 0.0)
        self.mide(k['perdidasAgente'], 0.5, 0.5, 0.0)
        self.mide(k['sobrecosteAgente'], 0.125, 0.25, -50.0)
        self.assertEqual(list(c['porRol']), ['constructor', 'ejecutor', 'otro'])

    def test_sin_base_por_rol(self):
        c = GA.comparar(RUN, BASE)
        for rol in ('ejecutor', 'otro'):
            for m in METRICAS:
                self.assertIsNone(c['porRol'][rol][m]['base'])
                self.assertIsNone(c['porRol'][rol][m]['pct'])
        self.assertIsNotNone(c['porRol']['ejecutor']['prefijo']['run'])

    def test_sin_etiqueta_sin_base(self):
        r, b = copy.deepcopy(RUN), copy.deepcopy(BASE)
        r['porRol'][GA.SIN_ETIQUETA] = copy.deepcopy(r['porRol']['otro'])
        b['total']['porRol'][GA.SIN_ETIQUETA] = copy.deepcopy(b['total']['porRol']['otro'])
        k = GA.comparar(r, b)['porRol'][GA.SIN_ETIQUETA]
        for m in METRICAS:
            self.assertIsNone(k[m]['base'], m)
            self.assertIsNone(k[m]['pct'], m)
        self.assertEqual(k['prefijo']['run'], 1000)

    def test_base_antigua(self):
        b = copy.deepcopy(BASE)
        for v in b['total']['porRol'].values():
            del v['perdidas']
        for r in b['runs']:
            for v in r['porRol'].values():
                del v['vueltaMax']
        k = GA.comparar(RUN, b)['porRol']['constructor']
        for m in ('vueltas', 'perdidasAgente', 'sobrecosteAgente'):
            self.assertIsNone(k[m]['base'])
        self.assertEqual(k['prefijo']['base'], 50000)

    def test_turnos_cero(self):
        b = copy.deepcopy(BASE)
        b['total']['porRol']['constructor']['turnos'] = 0
        m = GA.comparar(RUN, b)['porRol']['constructor']['costeTurno']
        self.assertIsNone(m['base'])
        self.assertIsNone(m['pct'])

    def test_sin_runs_con_constructor(self):
        b = copy.deepcopy(BASE)
        b['runs'] = b['runs'][3:]
        c = GA.comparar(RUN, b)
        self.assertIsNone(c['resumen']['coste']['base'])
        self.assertEqual(c['base']['runsConstructor'], 0)

    def test_leer_base(self):
        with tempfile.TemporaryDirectory() as d:
            ruta = os.path.join(d, 'b.json')
            escribir(ruta, json.dumps(BASE))
            self.assertEqual(GA.leer_base(ruta), BASE)
            with self.assertRaises(OSError):
                GA.leer_base(os.path.join(d, 'no.json'))
            for txt in ('{', '{"runs": []}', '[]') + MALAS_BASES:
                escribir(ruta, txt)
                with self.assertRaises(ValueError, msg=txt):
                    GA.leer_base(ruta)
            b = copy.deepcopy(BASE)
            for v in b['total']['porRol'].values():
                del v['perdidas']
            for r in b['runs']:
                for v in r['porRol'].values():
                    del v['vueltaMax']
            escribir(ruta, json.dumps(b))
            self.assertEqual(GA.leer_base(ruta), b)

    def test_texto(self):
        t = GA.a_texto_comparar(GA.comparar(RUN, BASE))
        self.assertTrue(t.splitlines()[0].startswith('COMPARAR wf_r-1'))
        self.assertIn('+50.0 %', t)
        self.assertIn('—', [l for l in t.splitlines() if 'ejecutor' in l][0])
        self.assertLess(t.index('constructor'), t.index('ejecutor'))


class Orden(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name
        config(self.d, [{'id': 'alfa', 'nombre': 'Alfa', 'repo': '/repos/alfa'}])
        self.base = os.path.join(self.d, 'transcripts')

    def tearDown(self):
        self.tmp.cleanup()

    def test_json_y_texto(self):
        d = os.path.join(self.base, 'p', 's', 'subagents', 'workflows', 'wf_x-1')
        escribir(os.path.join(d, 'agent-a.jsonl'), resp('r1', '2026-12-01T10:00:00Z', salida=1000))
        escribir(os.path.join(d, 'agent-a.meta.json'), json.dumps({'description': 'constructor v1'}))
        cod, out, _ = ejecutar(['gasto', '--datos', self.d, '--json'])
        self.assertEqual(cod, 0)
        j = json.loads(out)
        self.assertEqual(j['runs'][0]['id'], 'wf_x-1')
        self.assertEqual(set(j['runs'][0]), {'id', 'inicio', 'agentes', 'coste', 'porRol', 'porVuelta', 'perdidas'})
        self.assertEqual(set(j['runs'][0]['porRol']['constructor']),
                         {'agentes', 'coste', 'turnos', 'prefijoMediana', 'ediciones', 'herramientas',
                          'vueltaMax', 'perdidas'})
        self.assertAlmostEqual(j['total']['coste'], 0.02, delta=1e-4)
        cod, out, _ = ejecutar(['gasto', '--datos', self.d])
        self.assertEqual(cod, 0)
        self.assertIn('TOTAL  1 runs', out)
        self.assertNotIn('hecho', out)  # nunca contenido de mensajes

    def test_ruta_inexistente_devuelve_2(self):
        cod, _, err = ejecutar(['gasto', '--datos', self.d])
        self.assertEqual(cod, 2)
        self.assertIn('transcripts', err)

    def test_sin_runs_devuelve_2(self):
        os.makedirs(self.base)
        cod, _, err = ejecutar(['gasto', '--datos', self.d, '--run', 'wf_no'])
        self.assertEqual(cod, 2)
        self.assertIn('ningún run', err)

    def test_desde_mal_formada_devuelve_2(self):
        os.makedirs(self.base)
        self.assertEqual(ejecutar(['gasto', '--datos', self.d, '--desde', 'ayer'])[0], 2)

    def test_antes_mal_formada_devuelve_2(self):
        os.makedirs(self.base)
        self.assertEqual(ejecutar(['gasto', '--datos', self.d, '--antes', '2026-12-03'])[0], 2)

    def run_x(self, rid='wf_x-1'):
        d = os.path.join(self.base, 'p', 's', 'subagents', 'workflows', rid)
        escribir(os.path.join(d, 'agent-a.jsonl'), resp('r1', '2026-12-01T10:00:00Z', salida=1000))
        escribir(os.path.join(d, 'agent-a.meta.json'), json.dumps({'description': 'constructor v1'}))

    def base_json(self, texto=None):
        if texto is None:
            texto = json.dumps({'runs': [{'id': 'wf_b', 'coste': 10.0, 'porRol': {'constructor': {'vueltaMax': 1}},
                                          'porVuelta': {'v1': 10.0}}],
                                'total': {'runs': 1, 'agentes': 1, 'coste': 10.0,
                                          'porRol': {'constructor': {'agentes': 1, 'coste': 10.0, 'turnos': 100,
                                                                     'prefijoMediana': 1000,
                                                                     'perdidas': {'n': 0, 'sobrecoste': 0.0}}}}})
        ruta = os.path.join(self.d, 'base.json')
        escribir(ruta, texto)
        return ruta

    def test_comparar_json_y_texto(self):
        self.run_x()
        ruta = self.base_json()
        cod, out, _ = ejecutar(['gasto', '--datos', self.d, '--comparar', 'wf_x', '--base', ruta, '--json'])
        self.assertEqual(cod, 0)
        j = json.loads(out)
        self.assertEqual(set(j), {'run', 'base', 'resumen', 'porRol'})
        self.assertEqual(j['run']['id'], 'wf_x-1')
        self.assertAlmostEqual(j['porRol']['constructor']['costeTurno']['base'], 0.1)
        cod, out, _ = ejecutar(['gasto', '--datos', self.d, '--comparar', 'wf_x', '--base', ruta])
        self.assertEqual(cod, 0)
        self.assertIn('COMPARAR wf_x-1', out)
        self.assertNotIn('hecho', out)

    def test_comparar_base_por_defecto(self):
        self.run_x()
        ruta = self.base_json()
        with mock.patch.object(P, 'base_por_defecto', return_value=ruta):
            self.assertEqual(ejecutar(['gasto', '--datos', self.d, '--comparar', 'wf_x'])[0], 0)
        with mock.patch.object(P, 'base_por_defecto', return_value=os.path.join(self.d, 'no-existe.json')):
            cod, _, err = ejecutar(['gasto', '--datos', self.d, '--comparar', 'wf_x'])
        self.assertEqual(cod, 2)
        self.assertIn('--base', err)

    def test_base_por_defecto_ruta(self):
        r = P.base_por_defecto()
        self.assertTrue(os.path.isabs(r))
        cola = os.path.join('docs', 'trabajo', 'ahorro-arnes', 'linea-base-v2.json')
        self.assertTrue(r.endswith(cola))
        # La raíz es la carpeta que contiene la del mod (en el repositorio de origen, el que tiene mod/).
        raiz = r[:-len(cola)]
        self.assertEqual(os.path.normcase(os.path.abspath(raiz)),
                         os.path.normcase(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(P.__file__))))))

    def test_base_por_defecto_copia_instalada(self):
        # Fuera del repositorio (copia instalada del mod) vale la de la carpeta de datos, si existe.
        en_datos = os.path.join(self.d, 'linea-base-v2.json')
        with mock.patch.object(P.os.path, 'isfile', side_effect=lambda p: p == en_datos):
            self.assertEqual(P.base_por_defecto(self.d), en_datos)
        with mock.patch.object(P.os.path, 'isfile', return_value=False):
            self.assertTrue(P.base_por_defecto(self.d).endswith('linea-base-v2.json'))
            self.assertNotEqual(P.base_por_defecto(self.d), en_datos)
        self.assertNotEqual(P.base_por_defecto(self.d), en_datos)  # en el repositorio manda la del repo

    def test_comparar_negativas(self):
        self.run_x()
        ruta = self.base_json()
        b = ['gasto', '--datos', self.d]
        cod, _, err = ejecutar(b + ['--comparar', 'wf_no', '--base', ruta])
        self.assertEqual(cod, 2)
        self.assertIn('ningún run', err)
        for extra in (['--run', 'wf_x', '--comparar', 'wf_x', '--base', ruta],
                      ['--comparar', 'wf_x', '--desde', '2026-12-01', '--base', ruta],
                      ['--comparar', 'wf_x', '--antes', '2026-12-01T00:00:00Z', '--base', ruta],
                      ['--base', ruta]):
            self.assertEqual(ejecutar(b + extra)[0], 2, extra)
        cod, _, err = ejecutar(b + ['--comparar', 'wf_x', '--base', os.path.join(self.d, 'nada.json')])
        self.assertEqual(cod, 2)
        self.assertIn('--base', err)
        for texto in ('{', '{"runs": []}', '{"runs": [], "total": {}}', '[]') + MALAS_BASES:
            cod, _, err = ejecutar(b + ['--comparar', 'wf_x', '--base', self.base_json(texto)])
            self.assertEqual(cod, 2, texto)
            self.assertIn('--base', err)
            if texto != '{':
                self.assertIn('no es una salida de gasto --json', err)

    def test_comparar_varios_runs(self):
        self.run_x('wf_x-1')
        self.run_x('wf_x-10')
        b = ['gasto', '--datos', self.d, '--base', self.base_json()]
        cod, _, err = ejecutar(b + ['--comparar', 'wf_x'])
        self.assertEqual(cod, 2)
        self.assertIn('casan varios runs: wf_x-1, wf_x-10', err)
        cod, out, _ = ejecutar(b + ['--comparar', 'wf_x-1', '--json'])
        self.assertEqual(cod, 0)
        self.assertEqual(json.loads(out)['run']['id'], 'wf_x-1')


if __name__ == '__main__':
    unittest.main()
