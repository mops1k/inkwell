#pragma once
#include <ctime>
class HalClock {
 public:
  static bool isSynced() { return false; }
  static time_t now() { return 0; }
};
