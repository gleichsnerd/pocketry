# Prism -- build the library, the examples and the tests.
#
#   make            libprism.a and libprism.so (or .dylib) in build/
#   make test       build and run the C tests, then the Python ones
#   make examples   build/render_chord, which writes chord.wav
#   make docs       regenerate docs/parameters.md from the engine
#   make python     copy the library and factory content into python/prism_synth
#                   (then: pip install ./python)
#   make install    PREFIX=/usr/local by default

CC      ?= cc
PREFIX  ?= /usr/local
BUILD   := build
UNAME   := $(shell uname -s)
SOEXT   := $(if $(filter Darwin,$(UNAME)),dylib,so)

CFLAGS  ?= -O2
CFLAGS  += -std=c11 -fPIC -fvisibility=hidden -fno-math-errno -fno-trapping-math \
           -Wall -Wextra -Wno-unused-parameter -Iinclude -Isrc -Isrc/pocketry
ENGINE_FLAGS := -Dpk_module_entry=prism__module_entry -DPK_EXPORT=
LDLIBS  := -lm -lpthread

OBJS := $(BUILD)/prism_engine.o $(BUILD)/prism.o
HDRS := include/prism.h src/prism_protocol.h src/prism_fx.h $(wildcard src/pocketry/*.h)

.PHONY: all lib test examples docs python install clean

all: lib

lib: $(BUILD)/libprism.a $(BUILD)/libprism.$(SOEXT)

$(BUILD):
	mkdir -p $@

$(BUILD)/prism_engine.o: src/prism_engine.c $(HDRS) | $(BUILD)
	$(CC) $(CFLAGS) $(ENGINE_FLAGS) -c $< -o $@

$(BUILD)/prism.o: src/prism.c $(HDRS) | $(BUILD)
	$(CC) $(CFLAGS) -DPRISM_SHARED -c $< -o $@

$(BUILD)/libprism.a: $(OBJS)
	$(AR) rcs $@ $^

$(BUILD)/libprism.$(SOEXT): $(OBJS)
	$(CC) -shared $^ -o $@ $(LDLIBS)

$(BUILD)/render_chord: examples/render_chord.c $(BUILD)/libprism.a
	$(CC) -O2 -std=c11 -Wall -Iinclude $< $(BUILD)/libprism.a -o $@ $(LDLIBS)

$(BUILD)/test_prism: tests/test_prism.c $(BUILD)/libprism.a
	$(CC) -O2 -std=c11 -Wall -Iinclude $< $(BUILD)/libprism.a -o $@ $(LDLIBS)

examples: $(BUILD)/render_chord

test: $(BUILD)/test_prism lib
	$(BUILD)/test_prism
	PRISM_LIB=$(abspath $(BUILD)/libprism.$(SOEXT)) PYTHONPATH=python python3 -m unittest discover -s tests -p 'test_*.py'

docs: lib
	PRISM_LIB=$(abspath $(BUILD)/libprism.$(SOEXT)) PYTHONPATH=python python3 tools/gen_param_docs.py > docs/parameters.md

python: lib
	cp $(BUILD)/libprism.$(SOEXT) python/prism_synth/
	mkdir -p python/prism_synth/factory
	rm -rf python/prism_synth/factory/presets python/prism_synth/factory/wavetables
	cp -r presets wavetables python/prism_synth/factory/

install: lib
	install -d $(PREFIX)/include $(PREFIX)/lib
	install -m 644 include/prism.h $(PREFIX)/include/
	install -m 644 $(BUILD)/libprism.a $(BUILD)/libprism.$(SOEXT) $(PREFIX)/lib/

clean:
	rm -rf $(BUILD) python/prism_synth/factory python/prism_synth/libprism.*
