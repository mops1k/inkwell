#pragma once

// Pure touch-gesture-to-action mapping. Kept independent of the renderer, settings and
// HAL so host tests can pin the behaviour ActivityManager's touch router implements.
namespace TouchGestureMapping {

enum class ReaderTapAction { None, PreviousPage, NextPage, Menu };
enum class ReaderSwipeAction { None, PreviousPage, NextPage };
enum class GlobalSwipeAction { None, Back, Home, ReaderMenu, FrontlightPanel };

// The page-turn setting is represented by its two effects to keep this header independent
// of CrossPointSettings: tapTurnsPages is true for TAP and INVERTED_TAP, inverted for
// INVERTED_TAP only. The centre-third menu works in every mode.
inline ReaderTapAction readerTap(const int x, const int width, const bool tapTurnsPages, const bool inverted) {
  if (width <= 0) return ReaderTapAction::None;
  if (x >= width / 3 && x < (width * 2) / 3) return ReaderTapAction::Menu;
  if (!tapTurnsPages) return ReaderTapAction::None;
  bool next = x >= (width * 2) / 3;
  if (inverted) next = !next;
  return next ? ReaderTapAction::NextPage : ReaderTapAction::PreviousPage;
}

inline ReaderSwipeAction readerSwipe(const int dx, const int dy, const bool swipeMode) {
  if (!swipeMode) return ReaderSwipeAction::None;
  const int adx = dx < 0 ? -dx : dx;
  const int ady = dy < 0 ? -dy : dy;
  // Same horizontal classification as the router: ties count as horizontal.
  if (adx < ady) return ReaderSwipeAction::None;
  if (dx < 0) return ReaderSwipeAction::NextPage;
  if (dx > 0) return ReaderSwipeAction::PreviousPage;
  return ReaderSwipeAction::None;
}

inline GlobalSwipeAction globalSwipe(const int xStart, const int yStart, const int xEnd, const int yEnd,
                                     const int width, const int height, const bool readerTouchZones,
                                     const bool frontlightPresent) {
  const int dx = xEnd - xStart;
  const int dy = yEnd - yStart;
  const int adx = dx < 0 ? -dx : dx;
  const int ady = dy < 0 ? -dy : dy;
  const bool horizontal = adx >= ady;
  const bool vertical = ady > adx;

  // Back: right-swipe starting in the left 25%. It deliberately wins over a reader's
  // page-back swipe in that edge; page swipes remain available elsewhere.
  if (horizontal && dx > 0 && xStart <= width / 4) return GlobalSwipeAction::Back;
  // Home: upward swipe starting in the bottom 14%.
  if (vertical && dy < 0 && yStart >= (height * 86) / 100) return GlobalSwipeAction::Home;
  // Down-swipe from the top edge: frontlight panel whenever the board has one, including
  // over the reader (upstream parity). A touch board without a frontlight keeps the F0
  // reader-menu gesture.
  if (vertical && dy > 0 && yStart <= (height * 14) / 100) {
    if (frontlightPresent) return GlobalSwipeAction::FrontlightPanel;
    if (readerTouchZones) return GlobalSwipeAction::ReaderMenu;
  }
  return GlobalSwipeAction::None;
}

}  // namespace TouchGestureMapping
