/* Copyright (c) Glamdring Incorporated. SPDX-License-Identifier: AGPL-3.0-only */
package borg.trikeshed.hermes;

import java.io.File;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.Security;
import java.util.ArrayList;
import java.util.List;
import org.graalvm.polyglot.Context;
import org.graalvm.polyglot.EnvironmentAccess;
import org.graalvm.polyglot.HostAccess;
import org.graalvm.polyglot.PolyglotAccess;
import org.graalvm.polyglot.PolyglotException;
import org.graalvm.polyglot.Source;
import org.graalvm.polyglot.io.IOAccess;

/**
 * One GraalPy 25.6 context on this process's terminal.
 *
 * <p>System properties: {@code hermes.root} (repository root), {@code hermes.venv} (GraalPy venv the
 * Gradle plugin installs), {@code hermes.entry} ({@code hermes}, {@code root}, {@code gateway} or
 * {@code module}) and {@code hermes.module} for {@code module}. Remaining arguments are the program's.
 */
public final class HermesGraalPy {
    public static void main(String[] args) throws Exception {
        Path root = Path.of(System.getProperty("hermes.root", ".")).toAbsolutePath().normalize();
        Path venv = Path.of(System.getProperty("hermes.venv", root.resolve(".graalpy-env/venv").toString()))
                .toAbsolutePath().normalize();
        String entry = System.getProperty("hermes.entry", "hermes");
        // sys.executable: the venv launcher on this classpath, so Python subprocesses match this process.
        Path executable = venv.resolve("bin/hermes-python");
        if (!Files.exists(venv.resolve("pyvenv.cfg")) || !Files.isExecutable(executable))
            throw new IllegalStateException("no GraalPy venv at " + venv + "; run ./gradlew installHermesPython");
        List<String> argv = new ArrayList<>();
        argv.add(root.resolve("graalpy/cli.py").toString());
        argv.addAll(List.of(args));
        boolean interactive = System.console() != null;
        Security.addProvider(new PythonBlake2Provider());
        try (Context context = Context.newBuilder("python")
                .allowExperimentalOptions(true)
                .allowHostAccess(HostAccess.NONE).allowHostClassLookup(name -> false)
                .allowPolyglotAccess(PolyglotAccess.NONE).allowIO(IOAccess.ALL)
                .allowNativeAccess(true).allowCreateThread(true).allowCreateProcess(true)
                .allowEnvironmentAccess(EnvironmentAccess.INHERIT)
                .option("python.PosixModuleBackend", "native")
                .option("python.TerminalIsInteractive", Boolean.toString(interactive))
                .option("python.AllowSignalHandlers", "true")
                .option("python.InstallSignalHandlers", "true")
                .option("python.ForceImportSite", "true")
                .option("python.Executable", executable.toString())
                .option("python.PythonPath", root + File.pathSeparator + root.resolve("graalpy/bridges"))
                .environment("HERMES_GRAALPY_ENTRY", entry)
                .environment("HERMES_GRAALPY_MODULE", System.getProperty("hermes.module", ""))
                .arguments("python", argv.toArray(String[]::new))
                .in(System.in).out(System.out).err(System.err).build()) {
            context.eval(Source.newBuilder("python", root.resolve("graalpy/cli.py").toFile())
                    .name("graalpy/cli.py").build());
        } catch (PolyglotException error) {
            if (error.isExit()) System.exit(error.getExitStatus());
            throw error;
        }
    }
}
