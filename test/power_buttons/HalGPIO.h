#pragma once
#include <array>
#include <cstdint>
#include <deque>

class HalGPIO {
 public:
  struct ButtonEdge {
    uint8_t button;
    bool pressed;
    unsigned long timeMs;
  };
  // Touch API required by MappedInputManager's header. This host test only drives
  // the button-event FSM, so no touch gesture is ever produced here.
  struct TouchEvent {
    enum class Type : uint8_t { Tap, Swipe, Hold, HomeTap, HomeLong };
    Type type = Type::Tap;
    float x1 = 0.0f;
    float y1 = 0.0f;
    float x2 = 0.0f;
    float y2 = 0.0f;
    uint32_t heldMs = 0;
  };
  bool hasTouch() const { return false; }
  bool isTouching() const { return false; }
  bool wasTouchActivity() const { return false; }
  bool popTouchEvent(TouchEvent&) const { return false; }
  std::deque<ButtonEdge> edges;
  std::array<bool, 9> held{};
  void edge(uint8_t button, bool pressed, unsigned long time) {
    held[button] = pressed;
    edges.push_back({button, pressed, time});
  }
  bool popButtonEdge(ButtonEdge& out) {
    if (edges.empty()) return false;
    out = edges.front();
    edges.pop_front();
    return true;
  }
  void flushButtonEdges() { edges.clear(); }
  void update() {}
  bool hasPendingInput() const { return !edges.empty(); }
};
