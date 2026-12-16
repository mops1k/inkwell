#include <gtest/gtest.h>

#include "util/ListLayout.h"

TEST(ListLayout, RowMapIsAnchoredAtSelectedPage) {
  // 480x150 list at (0,100), 30px rows => 5 rows; selected 7 anchors the page at 5.
  EXPECT_EQ(ListLayout::rowIndexAt(0, 100, 480, 150, 10, 7, 30, 10, 100), 5);
  EXPECT_EQ(ListLayout::rowIndexAt(0, 100, 480, 150, 10, 7, 30, 10, 249), 9);
  EXPECT_EQ(ListLayout::rowIndexAt(0, 100, 480, 150, 10, 7, 30, 10, 250), -1);
}

TEST(ListLayout, EmptyRowsAndTrailingItemsReturnNoRow) {
  // 160px leaves 5 full rows plus a 10px gap that is not a row.
  EXPECT_EQ(ListLayout::rowIndexAt(0, 100, 480, 160, 20, 7, 30, 10, 250), -1);

  // Last page: items 10..12, selected 12 anchors the page at 10; rows 3+ are past itemCount.
  EXPECT_EQ(ListLayout::rowIndexAt(0, 100, 480, 150, 13, 12, 30, 10, 100), 10);
  EXPECT_EQ(ListLayout::rowIndexAt(0, 100, 480, 150, 13, 12, 30, 10, 160), 12);
  EXPECT_EQ(ListLayout::rowIndexAt(0, 100, 480, 150, 13, 12, 30, 10, 190), -1);
}

TEST(ListLayout, NegativeSelectionStartsAtFirstPage) {
  EXPECT_EQ(ListLayout::rowIndexAt(0, 100, 480, 90, 5, -1, 30, 10, 100), 0);
  EXPECT_EQ(ListLayout::rowIndexAt(0, 100, 480, 90, 5, -5, 30, 10, 130), 1);
}

TEST(ListLayout, OutOfBoundsAndInvalidArgumentsReturnNoRow) {
  EXPECT_EQ(ListLayout::rowIndexAt(0, 100, 480, 150, 10, 0, 30, -1, 100), -1);
  EXPECT_EQ(ListLayout::rowIndexAt(0, 100, 480, 150, 10, 0, 30, 480, 100), -1);
  EXPECT_EQ(ListLayout::rowIndexAt(0, 100, 480, 150, 10, 0, 30, 10, 99), -1);
  EXPECT_EQ(ListLayout::rowIndexAt(0, 100, 480, 150, 0, 0, 30, 10, 100), -1);
  EXPECT_EQ(ListLayout::rowIndexAt(0, 100, 480, 150, 10, 0, 0, 10, 100), -1);
  EXPECT_EQ(ListLayout::rowIndexAt(0, 100, 480, 20, 10, 0, 30, 10, 100), -1);
}

TEST(ListLayout, SwipePagingMovesToAdjacentPageOnly) {
  // 25 items, 5 per page => pages start at 0, 5, 10, 15, 20.
  EXPECT_EQ(ListLayout::pageStartForDirection(3, 25, 5, 1), 5);
  EXPECT_EQ(ListLayout::pageStartForDirection(7, 25, 5, 1), 10);
  EXPECT_EQ(ListLayout::pageStartForDirection(7, 25, 5, -1), 0);
  EXPECT_EQ(ListLayout::pageStartForDirection(12, 25, 5, -1), 5);
  EXPECT_EQ(ListLayout::pageStartForDirection(-1, 25, 5, 1), 5);
  EXPECT_EQ(ListLayout::pageStartForDirection(-1, 25, 5, -1), -1);
  EXPECT_EQ(ListLayout::pageStartForDirection(20, 25, 5, 1), -1);
  EXPECT_EQ(ListLayout::pageStartForDirection(0, 25, 5, -1), -1);
  // Single-page lists have no adjacent page; invalid inputs stay safe.
  EXPECT_EQ(ListLayout::pageStartForDirection(0, 3, 5, 1), -1);
  EXPECT_EQ(ListLayout::pageStartForDirection(0, 25, 0, 1), -1);
  EXPECT_EQ(ListLayout::pageStartForDirection(0, 0, 5, 1), -1);
}
