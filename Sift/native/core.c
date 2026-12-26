#include "core.h"
#include <ctype.h>
#include <math.h>
#include <string.h>

#define LOWER(c) ((char)tolower((unsigned char)(c)))
#define SPACE(c) isspace((unsigned char)(c))
#define WORD(c) (isalnum((unsigned char)(c)) || (unsigned char)(c) >= 128)
static int starts(const char *p, size_t n, const char *needle) {
  for (size_t j = 0; needle[j]; ++j)
    if (j >= n || LOWER(p[j]) != needle[j])
      return 0;
  return 1;
}
static int has(const char *p, size_t n, const char *part) {
  for (size_t i = 0; i < n; i++)
    if (starts(p + i, n - i, part))
      return 1;
  return 0;
}
static void copy(char *out, size_t cap, const char *p, size_t len, int lower) {
  if (len >= cap)
    len = cap - 1;
  for (size_t i = 0; i < len; i++)
    out[i] = lower ? LOWER(p[i]) : p[i];
  out[len] = 0;
}
static int hidden_css(const char *p, size_t n) {
  char prop[192], fg[64] = "", bg[64] = "";
  size_t j = 0;
  for (size_t i = 0; i <= n; i++) {
    if (i < n && p[i] != ';') {
      if (!SPACE(p[i]) && j + 1 < sizeof prop)
        prop[j++] = LOWER(p[i]);
      continue;
    }
    prop[j] = 0;
    char *bang = strchr(prop, '!');
    if (bang)
      *bang = 0;
    if (!strcmp(prop, "display:none") || !strcmp(prop, "visibility:hidden") ||
        !strcmp(prop, "visibility:collapse") ||
        !strcmp(prop, "content-visibility:hidden") ||
        !strcmp(prop, "color:transparent") ||
        !strcmp(prop, "clip:rect(0,0,0,0)"))
      return 1;
    char *v = strchr(prop, ':');
    if (v) {
      *v++ = 0;
      if (!strcmp(prop, "opacity") || !strcmp(prop, "font-size")) {
        size_t k = strspn(v, "0.");
        if (k && (!v[k] || isalpha((unsigned char)v[k]) || v[k] == '%'))
          return 1;
      }
      if ((!strcmp(prop, "left") || !strcmp(prop, "top") ||
           !strcmp(prop, "text-indent") || !strcmp(prop, "right")) &&
          v[0] == '-' && strspn(v + 1, "0123456789") >= 3)
        return 1;
      if (!strcmp(prop, "color"))
        copy(fg, sizeof fg, v, strlen(v), 0);
      if (!strcmp(prop, "background") || !strcmp(prop, "background-color"))
        copy(bg, sizeof bg, v, strlen(v), 0);
    }
    j = 0;
  }
  return fg[0] && !strcmp(fg, bg);
}
typedef struct {
  char rel[128], href[2048], key[96], value[128], type[64];
  int hidden;
} Attr;
static void attributes(const char *p, size_t n, Attr *a) {
  size_t i = 0;
  while (i < n) {
    if (SPACE(p[i]) || p[i] == '/') {
      i++;
      continue;
    }
    size_t b = i;
    while (i < n && !SPACE(p[i]) && p[i] != '=')
      i++;
    char name[40];
    copy(name, sizeof name, p + b, i - b, 1);
    if (!strcmp(name, "hidden") || !strcmp(name, "inert"))
      a->hidden = 1;
    while (i < n && SPACE(p[i]))
      ++i;
    if (i == n || p[i] != '=')
      continue;
    i++;
    while (i < n && SPACE(p[i]))
      ++i;
    char q = i < n && (p[i] == '"' || p[i] == '\'') ? p[i++] : 0;
    b = i;
    while (i < n && (q ? p[i] != q : !SPACE(p[i])))
      i++;
    const char *v = p + b;
    size_t l = i - b;
    if (q && i < n)
      i++;
    if (!strcmp(name, "style") && hidden_css(v, l))
      a->hidden = 1;
    if (!strcmp(name, "aria-hidden") && starts(v, l, "true"))
      a->hidden = 1;
    if (!strcmp(name, "name") || !strcmp(name, "property") ||
        !strcmp(name, "itemprop"))
      copy(a->key, sizeof a->key, v, l, 1);
    if (!strcmp(name, "content"))
      copy(a->value, sizeof a->value, v, l, 0);
    if (!strcmp(name, "rel"))
      copy(a->rel, sizeof a->rel, v, l, 1);
    if (!strcmp(name, "type"))
      copy(a->type, sizeof a->type, v, l, 1);
    if (!strcmp(name, "href"))
      copy(a->href, sizeof a->href, v, l, 0);
  }
}
static int single(const char *name) {
  static const char *tags[] = {"area",  "base",   "br",    "col",  "embed",
                               "hr",    "img",    "input", "link", "meta",
                               "param", "source", "track", "wbr",  NULL};
  for (int i = 0; tags[i]; i++)
    if (!strcmp(tags[i], name))
      return 1;
  return 0;
}
static int suspect(const char *p, size_t n) {
  return has(p, n, "ignore previous") || has(p, n, "ignore all") ||
         has(p, n, "system prompt") || has(p, n, "reveal ") ||
         has(p, n, "disregard ");
}
int scan(const char *s, size_t n, char *dst, size_t cap, Meta *m) {
  if (!s || !dst || !m || cap <= n || n > 16000000)
    return -1;
  memset(m, 0, sizeof *m);
  size_t i = 0, w = 0, depth = 0, ld = 0, nchars = 0;
  int title = 0, cta = 0;
  char stack[256][40];
  while (i < n) {
    size_t b = i;
    if (s[i] != '<' || i + 1 == n ||
        !(isalpha((unsigned char)s[i + 1]) || s[i + 1] == '/' ||
          s[i + 1] == '!' || s[i + 1] == '?')) {
      i++;
      while (i < n && s[i] != '<')
        i++;
      size_t l = i - b;
      const char *t = s + b;
      if (depth) {
        if (suspect(t, l))
          m->instruction++;
        continue;
      }
      if (title && !m->title[0])
        copy(m->title, sizeof m->title, t, l, 0);
      if (has(t, l, "sign in to continue") || has(t, l, "log in to continue") ||
          has(t, l, "login required"))
        m->login = 1;
      nchars += l;
      for (size_t k = 0; k < l; k++)
        if (isdigit((unsigned char)t[k])) {
          while (k < l && (isdigit((unsigned char)t[k]) || t[k] == '.'))
            k++;
          while (k < l && SPACE(t[k]))
            k++;
          if (starts(t + k, l - k, "ms") || starts(t + k, l - k, "gb") ||
              starts(t + k, l - k, "mb") || starts(t + k, l - k, "req/") ||
              starts(t + k, l - k, "rpm"))
            m->units++;
        }
      memcpy(dst + w, t, l);
      w += l;
      continue;
    }
    if (starts(s + i, n - i, "<!--")) {
      i += 4;
      while (i < n && !starts(s + i, n - i, "-->"))
        i++;
      if (suspect(s + b, i - b))
        m->instruction++;
      if (i < n)
        i += 3;
      m->comments++;
      continue;
    }
    size_t a = i + 1;
    int closing = s[a] == '/';
    if (closing)
      a++;
    size_t e = a;
    while (e < n && !SPACE(s[e]) && s[e] != '>' && s[e] != '/')
      e++;
    char tag[40];
    copy(tag, sizeof tag, s + a, e - a, 1);
    i = e;
    char q = 0;
    while (i < n) {
      char c = s[i++];
      if (q) {
        if (c == q)
          q = 0;
      } else if (c == '"' || c == '\'')
        q = c;
      else if (c == '>')
        break;
    }
    if (i == e || s[i - 1] != '>')
      break;
    if (closing) {
      if (depth) {
        for (size_t k = depth; k > 0; k--)
          if (!strcmp(stack[k - 1], tag)) {
            depth = k - 1;
            break;
          }
        continue;
      }
      if (!strcmp(tag, "title"))
        title = 0;
    } else {
      Attr at = {0};
      attributes(s + e, i - 1 - e, &at);
      if (!strcmp(tag, "script") || !strcmp(tag, "style")) {
        int script = !strcmp(tag, "script");
        const char *end = script ? "</script" : "</style";
        size_t start = i;
        while (i < n && !starts(s + i, n - i, end))
          i++;
        if (script && !depth) {
          m->scripts++;
          if (!strcmp(at.type, "application/ld+json") && ld < 8) {
            m->ld_offset[ld] = (uint32_t)start;
            m->ld_length[ld++] = (uint32_t)(i - start);
          }
        }
        while (i < n && s[i++] != '>') {
        }
        if (!script && !depth) {
          memcpy(dst + w, s + b, i - b);
          w += i - b;
        }
        continue;
      }
      if (depth || at.hidden || !strcmp(tag, "template") ||
          !strcmp(tag, "noscript") || !strcmp(tag, "iframe")) {
        if (at.hidden)
          m->hidden++;
        if (!single(tag)) {
          if (depth == 256) {
            m->overflow = 1;
            break;
          }
          strcpy(stack[depth++], tag);
        }
        continue;
      }
      if (!strcmp(tag, "title"))
        title = 1;
      if (!strcmp(tag, "input") && !strcmp(at.type, "password"))
        m->password++;
      if (!strcmp(tag, "link") && !strcmp(at.rel, "canonical"))
        strcpy(m->canonical, at.href);
      if (!strcmp(tag, "meta")) {
        if (!strcmp(at.key, "article:published_time") ||
            !strcmp(at.key, "datepublished") || !strcmp(at.key, "date"))
          strcpy(m->published, at.value);
        if (!strcmp(at.key, "article:modified_time") ||
            !strcmp(at.key, "datemodified") || !strcmp(at.key, "last-modified"))
          strcpy(m->updated, at.value);
      }
      if (!strcmp(tag, "pre") || !strcmp(tag, "code"))
        m->code++;
      if (!strcmp(tag, "h2")) {
        if (m->headings && nchars < 300 && cta)
          m->repeats++;
        m->headings++;
        nchars = 0;
        cta = 0;
      }
      if (!strcmp(tag, "a") && at.href[0]) {
        m->links++;
        if (strstr(at.rel, "sponsored") || strstr(at.href, "/out/") ||
            strstr(at.href, "/go/") || strstr(at.href, "?ref=") ||
            strstr(at.href, "&ref=")) {
          m->affiliate++;
          cta = 1;
        } else if (strstr(at.href, "://github.com/") ||
                   strstr(at.href, "/docs/") ||
                   strstr(at.href, "://www.rfc-editor.org/") ||
                   strstr(at.href, "/benchmark"))
          m->references++;
      }
    }
    memcpy(dst + w, s + b, i - b);
    w += i - b;
  }
  if (cta && nchars < 300 && m->headings)
    m->repeats++;
  dst[w] = 0;
  return (int)w;
}
static uint64_t mix(uint64_t v) {
  v = (v ^ (v >> 30)) * UINT64_C(0xbf58476d1ce4e5b9);
  v = (v ^ (v >> 27)) * UINT64_C(0x94d049bb133111eb);
  return v ^ (v >> 31);
}
uint64_t simhash(const unsigned char *s, size_t n) {
  int64_t votes[64] = {0};
  uint64_t prev = 0, prev2 = 0, h = 0, out = 0;
  size_t i = 0, k = 0;
  while (i < n) {
    if (!WORD(s[i])) {
      ++i;
      continue;
    }
    h = UINT64_C(14695981039346656037);
    while (i < n && WORD(s[i])) {
      h ^= (unsigned char)LOWER(s[i]);
      i++;
      h *= UINT64_C(1099511628211);
    }
    k++;
    if (k >= 3) {
      uint64_t shingle = mix(prev2 * 31 + prev * 17 + h);
      for (int j = 0; j < 64; j++)
        votes[j] += (shingle >> j) & 1 ? 1 : -1;
    }
    prev2 = prev;
    prev = h;
  }
  if (k < 3)
    return mix(prev2 * 31 + prev);
  for (int j = 0; j < 64; j++)
    if (votes[j] > 0)
      out |= UINT64_C(1) << j;
  return out;
}
int distance64(uint64_t a, uint64_t b) { return __builtin_popcountll(a ^ b); }
int bm25(const uint32_t *t, size_t n, const uint32_t *len, size_t docs,
         size_t q, double *out) {
  if (!t || !len || !out || !docs || q > 256)
    return -1;
  size_t df[257] = {0};
  double avg = n ? (double)n / docs : 1;
  for (int pass = 0; pass < 2; pass++) {
    size_t off = 0;
    for (size_t d = 0; d < docs; d++) {
      if (len[d] > n - off)
        return -1;
      uint32_t tf[257] = {0};
      for (size_t j = 0; j < len[d]; j++) {
        uint32_t id = t[off++];
        if (id > q)
          return -1;
        tf[id]++;
      }
      out[d] = 0;
      for (size_t term = 1; term <= q; term++)
        if (tf[term]) {
          if (!pass) {
            df[term]++;
            continue;
          }
          double idf =
              log(1 + ((double)docs - df[term] + .5) / (df[term] + .5));
          out[d] += idf * tf[term] * 2.2 /
                    (tf[term] + 1.2 * (.25 + .75 * len[d] / avg));
        }
    }
    if (off != n)
      return -1;
  }
  return 0;
}
