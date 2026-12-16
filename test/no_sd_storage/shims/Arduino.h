#pragma once
#include <Print.h>
#include <driver/gpio.h>

inline constexpr int OUTPUT = 1;
inline constexpr int INPUT_PULLUP = 2;
inline constexpr int HIGH = 1;
inline constexpr int LOW = 0;

inline void delay(unsigned long) {}
inline void pinMode(int, int) {}
inline void digitalWrite(int, int) {}
