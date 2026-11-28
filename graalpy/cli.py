"""GraalPy entry: pick the Hermes main() the Gradle `hermes.entry` property names.

hermes   -> hermes_cli.main:main (the installed `hermes` command; default)
root     -> fire.Fire(cli.main), the repository-root main() kept for comparison
gateway  -> `hermes gateway run`
module   -> runpy of HERMES_GRAALPY_MODULE as __main__ (pytest, a tool, a probe)
"""

import os
import runpy
import sys
import threading

# The launcher's own directory sits first on sys.path; without this, `import cli` (the root main())
# would import this file a second time instead of the repository's cli.py.
_here = os.path.dirname(os.path.abspath(__file__))
sys.path[:] = [p for p in sys.path if os.path.abspath(p or os.curdir) != _here]

import trikeshed_contextvars
import trikeshed_posix
import trikeshed_signals

trikeshed_contextvars.install()
trikeshed_posix.install()
trikeshed_signals.install()

# Anthropic out of the box: with no saved model config, the provider resolves to anthropic and the
# model to the provider's cost-safe default (Claude Sonnet 5.5). --provider/--model, the saved
# config, or HERMES_INFERENCE_PROVIDER in the environment still win. The key comes from
# ANTHROPIC_API_KEY in the environment or the Hermes home's .env; none is ever set here.
os.environ.setdefault("HERMES_INFERENCE_PROVIDER", "anthropic")

# Hermes' package manager otherwise downloads a CPython 3.14 toolchain and builds uv venvs under
# HERMES_HOME/installs for extras and plugins. Those venvs are CPython, not this GraalPy process, so
# the GraalPy port runs on the packages Gradle installed (graalpy/requirements.txt) and refuses lazy
# installs, as the official Docker image does. HERMES_DISABLE_LAZY_INSTALLS=0 restores them.
os.environ.setdefault("HERMES_DISABLE_LAZY_INSTALLS", "1")

_entry = os.environ.pop("HERMES_GRAALPY_ENTRY", "hermes") or "hermes"
_module = os.environ.pop("HERMES_GRAALPY_MODULE", "")
sys.argv = [sys.argv[0], *sys.argv[1:]]


def _join_cli_workers():
    """Await the CLI's bound-method workers before the only context closes."""
    cli = sys.modules.get("cli")
    owner = getattr(cli, "HermesCLI", None)
    if owner is None:
        return
    for thread in threading.enumerate():
        target = getattr(thread, "_target", None)
        if thread is not threading.current_thread() and isinstance(getattr(target, "__self__", None), owner):
            thread.join()


def _run():
    if _entry == "module":
        if not _module:
            raise SystemExit("hermes.entry=module needs -Phermes.module=NAME")
        sys.argv[0] = _module
        runpy.run_module(_module, run_name="__main__", alter_sys=True)
        return
    if _entry == "root":
        import cli
        import fire
        fire.Fire(cli.main)
        return
    if _entry == "gateway":
        sys.argv[1:1] = ["gateway", "run"]
    elif _entry != "hermes":
        raise SystemExit(f"unknown hermes.entry {_entry!r}: use hermes, root, gateway or module")
    sys.argv[0] = "hermes"
    from hermes_cli.main import main
    result = main()
    if isinstance(result, int):
        raise SystemExit(result)


try:
    _run()
finally:
    _join_cli_workers()
    registry = sys.modules.get("hermes_state_registry")
    if registry is not None and hasattr(registry, "close_all"):
        registry.close_all()

# Leave through SystemExit even on a normal return. A context closed after a plain return finalizes
# GraalPy's C API and unloads the Rust (PyO3) extensions (jiter, pydantic-core, cryptography); the JVM
# then dies with SIGSEGV in their thread-local destructors at process exit. The exit path doesn't.
raise SystemExit(0)
