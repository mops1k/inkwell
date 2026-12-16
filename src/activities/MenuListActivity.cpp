#include "MenuListActivity.h"

#include <I18n.h>

#include "MappedInputManager.h"
#include "components/UITheme.h"
#include "settings/SettingsSubmenuActivity.h"
#include "util/ListLayout.h"

void MenuListActivity::initMenuList() {
  const int count = static_cast<int>(menuItems.size());
  const auto pred = UITheme::makeSelectablePredicate(count, [this](int i) { return menuItems[i].getTitle(); });
  buttonNavigator.setSelectablePredicate(pred, count);
  if (count > 0 && !pred(selectedIndex)) {
    selectedIndex = buttonNavigator.nextIndex(selectedIndex);
  }
}

void MenuListActivity::onEnter() {
  Activity::onEnter();
  if (!submenusPrepared) {
    prepareSubmenus();
    SettingInfo::insertSubcategorySeparators(menuItems);
    submenusPrepared = true;
  }
  initMenuList();
  requestUpdate();
}

void MenuListActivity::handleNavigation() {
  const int count = static_cast<int>(menuItems.size());
  buttonNavigator.onNextList(selectedIndex, count, [this] { requestUpdate(); });
  buttonNavigator.onPreviousList(selectedIndex, count, [this] { requestUpdate(); });
}

void MenuListActivity::toggleCurrentItem() {
  if (selectedIndex < 0 || selectedIndex >= static_cast<int>(menuItems.size())) return;
  const auto& item = menuItems[selectedIndex];
  if (item.isSeparator) return;

  if (item.type == SettingType::ACTION) {
    if (item.action == SettingAction::Submenu) {
      openSubmenu(item);
      return;
    }
    onActionSelected(selectedIndex);
    return;
  }

  menuItems[selectedIndex].toggleValue();
  onSettingToggled(selectedIndex);
  requestUpdate();
}

std::string MenuListActivity::getItemValueString(int index) const { return menuItems[index].getDisplayValue(); }

void MenuListActivity::drawMenuList(const Rect& rect, const int rowHeightOverride) {
  const int count = static_cast<int>(menuItems.size());
  const int rowHeight = rowHeightOverride > 0 ? rowHeightOverride : UITheme::getInstance().getMetrics().listRowHeight;
  listHitGeometry_ = {};
  listHitGeometry_.x = rect.x;
  listHitGeometry_.y = rect.y;
  listHitGeometry_.width = rect.width;
  listHitGeometry_.height = rect.height;
  listHitGeometry_.rowHeight = rowHeight;
  listHitGeometry_.itemCount = count;
  listHitGeometry_.selectedIndex = selectedIndex;
  listHitGeometry_.valid = count > 0 && rowHeight > 0 && rect.height >= rowHeight;

  GUI.drawList(
      renderer, rect, count, selectedIndex, [this](int index) { return menuItems[index].getTitle(); }, nullptr, nullptr,
      [this](int index) { return getItemValueString(index); }, true, rowHeightOverride);
}

void MenuListActivity::prepareSubmenus() { SettingInfo::prepareSubmenus(menuItems, submenuData); }

void MenuListActivity::openSubmenu(const SettingInfo& submenuEntry) {
  auto it = std::find_if(submenuData.begin(), submenuData.end(),
                         [&submenuEntry](const SettingInfo::SubmenuData& d) { return d.id == submenuEntry.nameId; });
  if (it == submenuData.end()) return;

  startActivityForResult(
      std::make_unique<SettingsSubmenuActivity>(renderer, mappedInput, submenuEntry.nameId, it->items),
      [this](const ActivityResult&) { requestUpdate(); });
}

void MenuListActivity::loop() {
  if (mappedInput.wasPressed(MappedInputManager::Button::Back)) {
    onBackPressed();
    return;
  }
  if (mappedInput.wasPressed(MappedInputManager::Button::Confirm)) {
    toggleCurrentItem();
    return;
  }
  handleNavigation();
}

bool MenuListActivity::onTouchTap(const int x, const int y) {
  const auto& geometry = listHitGeometry_;
  if (!geometry.valid) return false;

  const Rect rect{geometry.x, geometry.y, geometry.width, geometry.height};
  const int index = UITheme::listRowIndexAt(rect, geometry.itemCount, geometry.selectedIndex, geometry.rowHeight, x, y);
  if (index < 0 || index >= static_cast<int>(menuItems.size())) return true;

  const auto& item = menuItems[index];
  if (item.isSeparator || UITheme::isSeparatorTitle(item.getTitle())) return true;

  selectedIndex = index;
  toggleCurrentItem();
  return true;
}

bool MenuListActivity::onTouchSwipe(const int xStart, const int yStart, const int xEnd, const int yEnd) {
  const auto& geometry = listHitGeometry_;
  if (!geometry.valid || geometry.itemCount <= 0 || geometry.rowHeight <= 0) return false;
  const int dx = xEnd - xStart;
  const int dy = yEnd - yStart;
  const int adx = dx < 0 ? -dx : dx;
  const int ady = dy < 0 ? -dy : dy;
  if (ady <= adx || dy == 0) return false;
  if (xStart < geometry.x || xStart >= geometry.x + geometry.width || yStart < geometry.y ||
      yStart >= geometry.y + geometry.height) {
    return false;
  }

  const int pageItems = geometry.height / geometry.rowHeight;
  if (pageItems <= 0) return false;
  const int pageStart =
      ListLayout::pageStartForDirection(selectedIndex, geometry.itemCount, pageItems, dy < 0 ? 1 : -1);
  if (pageStart < 0) return true;

  int target = pageStart;
  for (int i = pageStart; i < geometry.itemCount && i < pageStart + pageItems; ++i) {
    const auto& item = menuItems[i];
    if (!item.isSeparator && !UITheme::isSeparatorTitle(item.getTitle())) {
      target = i;
      break;
    }
  }
  selectedIndex = target;
  requestUpdate();
  return true;
}
