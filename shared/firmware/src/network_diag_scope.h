#pragma once
#include <stdint.h>
#include <stddef.h>
#include <string.h>

// An SDK event contains no attempt generation or original enqueue timestamp.
// This is target/window filtering, not proof that an equal-SSID delayed event
// originated in this attempt. Raw reasons remain diagnostic only.
struct NetworkDiagScope {
    uint32_t generation = 0;
    uint64_t beginUs = 0;
    bool active = false;
    char target[33] = {};
    void open(uint32_t gen, const char *ssid) {
        generation = gen; beginUs = 0; active = false;
        memset(target, 0, sizeof(target));
        if (ssid) strncpy(target, ssid, sizeof(target)-1);
    }
    void begin(uint64_t now) { beginUs = now; active = true; }
    void close() { active = false; }
    bool matches(const uint8_t *ssid, size_t len) const {
        return ssid && len > 0 && len <= 32 && strlen(target) == len &&
            memcmp(target, ssid, len) == 0;
    }
    bool eligible(uint64_t now, const uint8_t *ssid, size_t len,
                  bool intentionalLeave) const {
        return active && beginUs && now >= beginUs && !intentionalLeave &&
            matches(ssid, len);
    }
};
