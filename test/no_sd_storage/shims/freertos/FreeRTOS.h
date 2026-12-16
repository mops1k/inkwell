#pragma once
#include <cstdint>
using TickType_t = unsigned;
inline constexpr int pdTRUE = 1;
inline constexpr int pdFALSE = 0;
inline constexpr TickType_t portMAX_DELAY = ~0u;
#define pdMS_TO_TICKS(ms) (ms)
