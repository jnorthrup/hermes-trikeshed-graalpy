"""Keep GraalPy's native extension libraries mapped until the process exits, as CPython does.

GraalPy 25.6 unmaps an extension's shared library when its context closes. A Rust (PyO3) extension
such as jiter, pydantic-core or cryptography has registered thread-local destructors by then, and
glibc runs them at process exit, inside the unmapped library: the JVM dies with SIGSEGV (exit 134).
CPython never unloads extension modules, so each one is reopened with RTLD_NODELETE as it loads.

The venv's ``trikeshed_graalpy.pth`` installs this in every GraalPy process from the venv, the
``sys.executable`` subprocesses included.
"""

import ctypes
import sys

# glibc <dlfcn.h>; GraalPy's os module lacks RTLD_NOLOAD and RTLD_NODELETE.
_RTLD_LAZY, _RTLD_NOLOAD, _RTLD_NODELETE = 0x1, 0x4, 0x1000
_dlopen = None


def pin(path):
    """Mark an already-loaded shared library as never to be unmapped; True on success."""
    return bool(path) and bool(_dlopen(path.encode(), _RTLD_LAZY | _RTLD_NOLOAD | _RTLD_NODELETE))


def install():
    """Patch the extension loader on GraalPy on Linux only; a no-op elsewhere."""
    global _dlopen
    if sys.implementation.name != "graalpy" or not sys.platform.startswith("linux"):
        return False
    from importlib.machinery import ExtensionFileLoader

    if getattr(ExtensionFileLoader.create_module, "_trikeshed_nodelete", False):
        return True
    libc = ctypes.CDLL(None)
    _dlopen = libc.dlopen
    _dlopen.restype = ctypes.c_void_p
    _dlopen.argtypes = [ctypes.c_char_p, ctypes.c_int]
    create = ExtensionFileLoader.create_module

    def create_module(self, spec):
        module = create(self, spec)
        pin(spec.origin)
        return module

    create_module._trikeshed_nodelete = True
    ExtensionFileLoader.create_module = create_module
    for module in list(sys.modules.values()):
        path = getattr(module, "__file__", None) or ""
        if isinstance(getattr(module, "__loader__", None), ExtensionFileLoader):
            pin(path)
    return True
