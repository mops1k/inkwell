#pragma once

#include "MappedInputManager.h"
#include "activities/Activity.h"
#include "components/themes/BaseTheme.h"
#include "util/ButtonNavigator.h"

// Quick frontlight panel opened from the top-edge swipe and the Power
// double-click action. Controls brightness, warm/cold temperature and on/off
// directly; changes are written to settings on exit.
class FrontlightPanelActivity final : public Activity {
 public:
  FrontlightPanelActivity(GfxRenderer& renderer, MappedInputManager& mappedInput)
      : Activity("FrontlightPanel", renderer, mappedInput) {}

  void onEnter() override;
  void onExit() override;
  void loop() override;
  void render(RenderLock&&) override;
  bool onTouchTap(int x, int y) override;
  bool onTouchSwipe(int xStart, int yStart, int xEnd, int yEnd) override;

 private:
  enum class Focus { Brightness, Warmth, Light };

  struct Layout {
    Rect header;
    Rect brightnessRow;
    Rect brightnessBar;
    Rect warmthRow;
    Rect warmthBar;
    Rect lightRow;
    bool hasWarmth = false;
  };

  [[nodiscard]] Layout computeLayout() const;
  [[nodiscard]] bool hasWarmthRow() const;
  [[nodiscard]] bool hitSlider(const Rect& row, const Rect& bar, int x, int y) const;
  void moveFocus(int delta);
  void adjustFocused(int delta);
  void adjustBrightness(int delta);
  void adjustWarmth(int delta);
  void setLight(bool on);
  void toggleLight();
  void markLightState();

  Focus focus = Focus::Brightness;
  bool dirty = false;
  bool lastSeenLightOn = false;
  ButtonNavigator buttonNavigator;
};
