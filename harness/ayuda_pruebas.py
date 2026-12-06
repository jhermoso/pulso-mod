"""Utilidades comunes de las pruebas del harness (datos de ejemplo, sin rutas reales)."""

from __future__ import annotations

import json
import os
import subprocess


def linea(d: dict) -> str:
    return json.dumps(d, ensure_ascii=False, separators=(',', ':')) + '\n'


def asistente(req: str, modelo: str = 'claude-opus-5-5', salida: int = 10, entrada: int = 5, cache: int = 2,
              ts: str = '2026-12-01T10:00:00Z', esfuerzo: str | None = 'high', cwd: str | None = None,
              sid: str = 's1', rama: str = 'main', editar: str | None = None, version: str | None = None,
              pedido: str | None = None, contenido_extra: list | None = None) -> str:
    """Línea `assistant`; `version` y `pedido` (requestedModel) van en el primer nivel, como en la CLI."""
    contenido = [{'type': 'text', 'text': 'hecho'}]
    if editar:
        contenido.append({'type': 'tool_use', 'name': 'Edit', 'input': {'file_path': editar}})
    contenido += contenido_extra or []
    d = {'type': 'assistant', 'timestamp': ts, 'sessionId': sid, 'requestId': req, 'gitBranch': rama,
         'message': {'model': modelo, 'usage': {'input_tokens': entrada, 'output_tokens': salida,
                                                'cache_read_input_tokens': cache}, 'content': contenido}}
    if esfuerzo:
        d['effort'] = esfuerzo
    if cwd:
        d['cwd'] = cwd
    if version:
        d['version'] = version
    if pedido:
        d['requestedModel'] = pedido
    return linea(d)


def usuario(texto: str, cwd: str, sid: str = 's1', ts: str = '2026-12-01T09:59:00Z') -> str:
    return linea({'type': 'user', 'timestamp': ts, 'sessionId': sid, 'cwd': cwd,
                  'message': {'role': 'user', 'content': texto}})


def titulo(t: str, sid: str = 's1') -> str:
    return linea({'type': 'custom-title', 'customTitle': t, 'sessionId': sid})


def escribir(ruta: str, texto: str, modo: str = 'w') -> None:
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    with open(ruta, modo, encoding='utf-8', newline='') as f:
        f.write(texto)


def sh(repo: str, *args: str) -> str:
    """git para preparar los repositorios de prueba (no pasa por la guarda del harness)."""
    r = subprocess.run(['git', '-C', repo, *args], capture_output=True, text=True,
                       env=dict(os.environ, GIT_AUTHOR_NAME='prueba', GIT_AUTHOR_EMAIL='p@ejemplo.invalid',
                                GIT_COMMITTER_NAME='prueba', GIT_COMMITTER_EMAIL='p@ejemplo.invalid'))
    if r.returncode != 0:
        raise RuntimeError(r.stderr)
    return r.stdout


PULSO = """# Pulso de alfa
Actualizado: 2026-11-30 · por: cronista · commit: abc1234
## Hecho últimamente
- 2026-11-29 · Primera versión
## En curso
- Pantalla de pagos · rama pagos
- Informe mensual
## Falta, por orden
1. Exportar a CSV
2. Revisar permisos
## Espera a la persona
- Elegir proveedor
## Demo
- abrir la app
"""


def repo_ejemplo(carpeta: str) -> str:
    repo = os.path.join(carpeta, 'alfa')
    os.makedirs(repo)
    sh(repo, 'init', '-q', '-b', 'main')
    escribir(os.path.join(repo, 'docs', 'PULSO.md'), PULSO)
    escribir(os.path.join(repo, 'src', 'pagos', 'a.test.ts'), "it('uno')\nit('dos')\n")
    escribir(os.path.join(repo, 'web', 'app', 'b.ts'), 'export {}\n')
    escribir(os.path.join(repo, 'docs', 'planes', 'p1.md'), '# plan\n')
    escribir(os.path.join(repo, 'BACKLOG.md'),
             '| ID | Título | Severidad | Estado |\n|---|---|---|---|\n| B1 | Uno | Alta | Abierta |\n| B2 | Dos | Baja | Cerrada |\n')
    sh(repo, 'add', '.')
    sh(repo, 'commit', '-q', '-m', 'inicio')
    escribir(os.path.join(repo, 'src', 'pagos', 'c.ts'), 'x\n')
    sh(repo, 'add', '.')
    sh(repo, 'commit', '-q', '-m', 'fix: pagos')
    return repo
