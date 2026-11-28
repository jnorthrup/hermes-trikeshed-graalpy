# Hermes on GraalPy 25.6.5.1

This directory holds the TrikeShed port additions. The upstream Hermes source outside it is kept at
the revision in `provenance.json`. Hermes runs its own CLI, gateway, agent loop, tools, Anthropic and
OpenAI SDKs and SQLite store inside one embedded GraalPy context per JVM process.

## Runtime

- GraalPy Community 25.6.5.1 (Python 3.13.14), embedded through the `org.graalvm.python` Gradle
  plugin 25.6.5.1 and the polyglot 25.6.5.1 artifacts from Maven Central.
- JDK 25. Verified on stock OpenJDK 25.0.5.1 on Linux x86_64.
- **JIT.** The Graal 25.6.5.1 compiler needs a JVMCI JDK 25 (GraalVM or labsjdk). A stock OpenJDK
  fails Truffle's JVMCI version check, so GraalPy runs interpreted there: it works, but slowly (about
  70 s to bring the gateway up). `-Phermes.jit=auto` (the default) turns the JIT on only when the
  JDK's `release` file says JVMCI or GraalVM. The JIT path has not been verified.
- Verified on Linux only. macOS was the platform of the earlier 25.3 port and is untested on 25.6; Windows is not supported.

## Build and run

From `graalpy/jvm`:

```sh
./gradlew installHermesPython        # GraalPy venv in ../../.graalpy-env, plus venv/bin/hermes-python
./gradlew run -Phermes.args="--version"
./gradlew run                        # the `hermes` command (hermes_cli.main)
./gradlew run -Phermes.entry=gateway # `hermes gateway run`
./gradlew run -Phermes.entry=root -Phermes.args="--help"   # root cli.py main(), legacy flags
./gradlew run -Phermes.entry=module -Phermes.module=pytest -Phermes.args="-q tests/plugins"
```

`-Phermes.home=/path` sets `HERMES_HOME` for the run. Until the GraalPy path earns more confidence,
these Gradle options stand in for root `main()`; there is no separate `hermes` shell wrapper.

Package builds use PyPI. Where pip's default index is unreachable, set
`PIP_INDEX_URL=https://pypi.org/simple`. Pillow needs the libjpeg and zlib headers to build.
`graalpy/requirements.txt` is the package list the plugin installs: the CLI and gateway core, pinned
to upstream's versions where they build on GraalPy, not upstream's full optional set.

## Provider

Anthropic is the default provider and `claude-sonnet-5-5` the default model, the cost-safe pick in
upstream's catalog. `graalpy/cli.py` sets `HERMES_INFERENCE_PROVIDER=anthropic` only when nothing else
does, so flags, the environment and `config.yaml` still override it. `config.example.yaml` is a
starting `config.yaml`.

The key comes from `ANTHROPIC_API_KEY`, in the environment or the Hermes home's `.env`. No key is
committed or hard-coded. Upstream's Claude subscription OAuth path (`agent/anthropic_credentials.py`)
reuses Claude Code's OAuth client and credentials; Anthropic's terms do not allow a third-party client
to use a Claude subscription that way, so this port does not extend or advertise it. Use an API key.

## A2A

Upstream's `plugins/platforms/a2a` runs unchanged under the gateway. Enable it in `config.yaml`:

```yaml
gateway:
  platforms:
    a2a:
      enabled: true
      extra: {port: 9911}
```

## What the port changes, and why

Every bridge is in `bridges/`, checks for itself whether it is needed, and is a no-op on CPython.
`trikeshed_site.install()` runs them; the venv's `trikeshed_graalpy.pth` (written by
`installHermesPython`) calls it at site start, so `sys.executable` subprocesses get them too.

- `trikeshed_nodelete.py`: GraalPy unmaps native extension libraries when its context closes, and
  Rust (PyO3) extensions such as jiter, pydantic-core and cryptography then crash the JVM at exit
  (SIGSEGV, exit 134) in their thread-local destructors. Each extension is reopened with
  `RTLD_NODELETE` as it loads, as CPython never unloads them.
- `trikeshed_signals.py`: asyncio's `add_signal_handler` relies on the C handler writing to the wakeup
  fd, which GraalPy never does, so the gateway ignored SIGINT and SIGTERM. Each loop that registers a
  signal gets a real Python handler and a selector that waits at most 0.25 s.
- `trikeshed_posix.py`: GraalPy's native `os` lacks `pread`, `makedev`, `major` and `minor`. A libc
  `pread` and the glibc and Darwin device-number formulas go only to the modules that call them.
- `trikeshed_sqlite.py`: SQLite refuses COMMIT while a write statement is still stepping, such as an
  `UPDATE ... RETURNING` read with `fetchone()`. CPython frees the dropped cursor at once; GraalPy
  only at garbage collection, so the commit failed with "SQL statements in progress". On exactly that
  error a connection collects garbage once and commits again.
- `trikeshed_contextvars.py`: GraalPy lacks `ContextVar.name`; the names come from
  `gateway.session_context`'s own source.
- `jvm/src/main/java/.../PythonBlake2Provider.java`: GraalPy 25.6 asks JCA for `BLAKE2B-<bytes>`;
  BouncyCastle registers bit lengths only. BouncyCastle itself now comes from
  `python-bouncycastle-support`, which GraalPy 25.4+ split out of the language jar.
- `venv/bin/hermes-python` is `sys.executable`: the plugin's `venv/bin/python` runs without
  BouncyCastle, the provider or the bridges, so Hermes' subprocesses (the background gateway, tool
  workers, cron) use this launcher on the project's classpath instead.
- `graalpy/cli.py` sets `HERMES_DISABLE_LAZY_INSTALLS=1` unless set: Hermes' lazy installs fetch a
  CPython 3.14 toolchain and build uv venvs, which a GraalPy process cannot use.
- `gradle.properties` skips the plugin's post-install `compileall`, because GraalPy rejects the
  `"\N{ESC}"` alias in `websockets/cli.py`.

## Known gaps

- Interpreted only on stock OpenJDK, as above. Tests with millisecond budgets fail under the
  interpreter and pass on CPython: the VS Code image probe's 50 ms reply window over a PTY, and a
  10 ms cache TTL in `test_auxiliary_client.py`.
- The interactive TUI and kitty graphics were checked headless and under a pseudo-terminal (terminal
  detection, the kitty APC transmit, 24-bit half-blocks), not on a real kitty or xterm screen.
- `verification/*.json` are from the earlier 25.3.4.1 port on macOS and an NVIDIA model; they do not
  describe this runtime.

## TrikeShed hosting

`trikeshed_cli_worker.py` and `trikeshed_modelmux.py` are copied from the working TrikeShed port and
are used only when TrikeShed hosts the CLI. The standalone launcher does not import them.

## License

The original Hermes source keeps its upstream MIT license. The additions in `graalpy/` are copied or
derived from TrikeShed, copyright Glamdring Incorporated, under AGPLv3; see `LICENSE` and `NOTICE.md`
here. Runtime and dependency artifacts keep their own licenses and are not vendored.
