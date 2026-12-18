/* The sort loop lives in libc. The target comparator has no loop. */
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
static int cmp(const void *a, const void *b) {
    uint32_t x = *(const uint32_t *)a, y = *(const uint32_t *)b;
    return (x > y) - (x < y);
}
int main(int argc, char **argv) {
    if (argc != 3) return 2;
    size_t n = strtoul(argv[2], NULL, 0);
    if (n < 4 || n > 50000000) return 2;
    FILE *in = fopen(argv[1], "rb");
    uint32_t *v = malloc(n * sizeof(*v));
    if (!in || !v || fread(v, sizeof(*v), n, in) != n) return 1;
    fclose(in);
    qsort(v, n, sizeof(*v), cmp);
    if (fwrite(v, sizeof(*v), n, stdout) != n) return 1;
    free(v);
    return 0;
}
