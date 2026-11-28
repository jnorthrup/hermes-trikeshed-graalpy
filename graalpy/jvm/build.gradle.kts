/* Copyright (c) Glamdring Incorporated. SPDX-License-Identifier: AGPL-3.0-only */
// Hermes on GraalPy 25.6.5.1 with the Graal 25.6.5.1 JIT on a JDK 25 with JVMCI.
//
// Entry points (until the GraalPy path earns more confidence, Gradle stands in for root main()):
//   ./gradlew run                                  hermes_cli.main:main   (the `hermes` command)
//   ./gradlew run -Phermes.entry=root              root cli.py main()     (fire, legacy flags)
//   ./gradlew run -Phermes.entry=gateway           `hermes gateway run`
//   ./gradlew run -Phermes.entry=module -Phermes.module=pytest
//   ./gradlew run -Phermes.args="chat -q hello"    arguments, shell-split
//   -Phermes.jit=false                             interpreter only (no JVMCI)
//   -Phermes.home=/path                            HERMES_HOME for this run
import org.gradle.api.tasks.JavaExec

plugins {
    java
    application
    id("org.graalvm.python") version "25.6.5.1"
}

val graalVersion: String by project
val repoRoot: File = projectDir.resolve("../..").canonicalFile

repositories { mavenCentral() }

java { toolchain { languageVersion.set(JavaLanguageVersion.of(25)) } }

val graalCompiler: Configuration by configurations.creating { isTransitive = true }

dependencies {
    implementation("org.graalvm.polyglot:polyglot:$graalVersion")
    implementation("org.graalvm.polyglot:python-community:$graalVersion")
    implementation("org.graalvm.python:python-embedding:$graalVersion")
    // BLAKE2b for hashlib: GraalPy asks JCA for BLAKE2B-<bytes>; PythonBlake2Provider answers with BC's digest.
    implementation("org.bouncycastle:bcprov-jdk18on:1.85")
    graalCompiler("org.graalvm.compiler:compiler:$graalVersion")
}

graalPy {
    community.set(true)
    externalDirectory.set(repoRoot.resolve(".graalpy-env"))
    packages.set(providers.provider { repoRoot.resolve("graalpy/requirements.txt").readLines()
        .map { it.substringBefore('#').trim() }.filter { it.isNotEmpty() }.toSet() })
}

application { mainClass.set("borg.trikeshed.hermes.HermesGraalPy") }

fun prop(name: String): String? = (findProperty(name) as String?)?.takeIf { it.isNotBlank() }

fun shellSplit(s: String): List<String> {
    val out = mutableListOf<String>(); val cur = StringBuilder(); var q: Char? = null; var any = false
    for (c in s) when {
        q != null && c == q -> q = null
        q != null -> cur.append(c)
        c == '\'' || c == '"' -> { q = c; any = true }
        c.isWhitespace() -> { if (cur.isNotEmpty() || any) out += cur.toString(); cur.clear(); any = false }
        else -> cur.append(c)
    }
    if (cur.isNotEmpty() || any) out += cur.toString()
    return out
}

tasks.named<JavaExec>("run") {
    standardInput = System.`in`
    workingDir = repoRoot
    val jit = prop("hermes.jit") != "false"
    val entry = prop("hermes.entry") ?: "hermes"
    systemProperty("hermes.root", repoRoot.path)
    systemProperty("hermes.venv", repoRoot.resolve(".graalpy-env/venv").path)
    systemProperty("hermes.entry", entry)
    prop("hermes.module")?.let { systemProperty("hermes.module", it) }
    prop("hermes.home")?.let { environment("HERMES_HOME", it) }
    environment("TERM", System.getenv("TERM") ?: "xterm-256color")
    jvmArgs("--enable-native-access=ALL-UNNAMED", "--sun-misc-unsafe-memory-access=allow", "-Xss16m", "-Xmx3g")
    if (jit) jvmArgs("-XX:+UnlockExperimentalVMOptions", "-XX:+EnableJVMCI",
        "--upgrade-module-path=${graalCompiler.asPath}")
    else jvmArgs("-Dpolyglot.engine.WarnInterpreterOnly=false")
    args(prop("hermes.args")?.let { shellSplit(it) } ?: emptyList<String>())
    dependsOn("graalPyInstallPackages")
}
