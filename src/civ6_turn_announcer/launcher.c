/* The app's own executable: runs Contents/Resources/launch.sh and stays as its parent, so that macOS
   credits what the program shows (its menu bar item) to this app and not to the interpreter. */
#include <errno.h>
#include <limits.h>
#include <mach-o/dyld.h>
#include <signal.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

extern char **environ;
static pid_t child = 0;

static void forward(int signal_number) {
    if (child > 0) kill(child, signal_number);
}

int main(void) {
    char path[PATH_MAX], real[PATH_MAX], script[PATH_MAX];
    uint32_t size = sizeof(path);
    if (_NSGetExecutablePath(path, &size) != 0 || !realpath(path, real)) return 111;
    char *slash = strrchr(real, '/');
    if (!slash) return 111;
    *slash = 0;
    snprintf(script, sizeof(script), "%s/../Resources/launch.sh", real);
    char *arguments[] = {"/bin/sh", script, NULL};
    signal(SIGTERM, forward);
    signal(SIGINT, forward);
    signal(SIGHUP, forward);
    if (posix_spawn(&child, "/bin/sh", NULL, NULL, arguments, environ) != 0) return 111;
    int status = 0;
    while (waitpid(child, &status, 0) < 0) {
        if (errno != EINTR) return 111;
    }
    return WIFEXITED(status) ? WEXITSTATUS(status) : 1;
}
