#pragma once
#include <I18n.h>

#include <vector>

#include "SettingInfo.h"
#include "activities/Activity.h"
#include "util/ButtonNavigator.h"

class SettingsActivity final : public Activity {
  ButtonNavigator buttonNavigator;

  int selectedCategoryIndex = 0;  // Currently selected category
  int selectedSettingIndex = 0;
  int settingsCount = 0;

  // Per-category settings derived from shared list + device-only actions
  std::vector<SettingInfo> displaySettings;
  std::vector<SettingInfo> readerSettings;
  std::vector<SettingInfo> controlsSettings;
  std::vector<SettingInfo> systemSettings;
  const std::vector<SettingInfo>* currentSettings = nullptr;

  static constexpr int categoryCount = 4;
  static const StrId categoryNames[categoryCount];

  std::vector<SettingInfo::SubmenuData> submenuData;
  bool needsHalfRefresh = false;

  // Last rendered hit geometry. Taps are resolved against the frame that is on screen,
  // so the page window cannot drift from the tap coordinates.
  struct TabHitCell {
    int x = 0;
    int y = 0;
    int width = 0;
    int height = 0;
  };
  std::vector<TabHitCell> tabHitCells_;

  struct ListHitGeometry {
    int x = 0;
    int y = 0;
    int width = 0;
    int height = 0;
    int rowHeight = 0;
    int itemCount = 0;
    int selectedIndex = 0;
  };
  ListHitGeometry listHitGeometry_;
  bool listGeometryValid = false;

  void enterCategory(int categoryIndex);
  void toggleCurrentSetting();
  bool openSettingSelector(const SettingInfo& setting);
  [[nodiscard]] bool isListItemSelectable(int settingIdx) const;

 public:
  explicit SettingsActivity(GfxRenderer& renderer, MappedInputManager& mappedInput)
      : Activity("Settings", renderer, mappedInput) {}
  void onEnter() override;
  void onExit() override;
  void loop() override;
  void render(RenderLock&&) override;
  bool onTouchTap(int x, int y) override;
  bool onTouchSwipe(int xStart, int yStart, int xEnd, int yEnd) override;
};
