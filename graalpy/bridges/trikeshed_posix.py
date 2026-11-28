"""Native positional reads for the Hermes modules that call os.pread, which GraalPy 25.6 lacks."""

import ctypes
import errno
import operator
import os
import sys

_pread = None


def pread(fd, length, offset):
    """Call libc pread without seeking, reopening, or closing the caller's fd."""
    fd, length, offset = operator.index(fd), operator.index(length), operator.index(offset)
    if not -(1 << 31) <= fd < (1 << 31):
        raise OverflowError("file descriptor does not fit in C int")
    if length < 0:
        raise ValueError("negative read length")
    if length > sys.maxsize or not -(1 << 63) <= offset < (1 << 63):
        raise OverflowError("positional read argument exceeds native range")
    buffer = ctypes.create_string_buffer(length)
    while True:
        size = _pread(fd, buffer, length, offset)
        if size >= 0:
            return buffer.raw[:size]
        error = ctypes.get_errno()
        if error != errno.EINTR:
            raise OSError(error, os.strerror(error))


# Upstream modules whose positional reads need pread; each keeps its own ``os`` name, so only
# that module sees the adapter and the stock os module stays untouched.
PREAD_MODULES = ("persistence.sqlite._state.dbfile", "tools.environments.local_secret_handoff")


class _Posix:
    def __getattr__(self, name):
        return pread if name == "pread" else getattr(os, name)


def _adapt(module):
    if isinstance(module.os, _Posix):
        return
    if module.os is not os:
        raise RuntimeError(f"{module.__name__} already has a different OS adapter")
    module.os = _Posix()


class _AdaptingLoader:
    def __init__(self, loader):
        self._loader = loader

    def create_module(self, spec):
        return self._loader.create_module(spec)

    def exec_module(self, module):
        self._loader.exec_module(module)
        _adapt(module)

    def __getattr__(self, name):
        return getattr(self._loader, name)


class _AdaptingFinder:
    """Adapt each PREAD_MODULES entry when it is first imported, not eagerly at startup."""

    @staticmethod
    def find_spec(name, path=None, target=None):
        if name not in PREAD_MODULES:
            return None
        for finder in sys.meta_path:
            if isinstance(finder, _AdaptingFinder) or not hasattr(finder, "find_spec"):
                continue
            spec = finder.find_spec(name, path, target)
            if spec is not None:
                if spec.loader is not None:
                    spec.loader = _AdaptingLoader(spec.loader)
                return spec
        return None


def install():
    """Give the modules in PREAD_MODULES a native pread when stock os lacks one."""
    global _pread
    if hasattr(os, "pread"):
        return False
    import __graalpython__
    if __graalpython__.posix_module_backend() != "native":
        raise RuntimeError("native pread requires GraalPy's native POSIX backend")
    if sys.platform not in ("darwin", "linux") or ctypes.sizeof(ctypes.c_void_p) != 8:
        raise NotImplementedError("native pread requires a supported 64-bit POSIX ABI")
    if _pread is None:
        library = ctypes.CDLL(None, use_errno=True)
        _pread = library.pread
        _pread.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_longlong]
        _pread.restype = ctypes.c_ssize_t
    for name in PREAD_MODULES:
        if name in sys.modules:
            _adapt(sys.modules[name])
    if not any(isinstance(f, _AdaptingFinder) for f in sys.meta_path):
        sys.meta_path.insert(0, _AdaptingFinder())
    return True
