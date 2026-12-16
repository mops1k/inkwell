#pragma once
#include <cstdint>

struct BoardConfig {
  struct SdPins {
    int8_t cs = 7;
    int8_t miso = 8;
    int8_t sclk = -1;
    int8_t mosi = -1;
    int8_t powerEnable = -1;
    bool powerActiveHigh = true;
  } sd;
  struct DisplayPins {
    int8_t cs = 3;
    int8_t sclk = 2;
    int8_t mosi = 1;
  } display;
  static BoardConfig ACTIVE;
};

inline BoardConfig BoardConfig::ACTIVE;
