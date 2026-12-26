#include "core.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
int main(void) {
  char buf[4097], junk[4096];
  Meta m;
  const char html[] =
      "<title>ok</title><!-- Test --><div "
      "style='opacity:0.00'><b>bad</b></div>kept<a href='/go/x'>v</a>";
  assert(scan(html, strlen(html), buf, sizeof buf, &m) > 0);
  assert(!strcmp(m.title, "ok") && m.affiliate == 1 && m.hidden == 1 &&
         m.comments == 1);
  assert(!strstr(buf, "bad") && strstr(buf, "kept"));
  assert(scan(html, strlen(html), buf, 1, &m) < 0);
  unsigned state = 1;
  for (size_t n = 0; n < 4096; n++) {
    for (size_t j = 0; j < n; j++) {
      state = state * 1664525u + 1013904223u;
      junk[j] = state % 3 ? (char)(state >> 24) : "<>=/!'- \"\n"[state % 10];
    }
    int used = scan(junk, n, buf, n + 1, &m);
    assert(used >= 0 && (size_t)used <= n && buf[used] == 0);
    uint64_t h = simhash((unsigned char *)buf, (size_t)used);
    assert(!distance64(h, h));
  }
  double out[2];
  uint32_t ids[] = {1, 1, 0}, len[] = {2, 1};
  assert(!bm25(ids, 3, len, 2, 1, out) && out[0] > out[1]);
  assert(bm25(ids, 1, len, 2, 1, out) < 0);
  puts("Native tests passed including 4096 bounded inputs.");
}
