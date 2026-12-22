/* FORGE.app's main executable (Contents/MacOS/FORGE): starts the bundled Python on the launcher.
 *
 * A compiled program rather than a shell script, so the app's main executable can carry the
 * hardened runtime that Apple's notarization requires. It replaces itself with
 *   Contents/Resources/python/bin/python3 -I -B Contents/Resources/app/launcher.py [args]
 * -I: ignore PYTHON* variables and user site-packages; -B: never write .pyc files into the
 * (signed) app. Built by desktop/build.py with the system's clang. */
#include <libgen.h>
#include <limits.h>
#include <mach-o/dyld.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

int main(int argc, char **argv) {
    char exe[PATH_MAX], real[PATH_MAX], python[PATH_MAX], launcher[PATH_MAX];
    uint32_t size = sizeof exe;
    if (_NSGetExecutablePath(exe, &size) != 0 || realpath(exe, real) == NULL) {
        perror("FORGE: cannot find its own location");
        return 1;
    }
    const char *macos = dirname(real); /* .../FORGE.app/Contents/MacOS */
    snprintf(python, sizeof python, "%s/../Resources/python/bin/python3", macos);
    snprintf(launcher, sizeof launcher, "%s/../Resources/app/launcher.py", macos);

    char **args = calloc((size_t)argc + 5, sizeof *args);
    if (args == NULL) return 1;
    int n = 0;
    args[n++] = python;
    args[n++] = "-I";
    args[n++] = "-B";
    args[n++] = launcher;
    for (int i = 1; i < argc; i++)
        if (strncmp(argv[i], "-psn_", 5) != 0) /* process serial number some launches add */
            args[n++] = argv[i];
    args[n] = NULL;
    execv(python, args);
    perror("FORGE: cannot start its Python");
    return 1;
}
