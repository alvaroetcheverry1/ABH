"""Ejecución aislada de código generado por agentes (Docker/Colima).

Aislamiento: sin red, sistema de archivos de solo lectura, sin privilegios ni capabilities,
usuario sin privilegios, límites de memoria, CPU, procesos y tiempo. El código entra por stdin,
no se monta nada del host.
"""

import shutil
import subprocess
import uuid
from dataclasses import dataclass
from pathlib import Path

IMAGE = "python:3.12-slim"
MAX_OUT = 20_000


@dataclass
class SandboxResult:
    exit_code: int
    stdout: str
    stderr: str
    timed_out: bool = False


class SandboxUnavailable(Exception):
    pass


def _docker() -> str:
    path = shutil.which("docker") or str(Path.home() / ".local/bin/docker")
    if not Path(path).exists():
        raise SandboxUnavailable("docker no encontrado")
    return path


def run_python(code: str, *, timeout_s: int = 30, memory_mb: int = 512) -> SandboxResult:
    docker = _docker()
    name = f"abe-sbx-{uuid.uuid4().hex[:12]}"
    cmd = [
        docker, "run", "--rm", "-i", "--name", name,
        "--network", "none",
        "--read-only", "--tmpfs", "/tmp:rw,size=64m,noexec",
        "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "--pids-limit", "64", "--memory", f"{memory_mb}m", "--memory-swap", f"{memory_mb}m",
        "--cpus", "1", "--user", "65534:65534",
        "-e", "PYTHONDONTWRITEBYTECODE=1",
        IMAGE, "python", "-I", "-c", "import sys;exec(compile(sys.stdin.read(),'sandbox','exec'))",
    ]
    try:
        p = subprocess.run(cmd, input=code, capture_output=True, text=True, timeout=timeout_s, check=False)
    except subprocess.TimeoutExpired:
        subprocess.run([docker, "kill", name], capture_output=True, check=False)
        return SandboxResult(-1, "", "tiempo excedido", timed_out=True)
    except OSError as exc:
        raise SandboxUnavailable(str(exc)) from exc
    return SandboxResult(p.returncode, p.stdout[:MAX_OUT], p.stderr[:MAX_OUT])
