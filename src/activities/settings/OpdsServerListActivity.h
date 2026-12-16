#pragma once

#include "activities/Activity.h"
#include "util/ButtonNavigator.h"

/**
 * Activity showing the list of configured OPDS servers.
 * Allows adding new servers and editing/deleting existing ones.
 * When pickerMode is true, selecting a server navigates to the OPDS browser
 * instead of opening the editor (used from the home screen).
 */
class OpdsServerListActivity final : public Activity {
 public:
  explicit OpdsServerListActivity(GfxRenderer& renderer, MappedInputManager& mappedInput, bool pickerMode = false,
                                  std::string initialQuery = {})
      : Activity("OpdsServerList", renderer, mappedInput),
        pickerMode(pickerMode),
        initialQuery_(std::move(initialQuery)) {}

  void onEnter() override;
  void onExit() override;
  void loop() override;
  void render(RenderLock&&) override;
  bool onTouchTap(int x, int y) override;

 private:
  // Geometry captured from the last render, so a tap resolves against the
  // page window the theme actually drew.
  struct ListHitGeometry {
    int x = 0;
    int y = 0;
    int width = 0;
    int height = 0;
    int rowHeight = 0;
    int itemCount = 0;
    int selectedIndex = 0;
    bool valid = false;
  };
  ListHitGeometry listHitGeometry_;

  ButtonNavigator buttonNavigator;
  int selectedIndex = 0;
  bool pickerMode = false;
  std::string initialQuery_;

  int getItemCount() const;
  void handleSelection();
};
