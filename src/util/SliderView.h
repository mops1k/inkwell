#pragma once

class GfxRenderer;

// Shared drawing and hit math for the horizontal percentage sliders used by the
// generic slider picker and the frontlight quick panel.
namespace SliderView {
namespace Detail {
constexpr int kInset = 2;
constexpr int kKnobWidth = 4;
constexpr int kKnobOverhang = 4;
}  // namespace Detail

void draw(const GfxRenderer& renderer, int x, int y, int width, int height, int minValue, int maxValue, int value);

inline int valueAtX(const int x, const int width, const int minValue, const int maxValue, const int tapX) {
  if (maxValue <= minValue || width <= 2 * Detail::kInset) return minValue;

  const int innerWidth = width - 2 * Detail::kInset;
  int relative = tapX - (x + Detail::kInset);
  if (relative < 0) relative = 0;
  if (relative > innerWidth) relative = innerWidth;

  const int range = maxValue - minValue;
  return minValue + (relative * range + innerWidth / 2) / innerWidth;
}

}  // namespace SliderView
