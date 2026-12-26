#ifndef SIFT_CORE_H
#define SIFT_CORE_H
#include <stddef.h>
#include <stdint.h>
typedef struct {
  char title[384], canonical[2048], published[96], updated[96];
  uint32_t hidden, comments, instruction, login, password, scripts, links,
      affiliate, references, code, headings, repeats, units, overflow;
  uint32_t ld_offset[8], ld_length[8];
} Meta;
// Clean buffer capacity must be >= size+1. Offsets refer to the original input.
int scan(const char *src, size_t size, char *clean, size_t capacity, Meta *m);
uint64_t simhash(const unsigned char *data, size_t size);
int distance64(uint64_t a, uint64_t b);
// Token IDs are 1..qsize for query terms and zero for other terms.
int bm25(const uint32_t *tokens, size_t size, const uint32_t *lengths,
         size_t docs, size_t qsize, double *scores);
#endif
