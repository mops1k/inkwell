#include <gtest/gtest.h>

#include "util/SliderView.h"

TEST(SliderView, ValueAtXClampsToEndpoints) {
  EXPECT_EQ(SliderView::valueAtX(100, 360, 0, 100, 0), 0);
  EXPECT_EQ(SliderView::valueAtX(100, 360, 0, 100, 100), 0);
  EXPECT_EQ(SliderView::valueAtX(100, 360, 0, 100, 459), 100);
  EXPECT_EQ(SliderView::valueAtX(100, 360, 0, 100, 9999), 100);
}

TEST(SliderView, ValueAtXUsesInnerTrackAndRoundsToNearest) {
  // The track starts two pixels inside the bar and is 356px wide.
  EXPECT_EQ(SliderView::valueAtX(100, 360, 0, 100, 280), 50);
  EXPECT_EQ(SliderView::valueAtX(100, 360, 0, 100, 281), 50);
  EXPECT_EQ(SliderView::valueAtX(100, 360, 0, 100, 282), 51);
}

TEST(SliderView, ValueAtXSupportsNonZeroMinimum) { EXPECT_EQ(SliderView::valueAtX(100, 360, 1, 10, 280), 6); }

TEST(SliderView, ValueAtXHandlesDegenerateRangesAndWidths) {
  EXPECT_EQ(SliderView::valueAtX(100, 360, 5, 5, 280), 5);
  EXPECT_EQ(SliderView::valueAtX(100, 4, 0, 100, 102), 0);
}
