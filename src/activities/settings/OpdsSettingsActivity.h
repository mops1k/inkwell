#pragma once

#include "OpdsServerStore.h"
#include "activities/Activity.h"
#include "util/ButtonNavigator.h"

/**
 * Edit screen for a single OPDS server.
 * Shows Name, URL, Username, Password fields and a Delete option.
 * Used for both adding new servers and editing existing ones.
 */
class OpdsSettingsActivity final : public Activity {
 public:
  /**
   * @param serverIndex Index into OpdsServerStore, or -1 for a new server
   */
  explicit OpdsSettingsActivity(GfxRenderer& renderer, MappedInputManager& mappedInput, int serverIndex = -1)
      : Activity("OpdsSettings", renderer, mappedInput), serverIndex(serverIndex) {}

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
  int serverIndex;
  OpdsServer editServer;
  bool isNewServer = false;
  bool showSaveError = false;
  std::string popupMessage;

  int getMenuItemCount() const;
  void handleSelection();
  bool saveServer();
};
