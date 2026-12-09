# PC unit tests for pure-C firmware modules (no Zephyr, no board).
#   make -C app/tests
#   Windows (WinLibs gcc): mingw32-make -C app/tests CC=gcc PYTHON=python
CC ?= cc
PYTHON ?= python3
CFLAGS += -std=c11 -Wall -Wextra -Werror -O1 -I../src
LDLIBS += -lm

test: test_robstride test_mit test_proto
	./test_robstride
	./test_mit
	$(PYTHON) ../../udp_protocol/protocol.py
	$(PYTHON) crosscheck_proto.py

test_robstride: test_robstride.c ../src/robstride.c ../src/robstride.h
	$(CC) $(CFLAGS) -o $@ test_robstride.c ../src/robstride.c $(LDLIBS)

test_mit: test_mit.c ../src/mit.c ../src/mit.h ../src/robstride.h
	$(CC) $(CFLAGS) -o $@ test_mit.c ../src/mit.c $(LDLIBS)

test_proto: test_proto.c ../src/proto.h
	$(CC) $(CFLAGS) -o $@ test_proto.c

clean:
	rm -f test_robstride test_mit test_proto test_robstride.exe test_mit.exe test_proto.exe

.PHONY: test clean
