#pragma once

// Fake ESP32 Preferences (NVS flash) for PC tests.
//
// Values live in one in-memory map shared by every Preferences object, so
// they survive a simulated reboot: destroy the FlightStore / SensorManager,
// make a new one, call begin() again, and it reads what was "saved".
// fakeFlashWipe() is the equivalent of erasing the flash.

#include <stddef.h>
#include <stdint.h>
#include <string.h>

#include <map>
#include <string>
#include <vector>

inline std::map<std::string, std::vector<uint8_t>>& fakeFlash() {
  static std::map<std::string, std::vector<uint8_t>> flash;
  return flash;
}

inline void fakeFlashWipe() { fakeFlash().clear(); }

class Preferences {
public:
  bool begin(const char* name, bool read_only = false) {
    ns_ = name ? name : "";
    read_only_ = read_only;
    open_ = true;
    return true;
  }
  void end() { open_ = false; }

  size_t putBytes(const char* key, const void* value, size_t len) {
    if (!open_ || read_only_ || key == nullptr || value == nullptr) return 0;
    const uint8_t* p = static_cast<const uint8_t*>(value);
    fakeFlash()[path(key)] = std::vector<uint8_t>(p, p + len);
    return len;
  }

  // Like the real one: copies at most max_len bytes and returns the stored
  // length, or 0 if the key doesn't exist.
  size_t getBytes(const char* key, void* buf, size_t max_len) {
    if (!open_ || key == nullptr) return 0;
    auto it = fakeFlash().find(path(key));
    if (it == fakeFlash().end()) return 0;
    const size_t n = it->second.size() < max_len ? it->second.size() : max_len;
    if (buf != nullptr) memcpy(buf, it->second.data(), n);
    return it->second.size();
  }

  size_t putFloat(const char* key, float value) { return putBytes(key, &value, sizeof(value)); }
  float getFloat(const char* key, float default_value = 0.0f) {
    float v = default_value;
    return getBytes(key, &v, sizeof(v)) == sizeof(v) ? v : default_value;
  }

  size_t putUInt(const char* key, uint32_t value) { return putBytes(key, &value, sizeof(value)); }
  uint32_t getUInt(const char* key, uint32_t default_value = 0) {
    uint32_t v = default_value;
    return getBytes(key, &v, sizeof(v)) == sizeof(v) ? v : default_value;
  }

private:
  std::string path(const char* key) const { return ns_ + "/" + key; }

  std::string ns_;
  bool read_only_ = false;
  bool open_ = false;
};
