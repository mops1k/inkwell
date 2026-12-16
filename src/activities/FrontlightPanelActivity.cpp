#include "FrontlightPanelActivity.h"

#include <HalFrontlight.h>
#include <I18n.h>

#include <algorithm>
#include <cstdio>

#include "CrossPointSettings.h"
#include "components/UITheme.h"
#include "fontIds.h"
#include "util/FrontlightControl.h"
#include "util/SliderView.h"

namespace {
constexpr int kBarHeight = 22;
constexpr int kMaxRowHeight = 150;
constexpr int kSliderTouchMarginX = 6;
constexpr int kSliderTouchMarginY = 12;
}  // namespace

void FrontlightPanelActivity::onEnter() {
  Activity::onEnter();
  if (Frontlight.present() && Frontlight.brightness() < 1) {
    FrontlightControl::setBrightness(1);
    dirty = true;
  }
  focus = Focus::Brightness;
  markLightState();
  requestUpdate();
}

void FrontlightPanelActivity::onExit() {
  if (dirty) SETTINGS.saveToFile();
  Activity::onExit();
}

void FrontlightPanelActivity::markLightState() { lastSeenLightOn = Frontlight.isOn(); }

bool FrontlightPanelActivity::hasWarmthRow() const { return Frontlight.hasColorTemperature(); }

void FrontlightPanelActivity::moveFocus(const int delta) {
  const bool hasWarmth = hasWarmthRow();
  Focus rows[3];
  int count = 0;
  rows[count++] = Focus::Brightness;
  if (hasWarmth) rows[count++] = Focus::Warmth;
  rows[count++] = Focus::Light;

  int current = 0;
  for (int i = 0; i < count; ++i) {
    if (rows[i] == focus) {
      current = i;
      break;
    }
  }
  current = (current + delta + count) % count;
  focus = rows[current];
  requestUpdate();
}

void FrontlightPanelActivity::adjustBrightness(const int delta) {
  int next = static_cast<int>(Frontlight.brightness()) + delta;
  if (next < 1) next = 1;
  if (next > 100) next = 100;
  if (next == static_cast<int>(Frontlight.brightness())) return;

  FrontlightControl::setBrightness(static_cast<uint8_t>(next));
  if (!Frontlight.isOn()) FrontlightControl::setOn(true);
  dirty = true;
  markLightState();
  requestUpdate();
}

void FrontlightPanelActivity::adjustWarmth(const int delta) {
  int next = static_cast<int>(Frontlight.warmth()) + delta;
  if (next < 0) next = 0;
  if (next > 100) next = 100;
  if (next == static_cast<int>(Frontlight.warmth())) return;

  FrontlightControl::setWarmth(static_cast<uint8_t>(next));
  dirty = true;
  requestUpdate();
}

void FrontlightPanelActivity::setLight(const bool on) {
  if (Frontlight.isOn() == on) return;
  FrontlightControl::setOn(on);
  dirty = true;
  markLightState();
  requestUpdate();
}

void FrontlightPanelActivity::toggleLight() {
  FrontlightControl::toggleOn();
  dirty = true;
  markLightState();
  requestUpdate();
}

void FrontlightPanelActivity::adjustFocused(const int delta) {
  switch (focus) {
    case Focus::Brightness:
      adjustBrightness(delta);
      break;
    case Focus::Warmth:
      if (hasWarmthRow()) adjustWarmth(delta);
      break;
    case Focus::Light:
      setLight(delta > 0);
      break;
  }
}

FrontlightPanelActivity::Layout FrontlightPanelActivity::computeLayout() const {
  Layout layout;
  const auto& metrics = UITheme::getInstance().getMetrics();
  const Rect contentRect = UITheme::getContentRect(renderer, true, false);
  layout.header = Rect{contentRect.x, contentRect.y + metrics.topPadding, contentRect.width, metrics.headerHeight};

  const int top = layout.header.y + layout.header.height + metrics.verticalSpacing;
  const int bottom = contentRect.y + contentRect.height;
  const int available = std::max(0, bottom - top);
  layout.hasWarmth = hasWarmthRow();
  const int rowCount = layout.hasWarmth ? 3 : 2;
  int rowHeight = available / rowCount;
  if (rowHeight > kMaxRowHeight) rowHeight = kMaxRowHeight;
  if (rowHeight < 1) rowHeight = 1;
  int y = top + std::max(0, (available - rowHeight * rowCount) / 2);

  const int labelLineHeight = renderer.getLineHeight(UI_12_FONT_ID);
  const auto barForRow = [&](const Rect& row) {
    int barY = row.y + labelLineHeight + 10;
    if (barY + kBarHeight + 8 > row.y + row.height) barY = row.y + row.height - kBarHeight - 6;
    if (barY < row.y) barY = row.y;
    const int barX = row.x + metrics.contentSidePadding;
    const int barWidth = std::max(0, row.width - 2 * metrics.contentSidePadding);
    return Rect{barX, barY, barWidth, kBarHeight};
  };

  layout.brightnessRow = Rect{contentRect.x, y, contentRect.width, rowHeight};
  layout.brightnessBar = barForRow(layout.brightnessRow);
  y += rowHeight;
  if (layout.hasWarmth) {
    layout.warmthRow = Rect{contentRect.x, y, contentRect.width, rowHeight};
    layout.warmthBar = barForRow(layout.warmthRow);
    y += rowHeight;
  }
  layout.lightRow = Rect{contentRect.x, y, contentRect.width, rowHeight};
  return layout;
}

bool FrontlightPanelActivity::hitSlider(const Rect& row, const Rect& bar, const int x, const int y) const {
  if (bar.width <= 0 || bar.height <= 0) return false;
  if (y < row.y || y >= row.y + row.height) return false;
  return x >= bar.x - kSliderTouchMarginX && x < bar.x + bar.width + kSliderTouchMarginX &&
         y >= bar.y - kSliderTouchMarginY && y < bar.y + bar.height + kSliderTouchMarginY;
}

void FrontlightPanelActivity::loop() {
  if (Frontlight.present() && Frontlight.isOn() != lastSeenLightOn) {
    // The Power double-click shortcut can change the live state while this panel
    // is open; refresh the displayed On/Off state.
    markLightState();
    requestUpdate();
  }

  if (mappedInput.wasPressed(MappedInputManager::Button::Back)) {
    finish();
    return;
  }
  if (mappedInput.wasPressed(MappedInputManager::Button::Up)) {
    moveFocus(-1);
    return;
  }
  if (mappedInput.wasPressed(MappedInputManager::Button::Down)) {
    moveFocus(1);
    return;
  }
  if (mappedInput.wasPressed(MappedInputManager::Button::Confirm)) {
    toggleLight();
    return;
  }

  buttonNavigator.onPressAndContinuous({MappedInputManager::Button::Left}, [this] { adjustFocused(-1); });
  buttonNavigator.onPressAndContinuous({MappedInputManager::Button::Right}, [this] { adjustFocused(1); });
}

bool FrontlightPanelActivity::onTouchTap(const int x, const int y) {
  if (!Frontlight.present()) return true;

  const Layout layout = computeLayout();
  if (hitSlider(layout.brightnessRow, layout.brightnessBar, x, y)) {
    const int value = SliderView::valueAtX(layout.brightnessBar.x, layout.brightnessBar.width, 1, 100, x);
    bool changed = false;
    if (value != static_cast<int>(Frontlight.brightness())) {
      FrontlightControl::setBrightness(static_cast<uint8_t>(value));
      changed = true;
    }
    if (!Frontlight.isOn()) {
      FrontlightControl::setOn(true);
      changed = true;
    }
    if (changed) dirty = true;
    focus = Focus::Brightness;
    markLightState();
    requestUpdate();
    return true;
  }

  if (layout.hasWarmth && hitSlider(layout.warmthRow, layout.warmthBar, x, y)) {
    const int value = SliderView::valueAtX(layout.warmthBar.x, layout.warmthBar.width, 0, 100, x);
    if (value != static_cast<int>(Frontlight.warmth())) {
      FrontlightControl::setWarmth(static_cast<uint8_t>(value));
      dirty = true;
    }
    focus = Focus::Warmth;
    requestUpdate();
    return true;
  }

  if (x >= layout.lightRow.x && x < layout.lightRow.x + layout.lightRow.width && y >= layout.lightRow.y &&
      y < layout.lightRow.y + layout.lightRow.height) {
    focus = Focus::Light;
    toggleLight();
    return true;
  }

  return true;
}

bool FrontlightPanelActivity::onTouchSwipe(const int xStart, const int yStart, const int xEnd, const int yEnd) {
  const int dx = xEnd - xStart;
  const int dy = yEnd - yStart;
  const int adx = dx < 0 ? -dx : dx;
  if (dy < 0 && -dy > adx) {
    finish();
    return true;
  }
  return false;
}

void FrontlightPanelActivity::render(RenderLock&&) {
  renderer.clearScreen();

  const auto& metrics = UITheme::getInstance().getMetrics();
  const Layout layout = computeLayout();
  GUI.drawHeader(renderer, layout.header, tr(STR_FRONTLIGHT));

  const int textX = layout.brightnessRow.x + metrics.contentSidePadding;
  const int textYOffset = 8;
  const int valueRight = layout.brightnessRow.x + layout.brightnessRow.width - metrics.contentSidePadding;

  const auto drawFocus = [&](const Rect& row) {
    if (row.width <= 12 || row.height <= 8) return;
    renderer.drawRoundedRect(row.x + 6, row.y + 4, row.width - 12, row.height - 8, 2, 8, true);
  };
  const auto drawLabelValue = [&](const Rect& row, const char* label, const char* value) {
    renderer.drawText(UI_12_FONT_ID, textX, row.y + textYOffset, label);
    const int valueWidth = renderer.getTextWidth(UI_12_FONT_ID, value);
    renderer.drawText(UI_12_FONT_ID, valueRight - valueWidth, row.y + textYOffset, value);
  };

  if (focus == Focus::Brightness) drawFocus(layout.brightnessRow);
  if (layout.hasWarmth && focus == Focus::Warmth) drawFocus(layout.warmthRow);
  if (focus == Focus::Light) drawFocus(layout.lightRow);

  char percent[12];
  snprintf(percent, sizeof(percent), "%u%%", static_cast<unsigned>(Frontlight.brightness()));
  drawLabelValue(layout.brightnessRow, tr(STR_BRIGHTNESS), percent);
  SliderView::draw(renderer, layout.brightnessBar.x, layout.brightnessBar.y, layout.brightnessBar.width,
                   layout.brightnessBar.height, 1, 100, Frontlight.brightness());

  if (layout.hasWarmth) {
    snprintf(percent, sizeof(percent), "%u%%", static_cast<unsigned>(Frontlight.warmth()));
    drawLabelValue(layout.warmthRow, tr(STR_WARMTH), percent);
    SliderView::draw(renderer, layout.warmthBar.x, layout.warmthBar.y, layout.warmthBar.width, layout.warmthBar.height,
                     0, 100, Frontlight.warmth());
  }

  drawLabelValue(layout.lightRow, tr(STR_FRONTLIGHT), Frontlight.isOn() ? tr(STR_STATE_ON) : tr(STR_STATE_OFF));

  const auto labels = mappedInput.mapLabels(tr(STR_BACK), tr(STR_TOGGLE), "-", "+");
  GUI.drawButtonHints(renderer, labels.btn1, labels.btn2, labels.btn3, labels.btn4);

  renderer.displayBuffer();
}
