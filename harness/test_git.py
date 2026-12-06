import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone

import pulso_git as G
from ayuda_pruebas import escribir, repo_ejemplo, sh

FORMATO = {'actualizado': 'Actualizado:', 'hecho': 'Hecho', 'enCurso': 'En curso', 'falta': 'Falta',
           'espera': 'Espera', 'demo': 'Demo'}
U = {'diasCorrecciones': 3650}
T0 = datetime(2026, 12, 1, tzinfo=timezone.utc)


class Frontera(unittest.TestCase):
    def test_subordenes_que_escriben_se_rechazan(self):
        for args in (('fetch',), ('pull',), ('checkout', 'main'), ('switch', 'x'), ('reset', '--hard'), ('gc',),
                     ('commit', '-m', 'x'), ('worktree', 'add', 'x'), ('worktree', 'prune'), ('update-ref', 'a', 'b'),
                     ('config', 'a', 'b')):
            with self.assertRaises(ValueError, msg=args):
                G.git('/repos/alfa', *args)

    def test_toda_llamada_lleva_no_optional_locks_y_no_cambia_el_repo(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = repo_ejemplo(tmp)
            escribir(os.path.join(repo, 'sucio.txt'), 'x')
            idx = os.path.join(repo, '.git', 'index')
            sh(repo, 'status')  # el status de la propia prueba asienta el index antes de medir
            antes = (os.path.getmtime(idx), sh(repo, 'for-each-ref'), sh(repo, '--no-optional-locks', 'status', '--porcelain'))
            G.LLAMADAS.clear()
            cache: dict = {}
            comun = G.leer_repo(repo, 'main', cache, T0, True, U)
            G.leer_proyecto({'id': 'alfa', 'repo': repo, 'pulso': 'docs/PULSO.md'}, comun, {}, T0, U, FORMATO, [])
            self.assertTrue(G.LLAMADAS)
            self.assertTrue(all(c[:2] == ['git', '--no-optional-locks'] for c in G.LLAMADAS))
            despues = (os.path.getmtime(idx), sh(repo, 'for-each-ref'), sh(repo, '--no-optional-locks', 'status', '--porcelain'))
            self.assertEqual(antes, despues)


class Pulso(unittest.TestCase):
    def test_parser(self):
        from ayuda_pruebas import PULSO
        p = G.parsear_pulso(PULSO, FORMATO)
        self.assertEqual(p['actualizado'], '2026-11-30')
        self.assertEqual(p['por'], 'cronista')
        self.assertEqual(p['enCurso'], ['Pantalla de pagos · rama pagos', 'Informe mensual'])
        self.assertEqual(p['siguiente'], 'Exportar a CSV')
        self.assertEqual(p['espera'], ['Elegir proveedor'])
        q = G.parsear_pulso('# Pulso\n## Espera a alguien\n- Nada\n', FORMATO)
        self.assertEqual((q['falta'], q['espera'], q['siguiente']), ([], [], ''))

    def test_lee_de_origin_main_con_cache_y_sin_fichero(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = repo_ejemplo(tmp)
            viejo = sh(repo, 'rev-parse', 'HEAD~1').strip()
            sh(repo, 'update-ref', 'refs/remotes/origin/main', viejo)  # origin/main por detrás de main
            cache: dict = {}
            comun = G.leer_repo(repo, 'main', {}, T0, True, U)
            self.assertEqual((comun['ref'], comun['commit']), ('origin/main', viejo))
            p = {'id': 'alfa', 'repo': repo, 'pulso': 'docs/PULSO.md'}
            r = G.leer_proyecto(p, comun, cache, T0, U, FORMATO, [])
            self.assertTrue(r['pulso']['existe'])
            self.assertEqual(r['pulso']['ref'], 'origin/main')
            G.LLAMADAS.clear()
            G.leer_proyecto(p, comun, cache, T0, U, FORMATO, [])
            self.assertFalse([c for c in G.LLAMADAS if 'cat-file' in c])  # mismo commit: de la caché
            r = G.leer_proyecto({**p, 'pulso': 'no/HAY.md'}, comun, {}, T0, U, FORMATO, [])
            self.assertFalse(r['pulso']['existe'])
            self.assertTrue(r['pulso']['log'][0].endswith('inicio'))


class Tablas(unittest.TestCase):
    def test_tablas_por_commit_y_subcarpeta(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = repo_ejemplo(tmp)
            sh(repo, 'branch', 'tema')
            escribir(os.path.join(repo, 'src', 'pagos', 'd.ts'), 'y\n')
            sh(repo, 'checkout', '-q', 'tema')
            sh(repo, 'add', '.')
            sh(repo, 'commit', '-q', '-m', 'tema')
            sh(repo, 'checkout', '-q', 'main')
            comun = G.leer_repo(repo, 'main', {}, T0, True, U)
            p = {'id': 'alfa', 'repo': repo, 'moduloProfundidad': 2,
                 'pendientes': {'fichero': 'BACKLOG.md', 'abiertaSi': '^Abierta'},
                 'planes': [{'tipo': 'Plan', 'glob': 'docs/planes/*.md'}],
                 'tests': [{'tipo': 'Unitarios', 'glob': '**/*.test.ts', 'patron': r'\bit\('}]}
            r = G.leer_proyecto(p, comun, {}, T0, U, FORMATO, [('s1', 'uno', 'tema')])
            self.assertEqual([x['abierta'] for x in r['pendientes']], [True, False])
            self.assertEqual(r['tests'], [{'tipo': 'Unitarios', 'modulo': 'src/pagos', 'tests': 2}])
            self.assertEqual(r['planes'][0]['documento'], 'p1')
            self.assertEqual([s['asunto'] for s in r['soluciones']], ['fix: pagos'])
            self.assertEqual(r['modulos_sesion'], [{'sesion_id': 's1', 'sesion': 'uno', 'modulo': 'src/pagos', 'ficheros': 1}])
            r = G.leer_proyecto({'id': 'w', 'repo': repo, 'subcarpeta': 'web'}, comun, {}, T0, U, FORMATO, [])
            self.assertEqual(r['estructura'], [{'carpeta': 'app', 'ficheros': 1}])

    def test_sin_ahead_behind_usa_rev_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = repo_ejemplo(tmp)
            sh(repo, 'update-ref', 'refs/remotes/origin/tema', sh(repo, 'rev-parse', 'HEAD').strip())
            sh(repo, 'update-ref', 'refs/remotes/origin/main', sh(repo, 'rev-parse', 'HEAD~1').strip())
            previa = G._VERSION
            G._VERSION = (2, 40)
            try:
                G.LLAMADAS.clear()
                comun = G.leer_repo(repo, 'main', {}, T0, True, U)
                self.assertTrue([c for c in G.LLAMADAS if 'rev-list' in c])
                self.assertEqual(comun['ramas_sin_integrar'][0]['commits_sin_integrar'], 1)
            finally:
                G._VERSION = previa

    def test_repo_inexistente(self):
        with self.assertRaises(RuntimeError):
            G.leer_repo(os.path.join(tempfile.gettempdir(), 'no-existe-xyz'), 'main', {}, T0, False, U)


class Tamano(unittest.TestCase):
    def test_no_sigue_enlaces_ni_junctions(self):
        with tempfile.TemporaryDirectory() as tmp:
            fuera = os.path.join(tmp, 'fuera')
            dentro = os.path.join(tmp, 'wt')
            escribir(os.path.join(fuera, 'grande.bin'), 'x' * 2_000_000)
            escribir(os.path.join(dentro, 'f.txt'), 'y' * 1_048_576)
            enlace = os.path.join(dentro, 'node_modules')
            if sys.platform == 'win32':
                import _winapi
                _winapi.CreateJunction(fuera, enlace)
            else:
                os.symlink(fuera, enlace)
            self.assertEqual(G.tamano_mb(dentro), 1.0)


if __name__ == '__main__':
    unittest.main()
