#pragma once

// Hit-test math for screens using the shared list window. Kept dependency-free so host
// tests can exercise it without the renderer or a theme.
namespace ListLayout {

// The list pages are anchored at the selected item, matching the page window used by
// every theme: pageItems rows starting at (selectedIndex / pageItems) * pageItems.
// Returns -1 for a point outside the list, an unused row, or beyond itemCount.
inline int rowIndexAt(const int listX, const int listY, const int listWidth, const int listHeight, const int itemCount,
                      const int selectedIndex, const int rowHeight, const int x, const int y) {
  if (itemCount <= 0 || rowHeight <= 0) return -1;
  if (x < listX || x >= listX + listWidth || y < listY || y >= listY + listHeight) return -1;

  const int pageItems = listHeight / rowHeight;
  if (pageItems <= 0) return -1;

  const int pageStart = selectedIndex >= 0 ? (selectedIndex / pageItems) * pageItems : 0;
  const int row = (y - listY) / rowHeight;
  if (row < 0 || row >= pageItems) return -1;

  const int index = pageStart + row;
  return index < itemCount ? index : -1;
}

// First item index of the next (+1) or previous (-1) list page, or -1 when
// there is no such page. A negative selection starts at page 0, matching
// rowIndexAt().
inline int pageStartForDirection(const int currentIndex, const int totalItems, const int itemsPerPage,
                                 const int direction) {
  if (totalItems <= 0 || itemsPerPage <= 0 || direction == 0) return -1;
  const int pages = (totalItems + itemsPerPage - 1) / itemsPerPage;
  const int currentPage = currentIndex < 0 ? 0 : currentIndex / itemsPerPage;
  const int targetPage = currentPage + (direction > 0 ? 1 : -1);
  if (targetPage < 0 || targetPage >= pages) return -1;
  return targetPage * itemsPerPage;
}

}  // namespace ListLayout
