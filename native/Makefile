# Build the native pieces.
#   make            host helper (build/tini-helper)
#   make win        Windows probe (build/system_info.exe), needs mingw-w64
#   make universal  macOS universal binary (arm64 + x86_64)
CC      ?= cc
CFLAGS  ?= -O2 -Wall -Wextra -std=c99
MINGW   ?= x86_64-w64-mingw32-gcc
BUILD   := build

all: $(BUILD)/tini-helper

$(BUILD):
	mkdir -p $(BUILD)

$(BUILD)/tini-helper: tini_helper.c | $(BUILD)
	$(CC) $(CFLAGS) -o $@ $<

universal: tini_helper.c | $(BUILD)
	clang $(CFLAGS) -arch arm64 -arch x86_64 -o $(BUILD)/tini-helper $<

win: $(BUILD)/system_info.exe

$(BUILD)/system_info.exe: win/system_info.c | $(BUILD)
	$(MINGW) -O2 -Wall -o $@ $< -static

clean:
	rm -rf $(BUILD)

.PHONY: all universal win clean
