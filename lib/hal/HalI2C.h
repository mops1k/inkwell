#pragma once

// Cross-task serialization for the shared touch/RTC/fuel-gauge I2C bus on
// boards that read I2C from a background input sampler (X4 Pro). The SDK's
// InputManager, BatteryMonitor and Rtc drivers all issue their own Wire
// transactions without a common lock; this mutex makes those sequences atomic
// across the sampler and loop tasks. Harmless on boards that never take it.
class HalI2C {
 public:
  static void begin();

  class Lock {
   public:
    Lock();
    ~Lock();
    Lock(const Lock&) = delete;
    Lock& operator=(const Lock&) = delete;

   private:
    bool locked_ = false;
  };
};
