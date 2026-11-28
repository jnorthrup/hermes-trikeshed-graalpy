"""asyncio signal handlers that fire on GraalPy 25.6 with the native POSIX backend.

Stock asyncio installs a no-op Python handler and relies on the C-level handler writing the signal
number to ``signal.set_wakeup_fd``. GraalPy's handler never writes that byte, so a loop's SIGINT and
SIGTERM handlers (the gateway's drain) never run. GraalPy does run a real Python handler, but only once
the main thread returns from its blocking native poll. So each loop that registers a signal gets a real
handler that queues the loop's own callback, and its selector waits at most ``WAKE_SECONDS`` at a time.
"""

import signal
import sys

WAKE_SECONDS = 0.25


def _cap_selector(loop):
    selector = loop._selector
    if getattr(selector, "_trikeshed_capped", False):
        return
    select = selector.select

    def capped(timeout=None):
        return select(WAKE_SECONDS if timeout is None or timeout > WAKE_SECONDS else timeout)

    selector.select = capped
    selector._trikeshed_capped = True


def install():
    """Patch asyncio's Unix loop on GraalPy only; a no-op elsewhere."""
    if sys.implementation.name != "graalpy" or sys.platform == "win32":
        return False
    from asyncio import unix_events

    cls = unix_events._UnixSelectorEventLoop
    if getattr(cls.add_signal_handler, "_trikeshed_signals", False):
        return True
    add = cls.add_signal_handler

    def add_signal_handler(self, sig, callback, *args):
        add(self, sig, callback, *args)
        signal.signal(sig, lambda signum, frame, loop=self: loop._handle_signal(signum))
        _cap_selector(self)

    add_signal_handler._trikeshed_signals = True
    add_signal_handler.__doc__ = add.__doc__
    cls.add_signal_handler = add_signal_handler
    return True
