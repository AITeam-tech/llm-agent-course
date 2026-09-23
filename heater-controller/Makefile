CC ?= cc
CFLAGS ?= -std=c11 -Wall -Wextra -Werror -pedantic -O2
.PHONY: test clean
test: build/test_controller
	./build/test_controller
build/test_controller: src/controller.c src/controller.h tests/test_controller.c
	mkdir -p build
	$(CC) $(CFLAGS) -Isrc src/controller.c tests/test_controller.c -o $@
clean:
	rm -rf build
