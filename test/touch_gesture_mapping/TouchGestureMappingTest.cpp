#include <gtest/gtest.h>

#include "util/ButtonHintHitTest.h"
#include "util/TouchGestureMapping.h"

using namespace TouchGestureMapping;

TEST(TouchGestureMapping, ReaderTapCenterIsMenuInEveryMode) {
  const bool values[] = {false, true};
  for (const bool tapTurnsPages : values) {
    for (const bool inverted : values) {
      EXPECT_EQ(readerTap(160, 480, tapTurnsPages, inverted), ReaderTapAction::Menu);
      EXPECT_EQ(readerTap(319, 480, tapTurnsPages, inverted), ReaderTapAction::Menu);
    }
  }
}

TEST(TouchGestureMapping, ReaderTapThirdsTurnPagesInTapMode) {
  EXPECT_EQ(readerTap(0, 480, true, false), ReaderTapAction::PreviousPage);
  EXPECT_EQ(readerTap(159, 480, true, false), ReaderTapAction::PreviousPage);
  EXPECT_EQ(readerTap(320, 480, true, false), ReaderTapAction::NextPage);
  EXPECT_EQ(readerTap(479, 480, true, false), ReaderTapAction::NextPage);
}

TEST(TouchGestureMapping, InvertedTapSwapsThirdsButKeepsMenu) {
  EXPECT_EQ(readerTap(0, 480, true, true), ReaderTapAction::NextPage);
  EXPECT_EQ(readerTap(320, 480, true, true), ReaderTapAction::PreviousPage);
  EXPECT_EQ(readerTap(160, 480, true, true), ReaderTapAction::Menu);
}

TEST(TouchGestureMapping, SwipeAndOffModesDoNotTurnOnTap) {
  EXPECT_EQ(readerTap(0, 480, false, false), ReaderTapAction::None);
  EXPECT_EQ(readerTap(479, 480, false, false), ReaderTapAction::None);
  EXPECT_EQ(readerTap(160, 480, false, false), ReaderTapAction::Menu);
}

TEST(TouchGestureMapping, ZeroWidthIsIgnored) { EXPECT_EQ(readerTap(0, 0, true, false), ReaderTapAction::None); }

TEST(TouchGestureMapping, ReaderSwipeOnlyInSwipeMode) {
  EXPECT_EQ(readerSwipe(-100, 0, false), ReaderSwipeAction::None);
  EXPECT_EQ(readerSwipe(100, 0, false), ReaderSwipeAction::None);
}

TEST(TouchGestureMapping, ReaderSwipeDirections) {
  EXPECT_EQ(readerSwipe(-100, 0, true), ReaderSwipeAction::NextPage);
  EXPECT_EQ(readerSwipe(100, 0, true), ReaderSwipeAction::PreviousPage);
  EXPECT_EQ(readerSwipe(0, 0, true), ReaderSwipeAction::None);
}

TEST(TouchGestureMapping, ReaderSwipeRequiresHorizontalGesture) {
  EXPECT_EQ(readerSwipe(0, -100, true), ReaderSwipeAction::None);
  EXPECT_EQ(readerSwipe(99, 100, true), ReaderSwipeAction::None);
  // Equal horizontal and vertical deltas classify as horizontal, matching the router.
  EXPECT_EQ(readerSwipe(100, 100, true), ReaderSwipeAction::PreviousPage);
  EXPECT_EQ(readerSwipe(-100, 100, true), ReaderSwipeAction::NextPage);
}

TEST(TouchGestureMapping, GlobalBackStartsInLeftQuarter) {
  EXPECT_EQ(globalSwipe(120, 400, 300, 400, 480, 800, true, true), GlobalSwipeAction::Back);
  EXPECT_EQ(globalSwipe(121, 400, 300, 400, 480, 800, true, true), GlobalSwipeAction::None);
}

TEST(TouchGestureMapping, HomeStartsInBottomBand) {
  EXPECT_EQ(globalSwipe(200, 688, 200, 500, 480, 800, true, true), GlobalSwipeAction::Home);
  EXPECT_EQ(globalSwipe(200, 687, 200, 500, 480, 800, true, true), GlobalSwipeAction::None);
}

TEST(TouchGestureMapping, TopSwipeOpensFrontlightOverReader) {
  EXPECT_EQ(globalSwipe(200, 0, 200, 200, 480, 800, true, true), GlobalSwipeAction::FrontlightPanel);
  EXPECT_EQ(globalSwipe(200, 112, 200, 300, 480, 800, true, true), GlobalSwipeAction::FrontlightPanel);
  EXPECT_EQ(globalSwipe(200, 113, 200, 300, 480, 800, true, true), GlobalSwipeAction::None);
}

TEST(TouchGestureMapping, TopSwipeWithoutFrontlightKeepsReaderMenu) {
  EXPECT_EQ(globalSwipe(200, 20, 200, 300, 480, 800, true, false), GlobalSwipeAction::ReaderMenu);
  EXPECT_EQ(globalSwipe(200, 20, 200, 300, 480, 800, false, false), GlobalSwipeAction::None);
}

TEST(TouchGestureMapping, DiagonalClassificationMatchesRouter) {
  // dx == dy counts as horizontal, so this is a global Back, not a top-edge swipe.
  EXPECT_EQ(globalSwipe(50, 0, 150, 100, 480, 800, true, true), GlobalSwipeAction::Back);
  // Same diagonal away from the left quarter does not trigger the top-edge action.
  EXPECT_EQ(globalSwipe(200, 0, 300, 100, 480, 800, true, true), GlobalSwipeAction::None);
}

TEST(ButtonHintHitTest, TapsInHintRegionsResolveToButtonActions) {
  auto& registry = button_hint::Registry::getInstance();
  registry.clearAll();
  registry.addBottom(10, 760, 100, 36, button_hint::Action::Back);
  registry.addBottom(120, 760, 100, 36, button_hint::Action::Confirm);
  registry.addBottom(230, 760, 80, 36, button_hint::Action::Home);
  registry.addSide(446, 345, 30, 80, button_hint::Action::Up);
  registry.addSide(446, 425, 30, 80, button_hint::Action::Down);

  EXPECT_EQ(registry.hit(10, 760), button_hint::Action::Back);
  EXPECT_EQ(registry.hit(109, 795), button_hint::Action::Back);
  EXPECT_EQ(registry.hit(121, 761), button_hint::Action::Confirm);
  EXPECT_EQ(registry.hit(250, 780), button_hint::Action::Home);
  EXPECT_EQ(registry.hit(450, 350), button_hint::Action::Up);
  EXPECT_EQ(registry.hit(450, 500), button_hint::Action::Down);
  EXPECT_EQ(registry.hit(5, 760), button_hint::Action::None);
  EXPECT_EQ(registry.hit(310, 780), button_hint::Action::None);

  registry.clearBottom();
  EXPECT_EQ(registry.hit(50, 780), button_hint::Action::None);
  EXPECT_EQ(registry.hit(450, 350), button_hint::Action::Up);
  registry.clearSide();
  EXPECT_EQ(registry.hit(450, 350), button_hint::Action::None);
}
