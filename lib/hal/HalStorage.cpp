#define HAL_STORAGE_IMPL
#include "HalStorage.h"

#include <Arduino.h>
#include <FS.h>  // need to be included before SdFat.h for compatibility with FS.h's File class
#include <HalClock.h>
#include <Logging.h>
#include <SDCardManager.h>
#include <SPI.h>
#include <SdFat.h>
#include <driver/gpio.h>

#include <cassert>
#include <ctime>
#include <new>

#include "HalSpiBus.h"

#define SDCard SDCardManager::getInstance()

HalStorage HalStorage::instance;

HalStorage::HalStorage() {}

namespace {

// A card that fails card init can still come up after a real power cycle: SDCardManager
// only re-asserts the rail HIGH and waits 10 ms, so a card that was already powered (left
// on through sleep, or warmed by an earlier failed probe) never sees a clean power-on
// reset. Retries 2..N cut the rail, hold it, switch it back on and only then let the
// manager probe. A healthy card mounts on the first attempt, so the retries cost nothing
// on the normal boot path.
constexpr uint32_t SD_POWER_CYCLE_HOLD_MS[] = {300, 300, 1000};
constexpr size_t SD_MOUNT_ATTEMPTS = 1 + sizeof(SD_POWER_CYCLE_HOLD_MS) / sizeof(SD_POWER_CYCLE_HOLD_MS[0]);

// Cycle the SD rail (GPIO13 on X3). Boards without a switchable rail just wait.
void powerCycleSdRail(uint32_t holdMs) {
  const auto& sd = BoardConfig::ACTIVE.sd;
  if (sd.powerEnable < 0) {
    delay(holdMs);
    return;
  }
  const uint8_t offLevel = sd.powerActiveHigh ? LOW : HIGH;
  const uint8_t onLevel = sd.powerActiveHigh ? HIGH : LOW;
  // The sleep path holds this pin, and the hold survives the wake reset: release it
  // before driving, or the write is a no-op (same reason as in SDCardManager::begin).
  gpio_hold_dis(static_cast<gpio_num_t>(sd.powerEnable));
  pinMode(sd.powerEnable, OUTPUT);
  digitalWrite(sd.powerEnable, offLevel);
  delay(holdMs);
  digitalWrite(sd.powerEnable, onLevel);
  delay(holdMs);
}

}  // namespace

// ---- SD init probe (diagnostics only) -----------------------------------------------
// Runs once, only when every mount attempt has already failed, so no working card ever
// sees it. It re-drives the card bring-up by hand and reports the command the card dies
// on: "the card is silent from the very first CMD0" and "the card answers the protocol
// but its volume will not mount" are completely different bugs, and the mount path
// collapses both into one useless `false`.
namespace {

enum SdProbeStage : uint8_t {
  SD_PROBE_PASSED = 0,  // whole sequence answered: the failure is in the volume mount
  SD_PROBE_CMD0 = 1,
  SD_PROBE_CMD8 = 2,
  SD_PROBE_ACMD41 = 3,
  SD_PROBE_CMD58 = 4,
};

SdProbeStage sdProbeResult = SD_PROBE_PASSED;
bool sdProbeRan = false;

// CRC7 over a command frame (poly 0x09, shifted out with the end bit).
uint8_t sdCrc7(const uint8_t* data, size_t n) {
  uint8_t crc = 0;
  for (size_t i = 0; i < n; i++) {
    uint8_t d = data[i];
    for (uint8_t bit = 0; bit < 8; bit++) {
      crc <<= 1;
      if ((d & 0x80) != (crc & 0x80)) crc ^= 0x09;
      d <<= 1;
    }
  }
  return static_cast<uint8_t>((crc << 1) | 1);
}

// Send one command frame and wait for its R1 (up to 8 bytes, the card may stall).
// Returns -1 when the card stays silent. CRCs here are real, unlike SdFat's placeholders:
// a card that validates them answers this probe and not the mount path.
int sdSendCommand(uint8_t index, uint32_t arg) {
  uint8_t frame[6];
  frame[0] = static_cast<uint8_t>(0x40 | index);
  frame[1] = static_cast<uint8_t>(arg >> 24);
  frame[2] = static_cast<uint8_t>(arg >> 16);
  frame[3] = static_cast<uint8_t>(arg >> 8);
  frame[4] = static_cast<uint8_t>(arg);
  frame[5] = sdCrc7(frame, 5);
  for (uint8_t i = 0; i < 6; i++) {
    SPI.transfer(frame[i]);
  }
  for (uint8_t i = 0; i < 8; i++) {
    const uint8_t r1 = SPI.transfer(0xFF);
    if ((r1 & 0x80) == 0) return r1;
  }
  return -1;
}

SdProbeStage probeSdInit() {
  const auto& board = BoardConfig::ACTIVE;
  const int8_t sclk = board.sd.sclk >= 0 ? board.sd.sclk : board.display.sclk;
  const int8_t mosi = board.sd.mosi >= 0 ? board.sd.mosi : board.display.mosi;
  if (board.sd.cs < 0 || board.sd.miso < 0 || sclk < 0 || mosi < 0) return SD_PROBE_CMD0;

  // Keep the panel off the shared bus for the whole exchange.
  if (board.display.cs >= 0) {
    pinMode(board.display.cs, OUTPUT);
    digitalWrite(board.display.cs, HIGH);
  }
  pinMode(board.sd.cs, OUTPUT);
  digitalWrite(board.sd.cs, HIGH);
  SPI.begin(sclk, board.sd.miso, mosi, board.sd.cs);
  SPI.beginTransaction(SPISettings(100000, MSBFIRST, SPI_MODE0));
  const auto finish = [&board] {
    digitalWrite(board.sd.cs, HIGH);
    SPI.endTransaction();
  };

  // At least 74 clocks with CS high, then the card must enter SPI mode on CMD0.
  for (uint8_t i = 0; i < 10; i++) {
    SPI.transfer(0xFF);
  }
  digitalWrite(board.sd.cs, LOW);
  if (sdSendCommand(0, 0) < 0) {
    finish();
    return SD_PROBE_CMD0;
  }

  // CMD8: ask for interface condition 0x1AA and look for the SD v2 echo in the tail.
  if (sdSendCommand(8, 0x1AA) < 0) {
    finish();
    return SD_PROBE_CMD8;
  }
  for (uint8_t i = 0; i < 4; i++) {
    SPI.transfer(0xFF);
  }

  // ACMD41 with HCS: the card leaves idle when it is done with its own start-up.
  bool ready = false;
  for (uint16_t attempt = 0; attempt < 200 && !ready; attempt++) {
    if (sdSendCommand(55, 0) < 0) {
      finish();
      return SD_PROBE_ACMD41;
    }
    const int r1 = sdSendCommand(41, 0x40000000);
    if (r1 < 0) {
      finish();
      return SD_PROBE_ACMD41;
    }
    ready = r1 == 0;
    if (!ready) delay(10);
  }
  if (!ready) {
    finish();
    return SD_PROBE_ACMD41;
  }

  if (sdSendCommand(58, 0) < 0) {  // OCR, including the CCS (capacity) bit
    finish();
    return SD_PROBE_CMD58;
  }
  for (uint8_t i = 0; i < 4; i++) {
    SPI.transfer(0xFF);
  }
  finish();
  return SD_PROBE_PASSED;
}

}  // namespace

// begin() and ready() are only called from setup, no need to acquire mutex for them

bool HalStorage::begin() {
  // Create the mutex here rather than in the constructor: HalStorage::instance
  // is a global, and its constructor runs before the FreeRTOS scheduler starts.
  // Calling xSemaphoreCreateMutex() that early corrupts the TLSF heap metadata.
  if (!storageMutex) {
    storageMutex = xSemaphoreCreateRecursiveMutex();
    assert(storageMutex != nullptr);
  }
  initialized = false;
  bool mounted = false;
#if FREEINK_DEVICE_X4PRO
  // X4 Pro uses the native SDMMC block-device backend (FREEINK_SD_SDMMC). It
  // owns the GPIO5 active-low enable, power-cycles it around each mount attempt,
  // and retries internally. The SPI pull-up/retry/probe paths below would touch
  // the SDMMC DAT0 line and switch SPI to the card-slot pins (41/40/42/45),
  // which can break the display's own bus, so leave mounting entirely to the SDK.
  {
    HalSpiBus::Lock spiLock;
    mounted = SDCard.begin();
  }
#else
  // Some cards answer only when the data line is not floating: the board has no external
  // pull-up on SD MISO, so a card that drives the line late leaves the MCU sampling noise.
  const auto& sdPins = BoardConfig::ACTIVE.sd;
  if (sdPins.miso >= 0) {
    pinMode(sdPins.miso, INPUT_PULLUP);
  }
  for (size_t attempt = 0; attempt < SD_MOUNT_ATTEMPTS && !mounted; attempt++) {
    if (attempt > 0) {
      // Give the card a full power-on reset before probing it again.
      LOG_DBG("SD", "mount retry %u after power cycle", static_cast<unsigned>(attempt));
      powerCycleSdRail(SD_POWER_CYCLE_HOLD_MS[attempt - 1]);
    }
    // SD init drives the shared bus, so it must be serialized against the
    // display too - the render task is already running by this point.
    HalSpiBus::Lock spiLock;
    mounted = SDCard.begin();
  }
  if (!mounted) {
    // Every mount attempt failed: probe the card by hand once so the error screen can
    // name the failing step instead of just "SD card error".
    {
      HalSpiBus::Lock spiLock;
      sdProbeResult = probeSdInit();
      sdProbeRan = true;
    }
    LOG_ERR("SD", "card did not initialize after %u attempt(s)", static_cast<unsigned>(SD_MOUNT_ATTEMPTS));
    return false;
  }
#endif
#if FREEINK_DEVICE_X4PRO
  if (!mounted) {
    LOG_ERR("SD", "SDMMC card did not initialize");
    return false;
  }
#endif
  FsDateTime::setCallback([](uint16_t* date, uint16_t* time) {
    if (!HalClock::isSynced()) {
      *date = FS_DATE(1980, 1, 1);
      *time = FS_TIME(0, 0, 0);
      return;
    }
    const time_t t = HalClock::now();
    const struct tm* tm = localtime(&t);
    if (!tm) {
      *date = FS_DATE(1980, 1, 1);
      *time = FS_TIME(0, 0, 0);
      return;
    }
    *date = FS_DATE(tm->tm_year + 1900, tm->tm_mon + 1, tm->tm_mday);
    *time = FS_TIME(tm->tm_hour, tm->tm_min, tm->tm_sec);
  });
  initialized = true;
  return true;
}

bool HalStorage::remount() {
  if (initialized) return true;
  return begin();
}

bool HalStorage::ready() const { return initialized; }

const char* HalStorage::sdProbeStage() const {
  if (!sdProbeRan) return "";
  switch (sdProbeResult) {
    case SD_PROBE_CMD0:
      return "CMD0";
    case SD_PROBE_CMD8:
      return "CMD8";
    case SD_PROBE_ACMD41:
      return "ACMD41";
    case SD_PROBE_CMD58:
      return "CMD58";
    case SD_PROBE_PASSED:
    default:
      return "mount";
  }
}

// For the rest of the methods, we acquire the mutex to ensure thread safety

class HalStorage::StorageLock {
 public:
  // Stream consumers may write another SD file, and replacing an already-open
  // HalFile closes its old handle inside the outer open operation. Both are
  // same-task re-entry; other tasks must still wait for the entire operation.
  StorageLock() { xSemaphoreTakeRecursive(HalStorage::getInstance().storageMutex, portMAX_DELAY); }
  ~StorageLock() { xSemaphoreGiveRecursive(HalStorage::getInstance().storageMutex); }

 private:
  // Declared first so it is acquired before storageMutex and released after it:
  // the bus stays locked for the whole SD operation, and the lock order is
  // always SPI-outer/storage-inner, matching display code (which takes only the
  // SPI lock). Do not reorder this below any other member.
  HalSpiBus::Lock spiLock;
};

void HalStorage::prepareForDeepSleep() {
  if (!storageMutex) return;
  StorageLock lock;
  SDCard.shutdown();
  initialized = SDCard.ready();
}

#define HAL_STORAGE_WRAPPED_CALL(method, ...) \
  HalStorage::StorageLock lock;               \
  return SDCard.method(__VA_ARGS__);

// Every public Storage operation checks `initialized` before taking the lock or
// touching the SDCardManager. An unmounted volume is a normal state (boot
// without a card), and SDCardManager::open/mkdir/exists/rename/openFileFor*
// dereference the unmounted FsVolume; returning the safe empty/false value here
// keeps that contract in one place instead of at every caller.
std::vector<String> HalStorage::listFiles(const char* path, int maxFiles) {
  if (!initialized) return {};
  HAL_STORAGE_WRAPPED_CALL(listFiles, path, maxFiles);
}

String HalStorage::readFile(const char* path) {
  if (!initialized) return {};
  HAL_STORAGE_WRAPPED_CALL(readFile, path);
}

bool HalStorage::readFileToStream(const char* path, Print& out, size_t chunkSize) {
  if (!initialized) return false;
  HAL_STORAGE_WRAPPED_CALL(readFileToStream, path, out, chunkSize);
}

size_t HalStorage::readFileToBuffer(const char* path, char* buffer, size_t bufferSize, size_t maxBytes) {
  if (!buffer || bufferSize == 0) return 0;
  if (!initialized) {
    buffer[0] = '\0';
    return 0;
  }
  HAL_STORAGE_WRAPPED_CALL(readFileToBuffer, path, buffer, bufferSize, maxBytes);
}

bool HalStorage::writeFile(const char* path, const String& content) {
  if (!initialized) return false;
  HAL_STORAGE_WRAPPED_CALL(writeFile, path, content);
}

bool HalStorage::ensureDirectoryExists(const char* path) {
  if (!initialized) return false;
  HAL_STORAGE_WRAPPED_CALL(ensureDirectoryExists, path);
}

uint64_t HalStorage::sdTotalBytes() const {
  if (!initialized) return 0;
  StorageLock lock;
  return SDCard.sdTotalBytes();
}

uint64_t HalStorage::sdUsedBytes() {
  if (!initialized) return 0;
  StorageLock lock;
  return SDCard.sdUsedBytes();
}

bool HalStorage::sdUsedBytes(uint64_t& usedBytes) {
  usedBytes = 0;
  if (!initialized) return false;
  StorageLock lock;
  return SDCard.sdUsedBytes(usedBytes);
}

uint64_t HalStorage::sdFreeBytes() {
  uint64_t total = sdTotalBytes();
  uint64_t used = 0;
  if (!sdUsedBytes(used) || total <= used) return 0;
  return total - used;
}

class HalFile::Impl {
 public:
  Impl(FsFile&& fsFile) : file(std::move(fsFile)) {}
  ~Impl() {
    if (!file.isOpen()) return;
    // SdFat's destructor closes open files and can perform real SPI I/O. Do
    // that while both locks are held, including when unique_ptr destroys an
    // old Impl during HalFile move assignment/reopen. SdFat close invalidates
    // its handle even if sync fails, so the member destructor does no I/O.
    HalStorage::StorageLock lock;
    file.close();
  }
  FsFile file;
};

HalFile::HalFile() = default;

HalFile::HalFile(std::unique_ptr<Impl> impl) : impl(std::move(impl)) {}

HalFile::~HalFile() = default;

HalFile::HalFile(HalFile&&) = default;

HalFile& HalFile::operator=(HalFile&&) = default;

HalFile HalStorage::open(const char* path, const oflag_t oflag) {
  if (!initialized) return HalFile();
  StorageLock lock;  // ensure thread safety for the duration of this function
  FsFile file = SDCard.open(path, oflag);
  if (!file) return HalFile();
  return HalFile(std::make_unique<HalFile::Impl>(std::move(file)));
}

bool HalStorage::mkdir(const char* path, const bool pFlag) {
  if (!initialized) return false;
  HAL_STORAGE_WRAPPED_CALL(mkdir, path, pFlag);
}

bool HalStorage::exists(const char* path) {
  if (!initialized) return false;
  HAL_STORAGE_WRAPPED_CALL(exists, path);
}

bool HalStorage::remove(const char* path) {
  if (!initialized) return false;
  HAL_STORAGE_WRAPPED_CALL(remove, path);
}
bool HalStorage::rename(const char* oldPath, const char* newPath) {
  if (!initialized) return false;
  HAL_STORAGE_WRAPPED_CALL(rename, oldPath, newPath);
}

bool HalStorage::recoverWrittenFile(const char* path) {
  if (!initialized) return false;
  HAL_STORAGE_WRAPPED_CALL(recoverWrittenFile, path);
}

bool HalStorage::replaceFile(const char* tmpPath, const char* path) {
  if (!initialized) return false;
  HAL_STORAGE_WRAPPED_CALL(replaceFile, tmpPath, path);
}

bool HalStorage::rmdir(const char* path) {
  if (!initialized) return false;
  HAL_STORAGE_WRAPPED_CALL(rmdir, path);
}

bool HalStorage::openFileForRead(const char* moduleName, const char* path, HalFile& file) {
  file = HalFile();
  if (!initialized) return false;
  StorageLock lock;  // ensure thread safety for the duration of this function
  FsFile fsFile;
  if (!SDCard.openFileForRead(moduleName, path, fsFile) || !fsFile) return false;
  file = HalFile(std::make_unique<HalFile::Impl>(std::move(fsFile)));
  return true;
}

bool HalStorage::openFileForRead(const char* moduleName, const std::string& path, HalFile& file) {
  return openFileForRead(moduleName, path.c_str(), file);
}

bool HalStorage::openFileForRead(const char* moduleName, const String& path, HalFile& file) {
  return openFileForRead(moduleName, path.c_str(), file);
}

bool HalStorage::openFileForWrite(const char* moduleName, const char* path, HalFile& file) {
  file = HalFile();
  if (!initialized) return false;
  StorageLock lock;  // ensure thread safety for the duration of this function
  FsFile fsFile;
  if (!SDCard.openFileForWrite(moduleName, path, fsFile) || !fsFile) return false;
  file = HalFile(std::make_unique<HalFile::Impl>(std::move(fsFile)));
  return true;
}

bool HalStorage::openFileForWrite(const char* moduleName, const std::string& path, HalFile& file) {
  return openFileForWrite(moduleName, path.c_str(), file);
}

bool HalStorage::openFileForWrite(const char* moduleName, const String& path, HalFile& file) {
  return openFileForWrite(moduleName, path.c_str(), file);
}

bool HalStorage::removeDir(const char* path) {
  if (!initialized) return false;
  HAL_STORAGE_WRAPPED_CALL(removeDir, path);
}

bool HalStorage::copyFile(const char* moduleName, const std::string& srcPath, const char* dstPath) {
  if (!initialized) return false;
  HalFile src, dst;
  if (!openFileForRead(moduleName, srcPath, src)) return false;
  if (!openFileForWrite(moduleName, dstPath, dst)) {
    src.close();
    return false;
  }
  constexpr size_t BUF_SIZE = 4096;
  auto* buf = new (std::nothrow) uint8_t[BUF_SIZE];
  if (!buf) {
    dst.close();
    src.close();
    return false;
  }
  bool ok = true;
  while (src.available()) {
    const auto bytesRead = src.read(buf, BUF_SIZE);
    if (bytesRead <= 0) break;
    if (dst.write(buf, bytesRead) != static_cast<size_t>(bytesRead)) {
      ok = false;
      break;
    }
  }
  delete[] buf;
  dst.close();
  src.close();
  return ok;
}

// HalFile implementation
// Allow doing file operations while ensuring thread safety via HalStorage's mutex.
// Please keep the list below in sync with the HalFile.h header

// A default/closed HalFile (e.g. Storage.open on an unmounted card) must be
// safe to query: callers routinely read size/available/isDirectory without a
// separate validity check, and a failed open must never assert the device.
#define HAL_FILE_WRAPPED_CALL(method, ...) \
  if (!impl) return {};                    \
  HalStorage::StorageLock lock;            \
  return impl->file.method(__VA_ARGS__);

void HalFile::flush() {
  if (!impl) return;
  HalStorage::StorageLock lock;
  impl->file.flush();
}
size_t HalFile::getName(char* name, size_t len) {
  if (!impl) return 0;
  HAL_FILE_WRAPPED_CALL(getName, name, len);
}
size_t HalFile::size() {
  if (!impl) return 0;
  return static_cast<size_t>(impl->file.size());
}
size_t HalFile::fileSize() {
  if (!impl) return 0;
  return static_cast<size_t>(impl->file.fileSize());
}
bool HalFile::seek(size_t pos) {
  if (!impl) return false;
  HAL_FILE_WRAPPED_CALL(seekSet, pos);
}
bool HalFile::seekCur(int64_t offset) {
  if (!impl) return false;
  HAL_FILE_WRAPPED_CALL(seekCur, offset);
}
bool HalFile::seekSet(size_t offset) {
  if (!impl) return false;
  HAL_FILE_WRAPPED_CALL(seekSet, offset);
}
int HalFile::available() const {
  if (!impl) return 0;
  HAL_FILE_WRAPPED_CALL(available, );
}
size_t HalFile::position() const {
  if (!impl) return 0;
  return static_cast<size_t>(impl->file.position());
}
int HalFile::read(void* buf, size_t count) {
  if (!impl) return 0;
  HAL_FILE_WRAPPED_CALL(read, buf, count);
}
int HalFile::read() {
  if (!impl) return -1;
  HAL_FILE_WRAPPED_CALL(read, );
}
size_t HalFile::write(const void* buf, size_t count) {
  if (!impl) return 0;
  HAL_FILE_WRAPPED_CALL(write, buf, count);
}
size_t HalFile::write(uint8_t b) {
  if (!impl) return 0;
  HAL_FILE_WRAPPED_CALL(write, b);
}
bool HalFile::rename(const char* newPath) {
  if (!impl) return false;
  HAL_FILE_WRAPPED_CALL(rename, newPath);
}
bool HalFile::getModifyDateTime(uint16_t* pdate, uint16_t* ptime) {
  if (!impl) return false;
  HAL_FILE_WRAPPED_CALL(getModifyDateTime, pdate, ptime);
}
bool HalFile::getCreateDateTime(uint16_t* pdate, uint16_t* ptime) {
  if (!impl) return false;
  HAL_FILE_WRAPPED_CALL(getCreateDateTime, pdate, ptime);
}
bool HalFile::isDirectory() const {
  if (!impl) return false;
  return impl->file.isDirectory();  // already thread-safe, no need to wrap
}
void HalFile::rewindDirectory() {
  if (!impl) return;
  HalStorage::StorageLock lock;
  impl->file.rewindDirectory();
}
bool HalFile::close() {
  if (!impl) return false;
  HAL_FILE_WRAPPED_CALL(close, );
}
uint64_t HalFile::size64() {
  if (!impl) return 0;
  return impl->file.size();
}
uint64_t HalFile::fileSize64() {
  if (!impl) return 0;
  return impl->file.fileSize();
}
bool HalFile::seek64(uint64_t pos) {
  if (!impl) return false;
  HAL_FILE_WRAPPED_CALL(seekSet, pos);
}
bool HalFile::seekSet64(uint64_t offset) {
  if (!impl) return false;
  HAL_FILE_WRAPPED_CALL(seekSet, offset);
}
uint64_t HalFile::position64() const {
  if (!impl) return 0;
  return impl->file.position();
}
HalFile HalFile::openNextFile() {
  if (!impl) return HalFile();
  HalStorage::StorageLock lock;
  return HalFile(std::make_unique<Impl>(impl->file.openNextFile()));
}
bool HalFile::isOpen() const { return impl != nullptr && impl->file.isOpen(); }  // already thread-safe, no need to wrap
HalFile::operator bool() const { return isOpen(); }
