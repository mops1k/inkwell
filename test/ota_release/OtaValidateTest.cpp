#include <gtest/gtest.h>

#include <string>

#include "network/OtaValidate.h"

// The identity check exists because PlatformIO/Arduino stamps app descriptors
// with the toolchain's own project name ("arduino-lib-builder"), never the
// release name. Comparing against the running firmware is the only check that
// can pass for real images, and a wrong answer here blocks every OTA install.

TEST(OtaValidate, ProjectMatchesSameName) {
  EXPECT_TRUE(ota_validate::imageProjectMatches("arduino-lib-builder", "arduino-lib-builder"));
}

TEST(OtaValidate, ProjectMatchesIgnoresCase) {
  EXPECT_TRUE(ota_validate::imageProjectMatches("Arduino-Lib-Builder", "arduino-lib-builder"));
}

TEST(OtaValidate, ProjectMismatchIsRejected) {
  EXPECT_FALSE(ota_validate::imageProjectMatches("arduino-lib-builder", "other-firmware"));
}

TEST(OtaValidate, ProjectEmptyValuesCarryNoInformation) {
  EXPECT_TRUE(ota_validate::imageProjectMatches("", "arduino-lib-builder"));
  EXPECT_TRUE(ota_validate::imageProjectMatches("arduino-lib-builder", ""));
  EXPECT_TRUE(ota_validate::imageProjectMatches("", ""));
  EXPECT_TRUE(ota_validate::imageProjectMatches(nullptr, "arduino-lib-builder"));
  EXPECT_TRUE(ota_validate::imageProjectMatches("arduino-lib-builder", nullptr));
}

// Resume rules: a dropped TLS session continues from the bytes already written,
// but no attempt may loop without progress and nothing may resume after a cancel
// or a failed flash write.

TEST(OtaValidate, ResumeAfterPartialProgress) {
  EXPECT_TRUE(ota_validate::shouldResumeInstall(false, true, 4'000'000, 4'981'776, 3'000'000, 1, 4));
}

TEST(OtaValidate, NoResumeWithoutProgress) {
  EXPECT_FALSE(ota_validate::shouldResumeInstall(false, true, 4'000'000, 4'981'776, 4'000'000, 2, 4));
}

TEST(OtaValidate, NoResumeAfterCancel) {
  EXPECT_FALSE(ota_validate::shouldResumeInstall(true, true, 1'000, 4'981'776, 0, 1, 4));
}

TEST(OtaValidate, NoResumeAfterWriteFailure) {
  EXPECT_FALSE(ota_validate::shouldResumeInstall(false, false, 1'000, 4'981'776, 0, 1, 4));
}

TEST(OtaValidate, NoResumeWhenImageComplete) {
  EXPECT_FALSE(ota_validate::shouldResumeInstall(false, true, 4'981'776, 4'981'776, 4'900'000, 1, 4));
}

TEST(OtaValidate, NoResumeWhenAttemptBudgetSpent) {
  EXPECT_FALSE(ota_validate::shouldResumeInstall(false, true, 1'000, 4'981'776, 0, 4, 4));
}

TEST(OtaValidate, ResumeIgnoresUnknownTotalSize) {
  // totalSize 0 means the release did not advertise a size: progress is the only
  // signal, so a growing offset still resumes.
  EXPECT_TRUE(ota_validate::shouldResumeInstall(false, true, 1'000, 0, 0, 1, 4));
}

// The release manifest labels the shared C3 image "X3"/"X4" and the S3 image
// "X4 Pro". Selection must use the exact token so a Pro device can never match
// the shared application and install the wrong MCU image.
TEST(OtaValidate, BoardTokenForX3) { EXPECT_STREQ(ota_validate::boardToken(true, false, false), "X3"); }

TEST(OtaValidate, BoardTokenForX4) { EXPECT_STREQ(ota_validate::boardToken(false, true, false), "X4"); }

TEST(OtaValidate, BoardTokenForX4Pro) { EXPECT_STREQ(ota_validate::boardToken(false, false, true), "X4 Pro"); }

TEST(OtaValidate, BoardTokenIsEmptyForUnknownBoard) { EXPECT_STREQ(ota_validate::boardToken(false, false, false), ""); }
