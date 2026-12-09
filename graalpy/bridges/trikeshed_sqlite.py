"""sqlite3 commits that succeed on GraalPy 25.6 where they do on CPython.

SQLite refuses COMMIT while a write statement is still stepping, such as an ``UPDATE ... RETURNING``
whose cursor was read with ``fetchone()`` and dropped. CPython frees that cursor at once, which resets
its statement. GraalPy frees it only when the garbage collector runs, so the commit fails with "cannot
commit transaction - SQL statements in progress". On exactly that error, each connection collects
garbage once and commits again.

``sqlite3.connect`` gets this behaviour mixed into whatever ``factory`` it is given (Hermes passes
its own tracking subclass), or into ``sqlite3.Connection`` by default. ``Connection.commit`` and
``Connection.execute("COMMIT")`` are covered; a ``COMMIT`` through a cursor's ``execute`` is not.
"""

import gc
import sqlite3
import sys

_IN_PROGRESS = "SQL statements in progress"


def _retrying(call):
    try:
        return call()
    except sqlite3.OperationalError as error:
        if _IN_PROGRESS not in str(error):
            raise
        gc.collect()
        return call()


_COMMIT_SQL = ("COMMIT", "END", "COMMIT TRANSACTION", "END TRANSACTION")


class _CommitAfterCollect:
    def commit(self):
        return _retrying(super().commit)

    def execute(self, sql, *args, **kwargs):
        if isinstance(sql, str) and sql.strip().rstrip(";").strip().upper() in _COMMIT_SQL:
            return _retrying(lambda: super(_CommitAfterCollect, self).execute(sql, *args, **kwargs))
        return super().execute(sql, *args, **kwargs)


_factories = {}


def factory_for(factory=sqlite3.Connection):
    """``factory`` with the collect-and-retry commit mixed in; one class per factory."""
    if not isinstance(factory, type) or issubclass(factory, _CommitAfterCollect):
        return factory
    mixed = _factories.get(factory)
    if mixed is None:
        mixed = _factories[factory] = type(factory.__name__, (_CommitAfterCollect, factory),
                                           {"__module__": factory.__module__})
    return mixed


def install():
    """Mix the retry into every ``sqlite3.connect`` factory on GraalPy only; a no-op elsewhere."""
    if sys.implementation.name != "graalpy":
        return False
    import sqlite3.dbapi2 as dbapi2

    if getattr(sqlite3.connect, "_trikeshed_sqlite", False):
        return True
    connect = sqlite3.connect

    def connect_with_gc_retry(*args, **kwargs):
        if len(args) > 5:
            args = args[:5] + (factory_for(args[5]),) + args[6:]
        else:
            kwargs["factory"] = factory_for(kwargs.get("factory", sqlite3.Connection))
        return connect(*args, **kwargs)

    connect_with_gc_retry._trikeshed_sqlite = True
    connect_with_gc_retry.__doc__ = connect.__doc__
    sqlite3.connect = dbapi2.connect = connect_with_gc_retry
    return True
