/* Variable trip counts and an optional second path. Verify the emitted CFG. */
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#define NOINLINE __attribute__((noinline))

static NOINLINE uint32_t side(uint32_t x) {
    return ((x << 13) | (x >> 19)) + 0x9e3779b9u;
}

static NOINLINE uint32_t tight(uint32_t x, unsigned n) {
    uint32_t y = x ^ 0x428a2f98u, z = x + 33, w = x - 17;
    for (unsigned i = 0; i < n; i++) {
        x = (x << 7 | x >> 25) + i;
        y = (y << 9 | y >> 23) ^ i;
        z = (z << 11 | z >> 21) + i;
        w = (w << 5 | w >> 27) ^ i;
    }
    return (x + y) ^ (z + w);
}

static NOINLINE uint32_t multi(uint32_t x, unsigned n, unsigned mask) {
    uint32_t y = x + 17;
    for (unsigned i = 0; i < n; i++) {
        x = (x << 7 | x >> 25) + y;
        y = (y << 9 | y >> 23) ^ i;
        if ((i & mask) == 0) x = side(x);
        y ^= x >> 3;
    }
    return x + y;
}

int main(int argc, char **argv) {
    if (argc != 5) return 2;
    uint32_t x = (uint32_t)strtoul(argv[1], NULL, 0);
    unsigned n = (unsigned)strtoul(argv[2], NULL, 0);
    unsigned mask = (unsigned)strtoul(argv[3], NULL, 0);
    unsigned reps = (unsigned)strtoul(argv[4], NULL, 0);
    if (!reps || !n) return 2;
    uint64_t digest = x;
    for (unsigned i = 0; i < reps; ++i) {
        x = mask ? multi(x + i, n, mask) : tight(x + i, n);
        digest = (digest ^ x) * UINT64_C(1099511628211);
    }
    printf("%" PRIu32 " %" PRIu64 "\n", x, digest);
    return 0;
}
