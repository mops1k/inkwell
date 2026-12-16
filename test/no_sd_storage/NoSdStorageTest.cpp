#include <HalStorage.h>
#include <StorageFakeControl.h>
#include <gtest/gtest.h>

#include <array>

namespace {

// Every public Storage entry point must be a safe no-op while the card is
// absent: no volume access, no invalid handle operations, no assert.
void expectAllOperationsSafeAndOffVolume() {
  EXPECT_TRUE(Storage.listFiles().empty());
  EXPECT_TRUE(Storage.readFile("/book.epub").empty());
  struct NullPrint : Print {
    size_t write(uint8_t) override { return 1; }
  } sink;
  EXPECT_FALSE(Storage.readFileToStream("/book.epub", sink));
  std::array<char, 8> buffer = {'x'};
  EXPECT_EQ(Storage.readFileToBuffer("/book.epub", buffer.data(), buffer.size()), 0u);
  EXPECT_EQ(buffer[0], '\0');
  EXPECT_EQ(Storage.readFileToBuffer("/book.epub", nullptr, 0), 0u);
  EXPECT_FALSE(Storage.writeFile("/book.epub", String("data")));
  EXPECT_FALSE(Storage.ensureDirectoryExists("/.crosspoint"));
  EXPECT_FALSE(Storage.mkdir("/.crosspoint"));
  EXPECT_FALSE(Storage.exists("/.crosspoint"));
  EXPECT_FALSE(Storage.remove("/tmp"));
  EXPECT_FALSE(Storage.rename("/a", "/b"));
  EXPECT_FALSE(Storage.rmdir("/tmp"));
  EXPECT_FALSE(Storage.removeDir("/tmp"));
  EXPECT_FALSE(Storage.copyFile("TEST", "/a", "/b"));
  EXPECT_EQ(Storage.sdTotalBytes(), 0u);
  EXPECT_EQ(Storage.sdUsedBytes(), 0u);
  EXPECT_EQ(Storage.sdFreeBytes(), 0u);

  HalFile opened = Storage.open("/book.epub");
  EXPECT_FALSE(opened);
  EXPECT_FALSE(opened.isOpen());
  EXPECT_FALSE(opened.isDirectory());
  EXPECT_EQ(opened.size(), 0u);
  EXPECT_EQ(opened.fileSize(), 0u);
  EXPECT_EQ(opened.available(), 0);
  EXPECT_EQ(opened.position(), 0u);
  EXPECT_EQ(opened.read(), -1);
  char byte = 0;
  EXPECT_EQ(opened.read(&byte, 1), 0);
  EXPECT_EQ(opened.write(&byte, 1), 0u);
  EXPECT_FALSE(opened.seek(0));
  EXPECT_FALSE(opened.close());
  opened.flush();
  EXPECT_FALSE(opened.openNextFile());

  HalFile file;
  EXPECT_FALSE(Storage.openFileForRead("TEST", "/book.epub", file));
  EXPECT_FALSE(file);
  EXPECT_FALSE(Storage.openFileForWrite("TEST", "/out.bin", file));
  EXPECT_FALSE(file);
}

TEST(NoSdStorage, UnmountedVolumeIsSafeThenRemountPicksUpTheCard) {
  storage_fake::reset(/*canMount=*/false);

  // Before begin(): storageMutex has not even been created yet.
  EXPECT_FALSE(Storage.ready());
  expectAllOperationsSafeAndOffVolume();
  EXPECT_EQ(storage_fake::volCalls.load(), 0u);
  EXPECT_EQ(storage_fake::beginCalls.load(), 0u);

  // A failed mount leaves the same safe contract in place.
  EXPECT_FALSE(Storage.begin());
  EXPECT_FALSE(Storage.ready());
  const unsigned callsAfterFailedBoot = storage_fake::beginCalls.load();
  EXPECT_GE(callsAfterFailedBoot, 1u);  // X3 retries the card probe on boot
  expectAllOperationsSafeAndOffVolume();
  EXPECT_EQ(storage_fake::volCalls.load(), 0u);

  // Card inserted later: an explicit remount brings the volume up.
  storage_fake::mountable = true;
  EXPECT_TRUE(Storage.remount());
  EXPECT_TRUE(Storage.ready());
  EXPECT_EQ(storage_fake::beginCalls.load(), callsAfterFailedBoot + 1u);

  // remount() on a live volume is a no-op.
  EXPECT_TRUE(Storage.remount());
  EXPECT_EQ(storage_fake::beginCalls.load(), callsAfterFailedBoot + 1u);

  EXPECT_TRUE(Storage.exists("/book.epub"));
  EXPECT_TRUE(Storage.mkdir("/.crosspoint"));
  HalFile file = Storage.open("/book.epub");
  EXPECT_TRUE(file);
  EXPECT_TRUE(file.isOpen());
  file.close();
  EXPECT_GT(storage_fake::volCalls.load(), 0u);
}

}  // namespace
