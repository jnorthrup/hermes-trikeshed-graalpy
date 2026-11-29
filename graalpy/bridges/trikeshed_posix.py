"""os.pread, os.makedev, os.major and os.minor for the modules that call them; GraalPy 25.6 lacks all four."""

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


# The C library's dev_t encoding (glibc's gnu_dev_* macros; Darwin's 8-bit major, 24-bit minor).
if sys.platform == "darwin":
    def makedev(major, minor):
        return ((operator.index(major) & 0xFF) << 24) | (operator.index(minor) & 0xFFFFFF)

    def major(device):
        return (operator.index(device) >> 24) & 0xFF

    def minor(device):
        return operator.index(device) & 0xFFFFFF
else:
    def makedev(major, minor):
        major, minor = operator.index(major), operator.index(minor)
        return (((major & 0xFFF) << 8) | ((major & 0xFFFFF000) << 32)
                | (minor & 0xFF) | ((minor & 0xFFFFFF00) << 12))

    def major(device):
        device = operator.index(device)
        return ((device >> 8) & 0xFFF) | ((device >> 32) & 0xFFFFF000)

    def minor(device):
        device = operator.index(device)
        return (device & 0xFF) | ((device >> 12) & 0xFFFFFF00)


# Modules that call these; each keeps its own ``os`` name, so only that module sees the adapter
# and the stock os module stays untouched.
ADAPTED_MODULES = ("persistence.sqlite._state.dbfile", "tools.environments.local_secret_handoff",
                 "persistence.sqlite._state.lockowners", "psutil._pslinux")
_MISSING = {}


class _Posix:
    def __getattr__(self, name):
        return _MISSING[name] if name in _MISSING else getattr(os, name)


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
    """Adapt each ADAPTED_MODULES entry when it is first imported, not eagerly at startup."""

    @staticmethod
    def find_spec(name, path=None, target=None):
        if name not in ADAPTED_MODULES:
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
    """Give the modules in ADAPTED_MODULES whichever of the four functions stock os lacks."""
    global _pread
    _MISSING.update((name, function) for name, function in
                    (("pread", pread), ("makedev", makedev), ("major", major), ("minor", minor))
                    if not hasattr(os, name))
    if not _MISSING:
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
    for name in ADAPTED_MODULES:
        if name in sys.modules:
            _adapt(sys.modules[name])
    if not any(isinstance(f, _AdaptingFinder) for f in sys.meta_path):
        sys.meta_path.insert(0, _AdaptingFinder())
    return True
