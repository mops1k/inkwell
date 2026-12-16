#include "HalI2C.h"

#include <freertos/FreeRTOS.h>
#include <freertos/semphr.h>

namespace {
SemaphoreHandle_t i2cMutex() {
  // Function-local static: C++11 guarantees one-time, thread-safe init. Created
  // after the scheduler has started (first call is in setup), as FreeRTOS
  // objects must be.
  static SemaphoreHandle_t mutex = xSemaphoreCreateRecursiveMutex();
  return mutex;
}
}  // namespace

void HalI2C::begin() { (void)i2cMutex(); }

HalI2C::Lock::Lock() {
  SemaphoreHandle_t mutex = i2cMutex();
  if (mutex != nullptr) {
    locked_ = xSemaphoreTakeRecursive(mutex, portMAX_DELAY) == pdTRUE;
  }
}

HalI2C::Lock::~Lock() {
  if (locked_) {
    xSemaphoreGiveRecursive(i2cMutex());
  }
}
