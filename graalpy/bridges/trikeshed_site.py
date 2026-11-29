"""Install the GraalPy compatibility bridges in every GraalPy process of the Hermes venv.

The venv's ``trikeshed_graalpy.pth`` (written by ``./gradlew installHermesPython``) calls this at site
start, so ``sys.executable`` subprocesses get the same bridges as the Gradle-launched process. Each
bridge checks for itself whether this interpreter needs it.
"""

import sys


def install():
    if sys.implementation.name != "graalpy":
        return False
    import trikeshed_contextvars
    import trikeshed_nodelete
    import trikeshed_signals
    import trikeshed_sqlite

    trikeshed_nodelete.install()
    trikeshed_signals.install()
    trikeshed_contextvars.install()
    trikeshed_sqlite.install()
    import __graalpython__

    # The Gradle plugin's own pip and compileall runs use the Java POSIX backend, which needs no pread.
    if __graalpython__.posix_module_backend() == "native":
        import trikeshed_posix

        trikeshed_posix.install()
    return True
