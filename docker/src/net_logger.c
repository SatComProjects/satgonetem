/* SatGoNetEm per-satellite link-usage sampler.
 *
 * Usage: sgnl-net-logger <out> <interval_s> <token>
 *
 * Periodically reads statistics/{rx_bytes,tx_bytes} for every eth* interface
 * under $SGNL_SYSFS_NET (default: /sys/class/net) and appends one JSON object
 * per sample to <out>, mapping each interface name to max(rx_bps, tx_bps).
 * <token> is accepted on argv so host-side stop commands can identify the
 * process via pkill -f.
 */

#define _POSIX_C_SOURCE 200809L

#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <limits.h>
#include <math.h>
#include <signal.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#ifndef PATH_MAX
#define PATH_MAX 4096
#endif

#define IFACE_NAME_MAX 64

typedef struct {
    char name[IFACE_NAME_MAX];
    uint64_t rx;
    uint64_t tx;
} iface_state_t;

typedef struct {
    iface_state_t *items;
    size_t count;
    size_t capacity;
} iface_table_t;

typedef struct {
    char *data;
    size_t len;
    size_t cap;
} line_buf_t;

static volatile sig_atomic_t g_stop = 0;

static void handle_signal(int sig) {
    (void)sig;
    g_stop = 1;
}

static uint64_t now_ms(void) {
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0) {
        return 0;
    }
    return (uint64_t)ts.tv_sec * 1000u + (uint64_t)(ts.tv_nsec / 1000000L);
}

static int mkdir_p(const char *file_path) {
    char buf[PATH_MAX];
    size_t len = strlen(file_path);
    if (len == 0 || len >= sizeof(buf)) {
        errno = ENAMETOOLONG;
        return -1;
    }
    memcpy(buf, file_path, len + 1);

    char *slash = strrchr(buf, '/');
    if (slash == NULL || slash == buf) {
        return 0;
    }
    *slash = '\0';

    for (char *p = buf + 1; *p != '\0'; ++p) {
        if (*p == '/') {
            *p = '\0';
            if (mkdir(buf, 0755) != 0 && errno != EEXIST) {
                return -1;
            }
            *p = '/';
        }
    }
    if (mkdir(buf, 0755) != 0 && errno != EEXIST) {
        return -1;
    }
    return 0;
}

static bool read_u64_file(const char *path, uint64_t *out) {
    int fd = open(path, O_RDONLY);
    if (fd < 0) {
        return false;
    }
    char buf[64];
    ssize_t n = read(fd, buf, sizeof(buf) - 1);
    close(fd);
    if (n <= 0) {
        return false;
    }
    buf[n] = '\0';

    char *end = NULL;
    errno = 0;
    unsigned long long val = strtoull(buf, &end, 10);
    if (errno != 0 || end == buf) {
        return false;
    }
    while (*end == ' ' || *end == '\t' || *end == '\n' || *end == '\r') {
        ++end;
    }
    if (*end != '\0') {
        return false;
    }
    *out = (uint64_t)val;
    return true;
}

static iface_state_t *table_find(iface_table_t *table, const char *name) {
    for (size_t i = 0; i < table->count; ++i) {
        if (strcmp(table->items[i].name, name) == 0) {
            return &table->items[i];
        }
    }
    return NULL;
}

static iface_state_t *table_upsert(
    iface_table_t *table, const char *name, uint64_t rx, uint64_t tx, bool *is_new
) {
    iface_state_t *existing = table_find(table, name);
    if (existing != NULL) {
        *is_new = false;
        return existing;
    }
    if (table->count == table->capacity) {
        size_t new_cap = table->capacity == 0 ? 16 : table->capacity * 2;
        iface_state_t *grown = realloc(table->items, new_cap * sizeof(*grown));
        if (grown == NULL) {
            return NULL;
        }
        table->items = grown;
        table->capacity = new_cap;
    }
    iface_state_t *slot = &table->items[table->count++];
    snprintf(slot->name, sizeof(slot->name), "%s", name);
    slot->rx = rx;
    slot->tx = tx;
    *is_new = true;
    return slot;
}

static bool buf_append(line_buf_t *buf, const char *str, size_t len) {
    if (buf->len + len + 1 > buf->cap) {
        size_t new_cap = buf->cap == 0 ? 256 : buf->cap;
        while (new_cap < buf->len + len + 1) {
            new_cap *= 2;
        }
        char *grown = realloc(buf->data, new_cap);
        if (grown == NULL) {
            return false;
        }
        buf->data = grown;
        buf->cap = new_cap;
    }
    memcpy(buf->data + buf->len, str, len);
    buf->len += len;
    buf->data[buf->len] = '\0';
    return true;
}

static bool write_all(int fd, const char *data, size_t len) {
    size_t offset = 0;
    while (offset < len) {
        ssize_t written = write(fd, data + offset, len - offset);
        if (written < 0) {
            if (errno == EINTR) {
                continue;
            }
            return false;
        }
        offset += (size_t)written;
    }
    return true;
}

static uint64_t compute_bps(uint64_t delta_bytes, uint64_t elapsed_ms) {
    uint64_t q = delta_bytes / elapsed_ms;
    uint64_t r = delta_bytes % elapsed_ms;
    return q * 8000u + (r * 8000u) / elapsed_ms;
}

static void emit_sample(
    int out_fd,
    const char *sysfs_net,
    iface_table_t *table,
    line_buf_t *line,
    uint64_t now,
    uint64_t prev_ms,
    bool first
) {
    line->len = 0;
    if (!buf_append(line, "{", 1)) {
        return;
    }

    DIR *dir = opendir(sysfs_net);
    if (dir != NULL) {
        bool need_comma = false;
        struct dirent *ent;
        uint64_t elapsed = (now > prev_ms) ? (now - prev_ms) : 1u;

        while ((ent = readdir(dir)) != NULL) {
            const char *name = ent->d_name;
            if (strncmp(name, "eth", 3) != 0) {
                continue;
            }
            if (strlen(name) >= IFACE_NAME_MAX) {
                continue;
            }

            char rx_path[PATH_MAX];
            char tx_path[PATH_MAX];
            int rx_n = snprintf(
                rx_path, sizeof(rx_path), "%s/%s/statistics/rx_bytes", sysfs_net, name
            );
            int tx_n = snprintf(
                tx_path, sizeof(tx_path), "%s/%s/statistics/tx_bytes", sysfs_net, name
            );
            if (rx_n <= 0 || (size_t)rx_n >= sizeof(rx_path) ||
                tx_n <= 0 || (size_t)tx_n >= sizeof(tx_path)) {
                continue;
            }

            uint64_t rx = 0;
            uint64_t tx = 0;
            if (!read_u64_file(rx_path, &rx) || !read_u64_file(tx_path, &tx)) {
                continue;
            }

            bool is_new = false;
            iface_state_t *st = table_upsert(table, name, rx, tx, &is_new);
            if (st == NULL) {
                continue;
            }

            uint64_t bps = 0;
            if (!first && !is_new) {
                uint64_t drx = (rx >= st->rx) ? (rx - st->rx) : 0u;
                uint64_t dtx = (tx >= st->tx) ? (tx - st->tx) : 0u;
                uint64_t max_delta = (drx >= dtx) ? drx : dtx;
                bps = compute_bps(max_delta, elapsed);
            }
            st->rx = rx;
            st->tx = tx;

            char entry[IFACE_NAME_MAX + 32];
            int n = snprintf(
                entry,
                sizeof(entry),
                "%s\"%s\":%" PRIu64,
                need_comma ? "," : "",
                name,
                bps
            );
            if (n > 0 && (size_t)n < sizeof(entry)) {
                if (!buf_append(line, entry, (size_t)n)) {
                    break;
                }
                need_comma = true;
            }
        }
        closedir(dir);
    }

    if (buf_append(line, "}\n", 2)) {
        (void)write_all(out_fd, line->data, line->len);
    }
}

int main(int argc, char **argv) {
    if (argc < 4) {
        fprintf(stderr, "Usage: %s <out> <interval_s> <token>\n", argv[0]);
        return 2;
    }

    const char *out_path = argv[1];
    if (out_path[0] == '\0' || argv[3][0] == '\0') {
        fprintf(stderr, "Invalid empty argument\n");
        return 2;
    }

    char *end = NULL;
    errno = 0;
    double interval_s = strtod(argv[2], &end);
    if (errno != 0 || end == argv[2] || *end != '\0' ||
        !isfinite(interval_s) || interval_s <= 0.0) {
        fprintf(stderr, "interval_s must be a finite positive number\n");
        return 2;
    }

    struct timespec sleep_ts;
    sleep_ts.tv_sec = (time_t)interval_s;
    double frac = interval_s - (double)sleep_ts.tv_sec;
    long nsec = (long)(frac * 1e9);
    if (nsec < 0) {
        nsec = 0;
    } else if (nsec >= 1000000000L) {
        sleep_ts.tv_sec += 1;
        nsec = 0;
    }
    sleep_ts.tv_nsec = nsec;

    struct sigaction sa;
    memset(&sa, 0, sizeof(sa));
    sa.sa_handler = handle_signal;
    sigemptyset(&sa.sa_mask);
    sigaction(SIGTERM, &sa, NULL);
    sigaction(SIGINT, &sa, NULL);

    if (mkdir_p(out_path) != 0) {
        perror("mkdir_p");
        return 1;
    }

    int out_fd = open(out_path, O_WRONLY | O_CREAT | O_TRUNC | O_APPEND, 0644);
    if (out_fd < 0) {
        perror("open");
        return 1;
    }

    const char *sysfs_net = getenv("SGNL_SYSFS_NET");
    if (sysfs_net == NULL || sysfs_net[0] == '\0') {
        sysfs_net = "/sys/class/net";
    }

    iface_table_t table = {0};
    line_buf_t line = {0};

    uint64_t prev_ms = now_ms();
    emit_sample(out_fd, sysfs_net, &table, &line, prev_ms, prev_ms, true);

    while (!g_stop) {
        if (nanosleep(&sleep_ts, NULL) != 0) {
            if (errno == EINTR && g_stop) {
                break;
            }
            if (errno == EINTR) {
                continue;
            }
            break;
        }
        if (g_stop) {
            break;
        }
        uint64_t current_ms = now_ms();
        emit_sample(out_fd, sysfs_net, &table, &line, current_ms, prev_ms, false);
        prev_ms = current_ms;
    }

    free(line.data);
    free(table.items);
    close(out_fd);
    return 0;
}
