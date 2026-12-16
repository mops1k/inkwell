#include "LanguageSelectActivity.h"

#include <GfxRenderer.h>
#include <I18n.h>

#include <algorithm>
#include <iterator>

#include "I18nKeys.h"
#include "MappedInputManager.h"
#include "fontIds.h"
#include "util/ListLayout.h"

void LanguageSelectActivity::onEnter() {
  Activity::onEnter();

  // Set current selection based on current language
  const auto currentLang = static_cast<uint8_t>(I18N.getLanguage());
  const auto* begin = std::begin(SORTED_LANGUAGE_INDICES);
  const auto* end = std::end(SORTED_LANGUAGE_INDICES);
  const auto* it = std::find(begin, end, currentLang);
  selectedIndex = (it != end) ? std::distance(begin, it) : 0;

  requestUpdate();
}

void LanguageSelectActivity::onExit() { Activity::onExit(); }

void LanguageSelectActivity::loop() {
  if (mappedInput.wasPressed(MappedInputManager::Button::Back)) {
    onBack();
    return;
  }

  if (mappedInput.wasPressed(MappedInputManager::Button::Confirm)) {
    handleSelection();
    return;
  }

  // Handle navigation
  buttonNavigator.onNextList(selectedIndex, totalItems, [this] { requestUpdate(); });
  buttonNavigator.onPreviousList(selectedIndex, totalItems, [this] { requestUpdate(); });
}

void LanguageSelectActivity::handleSelection() {
  {
    RenderLock lock(*this);
    I18N.setLanguage(static_cast<Language>(SORTED_LANGUAGE_INDICES[selectedIndex]));
  }

  // Return to previous page
  onBack();
}

bool LanguageSelectActivity::onTouchTap(const int x, const int y) {
  if (!listGeometryValid_ || rowHeight_ <= 0) return false;
  const Rect rect{listX_, listY_, listWidth_, listHeight_};
  const int index = UITheme::listRowIndexAt(rect, static_cast<int>(totalItems), selectedIndex, rowHeight_, x, y);
  if (index < 0 || index >= static_cast<int>(totalItems)) return true;
  selectedIndex = index;
  handleSelection();
  return true;
}

bool LanguageSelectActivity::onTouchSwipe(const int xStart, const int yStart, const int xEnd, const int yEnd) {
  if (!listGeometryValid_ || rowHeight_ <= 0) return false;
  const int dx = xEnd - xStart;
  const int dy = yEnd - yStart;
  const int adx = dx < 0 ? -dx : dx;
  const int ady = dy < 0 ? -dy : dy;
  if (ady <= adx || dy == 0) return false;
  if (xStart < listX_ || xStart >= listX_ + listWidth_ || yStart < listY_ || yStart >= listY_ + listHeight_) {
    return false;
  }
  const int pageItems = listHeight_ / rowHeight_;
  if (pageItems <= 0) return false;
  const int target =
      ListLayout::pageStartForDirection(selectedIndex, static_cast<int>(totalItems), pageItems, dy < 0 ? 1 : -1);
  if (target >= 0) {
    selectedIndex = target;
    requestUpdate();
  }
  return true;
}

void LanguageSelectActivity::render(RenderLock&&) {
  renderer.clearScreen();

  auto metrics = UITheme::getInstance().getMetrics();
  const Rect contentRect = UITheme::getContentRect(renderer, true, false);

  GUI.drawHeader(renderer, Rect{contentRect.x, metrics.topPadding, contentRect.width, metrics.headerHeight},
                 tr(STR_LANGUAGE));

  // Current language marker
  const int contentTop = metrics.topPadding + metrics.headerHeight + metrics.verticalSpacing;
  const int contentHeight = contentRect.height - contentTop - metrics.verticalSpacing;
  const auto currentLang = static_cast<uint8_t>(I18N.getLanguage());
  const Rect listRect{contentRect.x, contentTop, contentRect.width, contentHeight};
  rowHeight_ = metrics.listRowHeight;
  listX_ = listRect.x;
  listY_ = listRect.y;
  listWidth_ = listRect.width;
  listHeight_ = listRect.height;
  listGeometryValid_ = rowHeight_ > 0 && listHeight_ >= rowHeight_;
  GUI.drawList(
      renderer, listRect, totalItems, selectedIndex,
      [this](int index) { return I18N.getLanguageName(static_cast<Language>(SORTED_LANGUAGE_INDICES[index])); },
      nullptr, nullptr,
      [this, currentLang](int index) { return SORTED_LANGUAGE_INDICES[index] == currentLang ? tr(STR_SELECTED) : ""; },
      true);

  // Button hints
  const auto labels = mappedInput.mapLabels(tr(STR_BACK), tr(STR_SELECT), tr(STR_DIR_UP), tr(STR_DIR_DOWN));
  GUI.drawButtonHints(renderer, labels.btn1, labels.btn2, labels.btn3, labels.btn4);

  renderer.displayBuffer();
}
