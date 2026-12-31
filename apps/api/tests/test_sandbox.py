import pytest

from app import sandbox

try:
    sandbox._docker()
    ok = sandbox.run_python("print(1)", timeout_s=120).stdout.strip() == "1"
except Exception:  # noqa: BLE001
    ok = False

pytestmark = pytest.mark.skipif(not ok, reason="Docker/sandbox no disponible")


def test_runs_code():
    r = sandbox.run_python("print(2+2)")
    assert r.exit_code == 0 and r.stdout.strip() == "4"


def test_no_network():
    r = sandbox.run_python(
        "import socket\ns=socket.socket();s.settimeout(3)\n"
        "try:\n s.connect(('1.1.1.1',80));print('CONNECTED')\nexcept Exception as e:\n print('BLOCKED')"
    )
    assert "BLOCKED" in r.stdout and "CONNECTED" not in r.stdout


def test_filesystem_read_only_and_no_host_access():
    r = sandbox.run_python(
        "import os\n"
        "try:\n open('/etc/x','w').write('a');print('WROTE')\nexcept Exception:\n print('RO')\n"
        "print(os.path.exists('/Users'))"
    )
    assert "RO" in r.stdout and "WROTE" not in r.stdout and "False" in r.stdout


def test_runs_unprivileged():
    r = sandbox.run_python("import os;print(os.getuid())")
    assert r.stdout.strip() == "65534"


def test_timeout_kills_container():
    r = sandbox.run_python("while True: pass", timeout_s=5)
    assert r.timed_out


def test_memory_limit():
    r = sandbox.run_python("x=bytearray(900*1024*1024);print('ALLOCATED')", memory_mb=128)
    assert "ALLOCATED" not in r.stdout and r.exit_code != 0
