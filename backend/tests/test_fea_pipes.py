"""gmsh.initialize() sets SIGPIPE back to the operating system's default. After FORGE meshes a part, a write to a closed
connection must still be an ordinary BrokenPipeError, never the end of the process (it ended the test run once)."""
import ctypes
import signal
import threading

import cadquery as cq
import pytest

from forge import fea

pytestmark = pytest.mark.skipif(not hasattr(signal, "SIGPIPE"), reason="no SIGPIPE on this system")


def _at_the_system() -> int:
    """SIGPIPE's disposition as the operating system has it (Python's own table can't see what gmsh did)."""
    libc = ctypes.CDLL(None)
    libc.signal.restype, libc.signal.argtypes = ctypes.c_void_p, [ctypes.c_int, ctypes.c_void_p]
    old = libc.signal(int(signal.SIGPIPE), ctypes.c_void_p(int(signal.SIG_IGN)))
    libc.signal(int(signal.SIGPIPE), ctypes.c_void_p(old))
    return int(old or 0)


def _mesh_a_block() -> None:
    nodes, tets, _ = fea._mesh(cq.Workplane().box(20, 10, 5).val(), 4.0)
    assert len(nodes) and len(tets)


def test_meshing_leaves_broken_pipes_ignored():
    _mesh_a_block()
    assert _at_the_system() == int(signal.SIG_IGN)


def test_meshing_in_another_thread_leaves_them_ignored_too():
    t = threading.Thread(target=_mesh_a_block)
    t.start()
    t.join()
    assert _at_the_system() == int(signal.SIG_IGN)
