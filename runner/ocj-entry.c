#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <sys/time.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

/*
 * ocj-entry: Minimal, zero-dependency sandbox launcher inside ocj-sandbox.
 *
 * Input protocol on STDIN:
 *   4 bytes: "OCJ1"
 *   1 byte:  mode ('C' = compile to tar artifact, 'R' = run source/tar)
 *   1 byte:  lang_len
 *   N bytes: lang ("python", "cpp", "c", "java", "javascript")
 *   4 bytes: time_limit_ms (uint32 BE)
 *   4 bytes: mem_limit_kb  (uint32 BE)
 *   4 bytes: out_limit_bytes (uint32 BE)
 *   4 bytes: code_len (uint32 BE)
 *   M bytes: code_bytes (source file, or tar archive for precompiled C/C++/Java)
 *   4 bytes: stdin_len (uint32 BE)
 *   K bytes: stdin_bytes
 *
 * Output protocol on STDOUT:
 *   4 bytes: "OCJR"
 *   4 bytes: exit_code (int32 BE)
 *   4 bytes: term_signal (int32 BE)
 *   1 byte:  timed_out (0/1)
 *   1 byte:  ole (0/1)
 *   4 bytes: time_ms (uint32 BE)
 *   4 bytes: memory_kb (uint32 BE)
 *   4 bytes: stdout_len (uint32 BE)
 *   4 bytes: stderr_len (uint32 BE)
 *   stdout_bytes
 *   stderr_bytes
 */

static int read_exact(int fd, void *buf, size_t len) {
    uint8_t *p = (uint8_t *)buf;
    size_t got = 0;
    while (got < len) {
        ssize_t n = read(fd, p + got, len - got);
        if (n < 0) {
            if (errno == EINTR) continue;
            return -1;
        }
        if (n == 0) return -1;
        got += (size_t)n;
    }
    return 0;
}

static int write_exact(int fd, const void *buf, size_t len) {
    const uint8_t *p = (const uint8_t *)buf;
    size_t sent = 0;
    while (sent < len) {
        ssize_t n = write(fd, p + sent, len - sent);
        if (n < 0) {
            if (errno == EINTR) continue;
            return -1;
        }
        sent += (size_t)n;
    }
    return 0;
}

static uint32_t read_u32(const uint8_t *b) {
    uint32_t v;
    memcpy(&v, b, 4);
    return ntohl(v);
}

static void write_u32(int fd, uint32_t v) {
    uint32_t be = htonl(v);
    write_exact(fd, &be, 4);
}

static uint64_t now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000ULL + (uint64_t)(ts.tv_nsec / 1000000ULL);
}

static int write_file(const char *path, const uint8_t *data, size_t len, mode_t mode) {
    int fd = open(path, O_WRONLY | O_CREAT | O_TRUNC, mode);
    if (fd < 0) return -1;
    if (len > 0 && write_exact(fd, data, len) < 0) {
        close(fd);
        return -1;
    }
    close(fd);
    return 0;
}

static int create_unlinked_stdin(const uint8_t *data, size_t len) {
    int fd = open("/tmp/.ocj_in", O_RDWR | O_CREAT | O_EXCL, 0600);
    if (fd < 0) return -1;
    unlink("/tmp/.ocj_in");
    if (len > 0 && write_exact(fd, data, len) < 0) {
        close(fd);
        return -1;
    }
    if (lseek(fd, 0, SEEK_SET) < 0) {
        close(fd);
        return -1;
    }
    return fd;
}

typedef struct {
    int exit_code;
    int term_signal;
    uint8_t timed_out;
    uint8_t ole;
    uint32_t time_ms;
    uint32_t memory_kb;
    uint8_t *out_buf;
    size_t out_len;
    uint8_t *err_buf;
    size_t err_len;
} exec_result_t;

static int run_child(
    char *const argv[],
    char *const envp[],
    int stdin_fd,
    uint32_t time_limit_ms,
    uint32_t out_limit_bytes,
    int set_fsize_limit,
    exec_result_t *res
) {
    memset(res, 0, sizeof(*res));
    res->exit_code = -1;

    int out_pipe[2], err_pipe[2];
    if (pipe(out_pipe) < 0 || pipe(err_pipe) < 0) return -1;

    uint64_t start = now_ms();
    pid_t pid = fork();
    if (pid < 0) return -1;

    if (pid == 0) {
        setpgid(0, 0);
        if (stdin_fd >= 0) {
            dup2(stdin_fd, STDIN_FILENO);
            close(stdin_fd);
        } else {
            int devnull = open("/dev/null", O_RDONLY);
            if (devnull >= 0) {
                dup2(devnull, STDIN_FILENO);
                close(devnull);
            }
        }
        dup2(out_pipe[1], STDOUT_FILENO);
        dup2(err_pipe[1], STDERR_FILENO);
        close(out_pipe[0]);
        close(out_pipe[1]);
        close(err_pipe[0]);
        close(err_pipe[1]);

        struct rlimit rl_core = {0, 0};
        setrlimit(RLIMIT_CORE, &rl_core);
        if (set_fsize_limit) {
            struct rlimit rl_fsize = {16 * 1024 * 1024, 16 * 1024 * 1024};
            setrlimit(RLIMIT_FSIZE, &rl_fsize);
        }

        chdir("/work");
        execve(argv[0], argv, envp);
        _exit(127);
    }

    close(out_pipe[1]);
    close(err_pipe[1]);
    if (stdin_fd >= 0) close(stdin_fd);

    fcntl(out_pipe[0], F_SETFL, O_NONBLOCK);
    fcntl(err_pipe[0], F_SETFL, O_NONBLOCK);

    size_t out_cap = 4096, err_cap = 4096;
    res->out_buf = malloc(out_cap);
    res->err_buf = malloc(err_cap);

    int out_open = 1, err_open = 1;
    uint64_t deadline = start + (uint64_t)time_limit_ms;

    while (out_open || err_open) {
        uint64_t cur = now_ms();
        if (cur >= deadline) {
            res->timed_out = 1;
            kill(-pid, SIGKILL);
            break;
        }
        int wait_ms = (int)(deadline - cur);
        if (wait_ms > 100) wait_ms = 100;

        struct pollfd fds[2];
        int nfds = 0;
        if (out_open) {
            fds[nfds].fd = out_pipe[0];
            fds[nfds].events = POLLIN;
            fds[nfds].revents = 0;
            nfds++;
        }
        if (err_open) {
            fds[nfds].fd = err_pipe[0];
            fds[nfds].events = POLLIN;
            fds[nfds].revents = 0;
            nfds++;
        }

        int pr = poll(fds, nfds, wait_ms);
        if (pr < 0) {
            if (errno == EINTR) continue;
            break;
        }

        for (int i = 0; i < nfds; i++) {
            if (fds[i].revents & (POLLIN | POLLHUP | POLLERR)) {
                int is_out = (fds[i].fd == out_pipe[0]);
                uint8_t tmp[4096];
                ssize_t n = read(fds[i].fd, tmp, sizeof(tmp));
                if (n > 0) {
                    size_t total = res->out_len + res->err_len + (size_t)n;
                    if (total > out_limit_bytes) {
                        res->ole = 1;
                        kill(-pid, SIGKILL);
                        out_open = 0;
                        err_open = 0;
                        break;
                    }
                    if (is_out) {
                        if (res->out_len + (size_t)n > out_cap) {
                            while (out_cap < res->out_len + (size_t)n) out_cap *= 2;
                            res->out_buf = realloc(res->out_buf, out_cap);
                        }
                        memcpy(res->out_buf + res->out_len, tmp, (size_t)n);
                        res->out_len += (size_t)n;
                    } else {
                        if (res->err_len + (size_t)n > err_cap) {
                            while (err_cap < res->err_len + (size_t)n) err_cap *= 2;
                            res->err_buf = realloc(res->err_buf, err_cap);
                        }
                        memcpy(res->err_buf + res->err_len, tmp, (size_t)n);
                        res->err_len += (size_t)n;
                    }
                } else if (n == 0 || (n < 0 && errno != EAGAIN && errno != EWOULDBLOCK)) {
                    if (is_out) out_open = 0;
                    else err_open = 0;
                }
            }
        }
    }

    close(out_pipe[0]);
    close(err_pipe[0]);

    int status = 0;
    struct rusage ru;
    memset(&ru, 0, sizeof(ru));
    while (wait4(pid, &status, 0, &ru) < 0 && errno == EINTR) {}
    uint64_t end = now_ms();

    res->time_ms = (uint32_t)(end - start);
    res->memory_kb = (uint32_t)(ru.ru_maxrss > 0 ? ru.ru_maxrss : 0);

    if (WIFEXITED(status)) {
        res->exit_code = WEXITSTATUS(status);
        res->term_signal = 0;
    } else if (WIFSIGNALED(status)) {
        res->term_signal = WTERMSIG(status);
        res->exit_code = 128 + res->term_signal;
    }
    return 0;
}

static void send_result(const exec_result_t *res) {
    write_exact(STDOUT_FILENO, "OCJR", 4);
    write_u32(STDOUT_FILENO, (uint32_t)res->exit_code);
    write_u32(STDOUT_FILENO, (uint32_t)res->term_signal);
    write_exact(STDOUT_FILENO, &res->timed_out, 1);
    write_exact(STDOUT_FILENO, &res->ole, 1);
    write_u32(STDOUT_FILENO, res->time_ms);
    write_u32(STDOUT_FILENO, res->memory_kb);
    write_u32(STDOUT_FILENO, (uint32_t)res->out_len);
    write_u32(STDOUT_FILENO, (uint32_t)res->err_len);
    if (res->out_len > 0) write_exact(STDOUT_FILENO, res->out_buf, res->out_len);
    if (res->err_len > 0) write_exact(STDOUT_FILENO, res->err_buf, res->err_len);
}

static int is_tar_blob(const uint8_t *buf, size_t len) {
    return len >= 265 && memcmp(buf + 257, "ustar", 5) == 0;
}

static int extract_tar(const uint8_t *buf, size_t len) {
    if (write_file("/tmp/.pkg.tar", buf, len, 0600) < 0) return -1;
    pid_t pid = fork();
    if (pid < 0) return -1;
    if (pid == 0) {
        char *argv[] = {"/bin/tar", "-xf", "/tmp/.pkg.tar", "-C", "/work", NULL};
        char *envp[] = {"PATH=/usr/local/bin:/usr/bin:/bin", NULL};
        execve(argv[0], argv, envp);
        _exit(127);
    }
    int status = 0;
    waitpid(pid, &status, 0);
    unlink("/tmp/.pkg.tar");
    return (WIFEXITED(status) && WEXITSTATUS(status) == 0) ? 0 : -1;
}

int main(void) {
    uint8_t header[6];
    if (read_exact(STDIN_FILENO, header, 6) < 0) return 1;
    if (memcmp(header, "OCJ1", 4) != 0) return 2;

    char mode = (char)header[4];
    uint8_t lang_len = header[5];
    if (lang_len == 0 || lang_len > 32) return 3;

    char lang[33];
    if (read_exact(STDIN_FILENO, lang, lang_len) < 0) return 4;
    lang[lang_len] = '\0';

    uint8_t u32buf[16];
    if (read_exact(STDIN_FILENO, u32buf, 16) < 0) return 5;
    uint32_t time_limit_ms = read_u32(u32buf);
    uint32_t mem_limit_kb = read_u32(u32buf + 4);
    uint32_t out_limit_bytes = read_u32(u32buf + 8);
    uint32_t code_len = read_u32(u32buf + 12);

    if (code_len > 16 * 1024 * 1024) return 6;
    uint8_t *code_buf = malloc(code_len ? code_len : 1);
    if (code_len > 0 && read_exact(STDIN_FILENO, code_buf, code_len) < 0) return 7;

    uint8_t slen_buf[4];
    if (read_exact(STDIN_FILENO, slen_buf, 4) < 0) return 8;
    uint32_t stdin_len = read_u32(slen_buf);
    if (stdin_len > 16 * 1024 * 1024) return 9;
    uint8_t *stdin_buf = malloc(stdin_len ? stdin_len : 1);
    if (stdin_len > 0 && read_exact(STDIN_FILENO, stdin_buf, stdin_len) < 0) return 10;

    char *compile_env[] = {"PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", "HOME=/tmp", NULL};
    char *user_env[] = {"PATH=/usr/local/bin:/usr/bin:/bin", "HOME=/tmp", NULL};

    exec_result_t res;

    if (mode == 'C') {
        if (strcmp(lang, "c") == 0) {
            write_file("/work/main.c", code_buf, code_len, 0644);
            char *argv[] = {"/usr/bin/gcc", "-O2", "-std=c17", "/work/main.c", "-o", "/work/main", "-lm", NULL};
            run_child(argv, compile_env, -1, time_limit_ms, out_limit_bytes, 0, &res);
            unlink("/work/main.c");
        } else if (strcmp(lang, "cpp") == 0) {
            write_file("/work/main.cpp", code_buf, code_len, 0644);
            char *argv[] = {"/usr/bin/g++", "-O2", "-std=c++17", "/work/main.cpp", "-o", "/work/main", NULL};
            run_child(argv, compile_env, -1, time_limit_ms, out_limit_bytes, 0, &res);
            unlink("/work/main.cpp");
        } else if (strcmp(lang, "java") == 0) {
            write_file("/work/Main.java", code_buf, code_len, 0644);
            char *argv[] = {"/usr/bin/javac", "/work/Main.java", NULL};
            run_child(argv, compile_env, -1, time_limit_ms, out_limit_bytes, 0, &res);
            unlink("/work/Main.java");
        } else {
            return 11;
        }

        if (res.exit_code == 0 && !res.timed_out && !res.ole) {
            /* Package /work compiled outputs into a tar stream in res.out_buf */
            free(res.out_buf);
            res.out_buf = NULL;
            res.out_len = 0;

            int tp[2];
            pipe(tp);
            pid_t tpid = fork();
            if (tpid == 0) {
                dup2(tp[1], STDOUT_FILENO);
                close(tp[0]);
                close(tp[1]);
                char *targv[] = {"/bin/tar", "-cf", "-", "-C", "/work", ".", NULL};
                execve(targv[0], targv, compile_env);
                _exit(127);
            }
            close(tp[1]);
            size_t cap = 8192;
            res.out_buf = malloc(cap);
            ssize_t n;
            uint8_t tmp[4096];
            while ((n = read(tp[0], tmp, sizeof(tmp))) > 0) {
                if (res.out_len + (size_t)n > cap) {
                    while (cap < res.out_len + (size_t)n) cap *= 2;
                    res.out_buf = realloc(res.out_buf, cap);
                }
                memcpy(res.out_buf + res.out_len, tmp, (size_t)n);
                res.out_len += (size_t)n;
            }
            close(tp[0]);
            waitpid(tpid, NULL, 0);
        }
        send_result(&res);
        return 0;
    }

    /* Run mode */
    int stdin_fd = create_unlinked_stdin(stdin_buf, stdin_len);
    if (stdin_fd < 0) return 12;

    if (strcmp(lang, "python") == 0) {
        write_file("/work/main.py", code_buf, code_len, 0644);
        char *argv[] = {"/usr/local/bin/python3", "-I", "/work/main.py", NULL};
        run_child(argv, user_env, stdin_fd, time_limit_ms, out_limit_bytes, 1, &res);
    } else if (strcmp(lang, "javascript") == 0) {
        write_file("/work/main.js", code_buf, code_len, 0644);
        char xmx[32];
        uint32_t heap_mb = mem_limit_kb / 1024;
        if (heap_mb < 32) heap_mb = 32;
        snprintf(xmx, sizeof(xmx), "--max-old-space-size=%u", heap_mb);
        char *argv[] = {"/usr/bin/node", xmx, "/work/main.js", NULL};
        run_child(argv, user_env, stdin_fd, time_limit_ms, out_limit_bytes, 1, &res);
    } else if (strcmp(lang, "c") == 0 || strcmp(lang, "cpp") == 0) {
        if (is_tar_blob(code_buf, code_len)) {
            if (extract_tar(code_buf, code_len) < 0) return 13;
        } else {
            /* Single-step compile then run */
            exec_result_t cres;
            if (strcmp(lang, "c") == 0) {
                write_file("/work/main.c", code_buf, code_len, 0644);
                char *cargv[] = {"/usr/bin/gcc", "-O2", "-std=c17", "/work/main.c", "-o", "/work/main", "-lm", NULL};
                run_child(cargv, compile_env, -1, 15000, 1048576, 0, &cres);
                unlink("/work/main.c");
            } else {
                write_file("/work/main.cpp", code_buf, code_len, 0644);
                char *cargv[] = {"/usr/bin/g++", "-O2", "-std=c++17", "/work/main.cpp", "-o", "/work/main", NULL};
                run_child(cargv, compile_env, -1, 15000, 1048576, 0, &cres);
                unlink("/work/main.cpp");
            }
            if (cres.exit_code != 0) {
                send_result(&cres);
                return 0;
            }
        }
        chmod("/work/main", 0755);
        char *argv[] = {"/work/main", NULL};
        run_child(argv, user_env, stdin_fd, time_limit_ms, out_limit_bytes, 1, &res);
    } else if (strcmp(lang, "java") == 0) {
        if (is_tar_blob(code_buf, code_len)) {
            if (extract_tar(code_buf, code_len) < 0) return 14;
        } else {
            exec_result_t cres;
            write_file("/work/Main.java", code_buf, code_len, 0644);
            char *cargv[] = {"/usr/bin/javac", "/work/Main.java", NULL};
            run_child(cargv, compile_env, -1, 15000, 1048576, 0, &cres);
            unlink("/work/Main.java");
            if (cres.exit_code != 0) {
                send_result(&cres);
                return 0;
            }
        }
        char xmx[32];
        uint32_t heap_mb = mem_limit_kb / 1024;
        if (heap_mb < 32) heap_mb = 32;
        snprintf(xmx, sizeof(xmx), "-Xmx%um", heap_mb);
        char *argv[] = {"/usr/bin/java", xmx, "-XX:+ExitOnOutOfMemoryError", "-cp", "/work", "Main", NULL};
        run_child(argv, user_env, stdin_fd, time_limit_ms, out_limit_bytes, 1, &res);
    } else {
        return 15;
    }

    send_result(&res);
    return 0;
}
