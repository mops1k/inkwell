#include "SliderPickerActivity.h"

#include <GfxRenderer.h>
#include <I18n.h>

#include <cstdio>

#include "MappedInputManager.h"
#include "activities/ActivityResult.h"
#include "components/UITheme.h"
#include "fontIds.h"
#include "util/SliderView.h"

namespace {
constexpr int kSmallStep = 1;
constexpr int kLargeStep = 10;
constexpr int kBarWidth = 360;
constexpr int kBarHeight = 16;
constexpr int kBarTopOffset = 140;

Rect sliderBarRect(const GfxRenderer& renderer, const bool overlayPanel) {
  const Rect contentRect = UITheme::getContentRect(renderer, true, false);
  const int barX = contentRect.x + (contentRect.width - kBarWidth) / 2;
  const int barY = (overlayPanel ? renderer.getScreenHeight() / 4 : 0) + kBarTopOffset;
  return Rect{barX, barY, kBarWidth, kBarHeight};
}
}  // namespace

void SliderPickerActivity::onEnter() {
  Activity::onEnter();
  requestUpdate();
}

void SliderPickerActivity::onExit() { Activity::onExit(); }

void SliderPickerActivity::adjustValue(const int delta) {
  if (cfg.firstNumericValue > cfg.minValue) {
    if (value == cfg.minValue && delta > 0) {
      value = cfg.firstNumericValue;
      requestUpdate();
      return;
    }
    if (value == cfg.firstNumericValue && delta < 0) {
      value = cfg.minValue;
      requestUpdate();
      return;
    }
  }
  value += delta;
  if (value < cfg.minValue) value = cfg.minValue;
  if (value > cfg.maxValue) value = cfg.maxValue;
  requestUpdate();
}

bool SliderPickerActivity::onTouchTap(const int x, const int y) {
  if (overlayPanel && y < renderer.getScreenHeight() / 4) {
    ActivityResult result;
    result.isCancelled = true;
    setResult(std::move(result));
    finish();
    return true;
  }
  const Rect bar = sliderBarRect(renderer, overlayPanel);
  constexpr int kTouchMarginX = 20;
  constexpr int kTouchMarginY = 24;
  if (x < bar.x - kTouchMarginX || x >= bar.x + bar.width + kTouchMarginX || y < bar.y - kTouchMarginY ||
      y >= bar.y + bar.height + kTouchMarginY) {
    // Outside the slider: leave the tap to the generic Confirm fallback.
    return false;
  }
  value = SliderView::valueAtX(bar.x, bar.width, cfg.minValue, cfg.maxValue, x);
  requestUpdate();
  return true;
}

void SliderPickerActivity::loop() {
  ButtonEventManager::ButtonEvent ev;
  while (buttonEvents.consumeEvent(ev)) {
    if (ev.button == MappedInputManager::Button::Back && ev.type == ButtonEventManager::PressType::Short) {
      ActivityResult result;
      result.isCancelled = true;
      setResult(std::move(result));
      finish();
      return;
    }

    if (ev.button == MappedInputManager::Button::Confirm && ev.type == ButtonEventManager::PressType::Short) {
      setResult(PercentResult{value});
      finish();
      return;
    }

    if (ev.button == MappedInputManager::Button::Left && ev.type == ButtonEventManager::PressType::Short) {
      adjustValue(-kSmallStep);
      return;
    }

    if (ev.button == MappedInputManager::Button::Right && ev.type == ButtonEventManager::PressType::Short) {
      adjustValue(kSmallStep);
      return;
    }

    // The side buttons are represented twice by ButtonEventManager (Up/PageBack and
    // Down/PageForward). Handle only Up/Down so one physical tap applies one large step.
    if (ev.button == MappedInputManager::Button::Up && ev.type == ButtonEventManager::PressType::Short) {
      adjustValue(kLargeStep);
      return;
    }
    if (ev.button == MappedInputManager::Button::Down && ev.type == ButtonEventManager::PressType::Short) {
      adjustValue(-kLargeStep);
      return;
    }
  }

  buttonNavigator.onContinuous({MappedInputManager::Button::Up}, [this] { adjustValue(kLargeStep); });
  buttonNavigator.onContinuous({MappedInputManager::Button::Down}, [this] { adjustValue(-kLargeStep); });
}

void SliderPickerActivity::render(RenderLock&&) {
  const int panelTop = overlayPanel ? renderer.getScreenHeight() / 4 : 0;
  if (overlayPanel) {
    renderer.syncWriteBufferFromDisplayed();
    renderer.fillRoundedRect(0, panelTop, renderer.getScreenWidth(), renderer.getScreenHeight() - panelTop, 12, true,
                             true, false, false, Color::White);
    renderer.drawRoundedRect(0, panelTop, renderer.getScreenWidth(), renderer.getScreenHeight() - panelTop, 2, 12, true,
                             true, false, false, true);
  } else {
    renderer.clearScreen();
  }

  const int localTop = panelTop;
  renderer.drawCenteredText(UI_12_FONT_ID, localTop + 15, I18N.get(cfg.titleId), true, EpdFontFamily::BOLD);

  std::string valueText;
  if (!cfg.zeroLabel.empty() && value == cfg.minValue) {
    valueText = cfg.zeroLabel;
  } else {
    valueText = std::to_string(value) + cfg.suffix;
  }
  renderer.drawCenteredText(UI_12_FONT_ID, localTop + 90, valueText.c_str(), true, EpdFontFamily::BOLD);

  const Rect bar = sliderBarRect(renderer, overlayPanel);

  SliderView::draw(renderer, bar.x, bar.y, bar.width, bar.height, cfg.minValue, cfg.maxValue, value);

  if (cfg.showButtonStepHints) {
    char hint[64];
    snprintf(hint, sizeof(hint), "%s: %d%%", tr(STR_STEP_HINT_FRONT), kSmallStep);
    renderer.drawCenteredText(SMALL_FONT_ID, bar.y + 30, hint, true);
    snprintf(hint, sizeof(hint), "%s: %d%%", tr(STR_STEP_HINT_SIDE), kLargeStep);
    renderer.drawCenteredText(SMALL_FONT_ID, bar.y + 52, hint, true);
  } else {
    renderer.drawCenteredText(SMALL_FONT_ID, bar.y + 30, I18N.get(cfg.hintId), true);
  }

  const auto labels = mappedInput.mapLabels(tr(STR_BACK), tr(STR_SELECT), "-", "+");
  GUI.drawButtonHints(renderer, labels.btn1, labels.btn2, labels.btn3, labels.btn4);

  if (overlayPanel) {
    renderer.displayWindow(0, panelTop, renderer.getScreenWidth(), renderer.getScreenHeight() - panelTop);
  } else {
    renderer.displayBuffer();
  }
}
