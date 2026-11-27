/*
 * tini-helper: small native helper the launcher calls on the host (macOS).
 *
 *   tini-helper info
 *       Print host facts as one JSON object, read straight from sysctl:
 *       CPU brand, core count, memory, macOS version, architecture, and
 *       whether this process is being translated by Rosetta 2.
 *
 *   tini-helper launch [--log FILE] [--cwd DIR] [--nofile N] -- PROGRAM ARGS...
 *       Start PROGRAM (normally wine64 + the game exe) fully detached:
 *         - raises RLIMIT_NOFILE, because Wine's esync opens one fd per
 *           sync object and games hit macOS's default limit of 256 fast;
 *         - double-forks and setsid()s so the game survives the GUI quitting
 *           and doesn't become a zombie of the Electron process;
 *         - sends stdout/stderr to the log file;
 *         - reports {"pid": N} once exec has succeeded, or an error if it
 *           failed (exec errors are passed back through a CLOEXEC pipe).
 *
 * Builds on macOS and Linux with any C99 compiler: see native/Makefile.
 */

#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/types.h>
#include <sys/utsname.h>
#include <sys/wait.h>
#include <unistd.h>

#ifdef __APPLE__
#include <sys/sysctl.h>
#endif

#define DEFAULT_NOFILE 524288

/* Write that ignores errors on purpose: used only on the child side of a
 * pipe, where there is nobody left to report a failure to. */
static void put(int fd, const void *buf, size_t n) {
    if (write(fd, buf, n) < 0) { /* nothing to do */ }
}

static void json_str(const char *key, const char *val, int comma) {
    printf("\"%s\":", key);
    if (!val) {
        printf("null");
    } else {
        putchar('"');
        for (const char *p = val; *p; p++) {
            unsigned char c = (unsigned char)*p;
            if (c == '"' || c == '\\') printf("\\%c", c);
            else if (c < 0x20) printf("\\u%04x", c);
            else putchar(c);
        }
        putchar('"');
    }
    if (comma) putchar(',');
}

#ifdef __APPLE__
static int sysctl_str(const char *name, char *buf, size_t len) {
    size_t sz = len;
    if (sysctlbyname(name, buf, &sz, NULL, 0) != 0) return -1;
    buf[len - 1] = '\0';
    return 0;
}

static long long sysctl_num(const char *name) {
    int64_t v64 = 0;
    size_t sz = sizeof v64;
    if (sysctlbyname(name, &v64, &sz, NULL, 0) != 0) return -1;
    if (sz == sizeof(int32_t)) return (long long)*(int32_t *)&v64;
    return (long long)v64;
}
#endif

static int cmd_info(void) {
    struct utsname u;
    char cpu[256] = "", osver[sizeof(((struct utsname *)0)->release) + 1] = "";
    long long ncpu = sysconf(_SC_NPROCESSORS_ONLN), mem = -1;
    int translated = 0;

    uname(&u);
#ifdef __APPLE__
    sysctl_str("machdep.cpu.brand_string", cpu, sizeof cpu);
    sysctl_str("kern.osproductversion", osver, sizeof osver);
    mem = sysctl_num("hw.memsize");
    /* 1 when an x86_64 build of this helper runs under Rosetta 2. */
    translated = sysctl_num("sysctl.proc_translated") == 1;
    /* hw.optional.arm64 tells us the real hardware even under Rosetta. */
    int arm_hw = sysctl_num("hw.optional.arm64") == 1;
    const char *os = "Darwin";
#else
    FILE *f = fopen("/proc/cpuinfo", "r");
    if (f) {
        char line[512];
        while (fgets(line, sizeof line, f)) {
            if (strncmp(line, "model name", 10) == 0) {
                char *colon = strchr(line, ':');
                if (colon) {
                    snprintf(cpu, sizeof cpu, "%s", colon + 2);
                    cpu[strcspn(cpu, "\n")] = '\0';
                }
                break;
            }
        }
        fclose(f);
    }
    long pages = sysconf(_SC_PHYS_PAGES), psize = sysconf(_SC_PAGESIZE);
    if (pages > 0 && psize > 0) mem = (long long)pages * psize;
    snprintf(osver, sizeof osver, "%s", u.release);
    int arm_hw = strcmp(u.machine, "aarch64") == 0 || strcmp(u.machine, "arm64") == 0;
    const char *os = u.sysname;
#endif

    struct rlimit rl;
    getrlimit(RLIMIT_NOFILE, &rl);

    putchar('{');
    json_str("os", os, 1);
    json_str("os_version", osver, 1);
    json_str("machine", arm_hw ? "arm64" : u.machine, 1);
    json_str("cpu", cpu[0] ? cpu : u.machine, 1);
    printf("\"cpu_count\":%lld,", ncpu);
    if (mem > 0) printf("\"memory_bytes\":%lld,", mem);
    else printf("\"memory_bytes\":null,");
    printf("\"is_arm\":%s,", arm_hw ? "true" : "false");
    printf("\"rosetta\":%s,", translated ? "true" : "false");
    printf("\"nofile_soft\":%llu,\"nofile_hard\":%llu",
           (unsigned long long)rl.rlim_cur, (unsigned long long)rl.rlim_max);
    puts("}");
    return 0;
}

static void raise_nofile(rlim_t want) {
    struct rlimit rl;
    if (getrlimit(RLIMIT_NOFILE, &rl) != 0) return;
    rlim_t target = want;
    if (rl.rlim_max != RLIM_INFINITY && target > rl.rlim_max) target = rl.rlim_max;
#ifdef __APPLE__
    /* macOS rejects values above kern.maxfilesperproc even if hard is unlimited. */
    long long per_proc = sysctl_num("kern.maxfilesperproc");
    if (per_proc > 0 && target > (rlim_t)per_proc) target = (rlim_t)per_proc;
#endif
    if (target > rl.rlim_cur) {
        rl.rlim_cur = target;
        setrlimit(RLIMIT_NOFILE, &rl);
    }
}

static int usage(void) {
    fprintf(stderr,
            "usage: tini-helper info\n"
            "       tini-helper launch [--log FILE] [--cwd DIR] [--nofile N] -- PROGRAM [ARGS...]\n");
    return 2;
}

static int cmd_launch(int argc, char **argv) {
    const char *log = NULL, *cwd = NULL;
    rlim_t nofile = DEFAULT_NOFILE;
    int i = 0;
    for (; i < argc; i++) {
        if (strcmp(argv[i], "--") == 0) { i++; break; }
        if (strcmp(argv[i], "--log") == 0 && i + 1 < argc) log = argv[++i];
        else if (strcmp(argv[i], "--cwd") == 0 && i + 1 < argc) cwd = argv[++i];
        else if (strcmp(argv[i], "--nofile") == 0 && i + 1 < argc) nofile = strtoull(argv[++i], NULL, 10);
        else return usage();
    }
    if (i >= argc) return usage();
    char **prog = &argv[i];

    /* pid pipe: grandchild pid; err pipe: errno if exec fails (CLOEXEC, so
     * a successful exec closes it and the read returns 0). */
    int pidp[2], errp[2];
    if (pipe(pidp) != 0 || pipe(errp) != 0) { perror("pipe"); return 1; }
    fcntl(errp[1], F_SETFD, FD_CLOEXEC);

    pid_t child = fork();
    if (child < 0) { perror("fork"); return 1; }
    if (child == 0) {
        setsid();
        pid_t grand = fork();
        if (grand < 0) _exit(1);
        if (grand > 0) {
            put(pidp[1], &grand, sizeof grand);
            _exit(0);
        }
        close(pidp[0]); close(pidp[1]); close(errp[0]);
        raise_nofile(nofile);
        if (cwd && chdir(cwd) != 0) {
            int e = errno; put(errp[1], &e, sizeof e); _exit(127);
        }
        int devnull = open("/dev/null", O_RDONLY);
        if (devnull >= 0) { dup2(devnull, STDIN_FILENO); close(devnull); }
        if (log) {
            int fd = open(log, O_WRONLY | O_CREAT | O_APPEND, 0644);
            if (fd >= 0) { dup2(fd, STDOUT_FILENO); dup2(fd, STDERR_FILENO); close(fd); }
        }
        execvp(prog[0], prog);
        int e = errno;
        put(errp[1], &e, sizeof e);
        _exit(127);
    }

    close(pidp[1]); close(errp[1]);
    waitpid(child, NULL, 0);
    pid_t grand = -1;
    if (read(pidp[0], &grand, sizeof grand) != sizeof grand) {
        fprintf(stderr, "launch: could not fork\n");
        return 1;
    }
    int e = 0;
    if (read(errp[0], &e, sizeof e) == sizeof e) {
        fprintf(stderr, "launch: %s: %s\n", prog[0], strerror(e));
        return 1;
    }
    printf("{\"pid\":%d}\n", (int)grand);
    return 0;
}

int main(int argc, char **argv) {
    if (argc < 2) return usage();
    if (strcmp(argv[1], "info") == 0) return cmd_info();
    if (strcmp(argv[1], "launch") == 0) return cmd_launch(argc - 2, argv + 2);
    return usage();
}
