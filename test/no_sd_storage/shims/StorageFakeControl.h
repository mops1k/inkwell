#pragma once
#include <atomic>

namespace storage_fake {
inline std::atomic<bool> mountable{false};
inline std::atomic<unsigned> beginCalls{0};
inline std::atomic<unsigned> volCalls{0};
inline void reset(bool canMount) {
  mountable = canMount;
  beginCalls = 0;
  volCalls = 0;
}
inline void touch() { ++volCalls; }
}  // namespace storage_fake
