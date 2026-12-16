#pragma once

#include <cstdint>

// Hit-test registry for the on-screen button hints.
//
// Themes record the rectangles of the capsules/side hints they actually draw
// (while rendering), and ActivityManager checks a tap against them before the
// activity's own hit-testing. A tap on a hint therefore performs the same
// logical button action as pressing that button, on every screen that shows
// the hint bar. Kept dependency-free so host tests can exercise it directly.
namespace button_hint {

enum class Action : uint8_t { None, Back, Confirm, Left, Right, Up, Down, Home };

class Registry {
 public:
  static Registry& getInstance() {
    static Registry instance;
    return instance;
  }

  void clearAll() {
    clearBottom();
    clearSide();
  }

  void clearBottom() { bottomCount_ = 0; }
  void clearSide() { sideCount_ = 0; }

  void addBottom(const int x, const int y, const int width, const int height, const Action action) {
    add(bottom_, bottomCount_, x, y, width, height, action);
  }

  void addSide(const int x, const int y, const int width, const int height, const Action action) {
    add(side_, sideCount_, x, y, width, height, action);
  }

  Action hit(const int x, const int y) const {
    const Action bottom = hitIn(bottom_, bottomCount_, x, y);
    if (bottom != Action::None) return bottom;
    return hitIn(side_, sideCount_, x, y);
  }

 private:
  static constexpr int kMaxRegions = 8;
  struct Region {
    int x = 0;
    int y = 0;
    int width = 0;
    int height = 0;
    Action action = Action::None;
  };

  static void add(Region* regions, int& count, const int x, const int y, const int width, const int height,
                  const Action action) {
    if (action == Action::None || width <= 0 || height <= 0 || count >= kMaxRegions) return;
    regions[count++] = Region{x, y, width, height, action};
  }

  static Action hitIn(const Region* regions, const int count, const int x, const int y) {
    for (int i = 0; i < count; ++i) {
      const Region& region = regions[i];
      if (x >= region.x && x < region.x + region.width && y >= region.y && y < region.y + region.height) {
        return region.action;
      }
    }
    return Action::None;
  }

  Region bottom_[kMaxRegions] = {};
  int bottomCount_ = 0;
  Region side_[kMaxRegions] = {};
  int sideCount_ = 0;
};

}  // namespace button_hint
