#pragma once

#include <HalFrontlight.h>

#include <cstdint>

#include "CrossPointSettings.h"

// Keeps the live frontlight and the persisted settings in sync. Callers decide
// when to save the settings file (the quick panel saves on exit, the Power
// double-click shortcut saves immediately).
namespace FrontlightControl {
inline void setBrightness(uint8_t brightness) {
  if (brightness > 100) brightness = 100;
  Frontlight.setBrightness(brightness);
  SETTINGS.frontlightBrightness = brightness;
}

inline void setWarmth(uint8_t warmth) {
  if (warmth > 100) warmth = 100;
  Frontlight.setWarmth(warmth);
  SETTINGS.frontlightWarmth = warmth;
}

inline void setOn(const bool on) {
  // The SDK represents "on at 0%" as dark; keep 1% as the lowest lit level.
  if (on && Frontlight.brightness() < 1) {
    setBrightness(1);
  }
  Frontlight.setOn(on);
  SETTINGS.frontlightOn = on ? 1 : 0;
}

inline void toggleOn() { setOn(!Frontlight.isOn()); }
}  // namespace FrontlightControl
