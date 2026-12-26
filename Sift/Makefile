CC ?= cc
WARN = -std=c11 -Wall -Wextra -Wpedantic
ifeq ($(shell uname -s),Darwin)
LIB = native/libsearchcore.dylib
LINK = -dynamiclib
else
LIB = native/libsearchcore.so
LINK = -shared
endif
.PHONY: all sanitize test web
all: $(LIB)

$(LIB): native/core.c native/core.h
	$(CC) $(WARN) -O3 -fPIC $(LINK) native/core.c -o $@ -lm

sanitize:
	$(CC) $(WARN) -g -O1 -fno-omit-frame-pointer -fsanitize=address,undefined native/core.c native/test.c -o native/check -lm
	UBSAN_OPTIONS=halt_on_error=1 ./native/check

test: all
	.venv/bin/python -m pytest -q tests

web:
	cd frontend && npm ci && npm run build
