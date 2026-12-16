#include "SliderView.h"

#include <GfxRenderer.h>

void SliderView::draw(const GfxRenderer& renderer, const int x, const int y, const int width, const int height,
                      const int minValue, const int maxValue, const int value) {
  renderer.drawRect(x, y, width, height);

  const int range = maxValue - minValue;
  int clamped = value;
  if (clamped < minValue) clamped = minValue;
  if (clamped > maxValue) clamped = maxValue;
  const int fillWidth =
      range > 0 && width > 2 * Detail::kInset ? (width - 2 * Detail::kInset) * (clamped - minValue) / range : 0;
  if (fillWidth > 0 && height > 2 * Detail::kInset) {
    renderer.fillRect(x + Detail::kInset, y + Detail::kInset, fillWidth, height - 2 * Detail::kInset);
  }

  const int knobX = x + Detail::kInset + fillWidth - Detail::kInset;
  renderer.fillRect(knobX, y - Detail::kKnobOverhang, Detail::kKnobWidth, height + 2 * Detail::kKnobOverhang, true);
}
