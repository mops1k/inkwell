#pragma once

#include <strings.h>

#include <cstddef>
#include <cstring>

/**
 * Pure decisions of the OTA install path, kept out of OtaUpdater.cpp so the host
 * test suite can cover them without an ESP32.
 */
namespace ota_validate {

// A dropped TLS session is resumed, not restarted; four attempts cover a flaky
// Wi-Fi link without turning a broken asset into an endless download loop.
constexpr int kMaxInstallAttempts = 4;

/**
 * The image written to the update slot must belong to the same project as the
 * running firmware. PlatformIO/Arduino stamps every image with the toolchain's
 * project name ("arduino-lib-builder") and a git-hash version, never the release
 * name, so a hardcoded expected name can never match — the running firmware is
 * the only trustworthy reference. An empty value on either side carries no
 * information and is not treated as a mismatch.
 */
inline bool imageProjectMatches(const char* imageProject, const char* runningProject) {
  if (imageProject == nullptr || runningProject == nullptr) return true;
  if (imageProject[0] == '\0' || runningProject[0] == '\0') return true;
  return strcasecmp(imageProject, runningProject) == 0;
}

/**
 * Whether a failed install attempt may resume the transfer. Keep going while the
 * attempt actually added bytes; stop on cancellation, on a failed flash write,
 * once the image is complete, when the attempt budget is spent, and when an
 * attempt added nothing — the same offset twice would otherwise loop forever.
 */
inline bool shouldResumeInstall(bool cancelled, bool writeOk, size_t processed, size_t totalSize,
                                size_t offsetBeforeAttempt, int attempt, int maxAttempts) {
  if (cancelled || !writeOk) return false;
  if (totalSize != 0 && processed >= totalSize) return false;
  if (attempt >= maxAttempts) return false;
  if (processed <= offsetBeforeAttempt) return false;
  return true;
}

/**
 * Board token used by firmware-manifest.json applications[]. X4 Pro is a
 * separate ESP32-S3 image; it must never fall back to the shared X3/X4 image.
 * The hardware flags are mutually exclusive; check X4 Pro first so a device that
 * reports both still selects the S3 image rather than the C3 one.
 */
inline const char* boardToken(bool isX3, bool isX4, bool isX4Pro) {
  if (isX4Pro) return "X4 Pro";
  if (isX3) return "X3";
  if (isX4) return "X4";
  return "";
}

}  // namespace ota_validate
