#pragma once
#include <mutex>
#include <freertos/FreeRTOS.h>

struct TestSemaphore {
  std::recursive_mutex mutex;
};
using SemaphoreHandle_t = TestSemaphore*;

inline SemaphoreHandle_t xSemaphoreCreateRecursiveMutex() { return new TestSemaphore(); }
inline SemaphoreHandle_t xSemaphoreCreateMutex() { return new TestSemaphore(); }
inline int xSemaphoreTakeRecursive(SemaphoreHandle_t s, TickType_t) {
  if (!s) return pdFALSE;
  s->mutex.lock();
  return pdTRUE;
}
inline int xSemaphoreTake(SemaphoreHandle_t s, TickType_t) { return xSemaphoreTakeRecursive(s, 0); }
inline int xSemaphoreGiveRecursive(SemaphoreHandle_t s) {
  if (!s) return pdFALSE;
  s->mutex.unlock();
  return pdTRUE;
}
inline int xSemaphoreGive(SemaphoreHandle_t s) { return xSemaphoreGiveRecursive(s); }
