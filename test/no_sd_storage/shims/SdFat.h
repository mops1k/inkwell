#pragma once
#include <common/FsApiConstants.h>

#define FS_DATE(year, month, day) 0
#define FS_TIME(hour, minute, second) 0

class FsFile {
 public:
  FsFile() = default;
  explicit FsFile(bool open) : open_(open) {}
  FsFile(FsFile&& other) : open_(other.open_) { other.open_ = false; }
  FsFile& operator=(FsFile&& other) {
    if (this != &other) {
      open_ = other.open_;
      other.open_ = false;
    }
    return *this;
  }
  FsFile(const FsFile&) = delete;
  FsFile& operator=(const FsFile&) = delete;
  ~FsFile() = default;

  bool isOpen() const { return open_; }
  explicit operator bool() const { return open_; }
  bool close() {
    open_ = false;
    return true;
  }
  void flush() {}
  size_t getName(char*, size_t) { return 0; }
  size_t size() const { return 4; }
  size_t fileSize() const { return 4; }
  size_t position() const { return 0; }
  bool seekSet(uint64_t) { return true; }
  bool seekCur(int64_t) { return true; }
  int available() const { return 0; }
  int read(void*, size_t) { return 0; }
  int read() { return -1; }
  size_t write(const void*, size_t n) { return n; }
  size_t write(uint8_t) { return 1; }
  bool rename(const char*) { return true; }
  bool getModifyDateTime(uint16_t*, uint16_t*) { return true; }
  bool getCreateDateTime(uint16_t*, uint16_t*) { return true; }
  bool isDirectory() const { return false; }
  void rewindDirectory() {}
  FsFile openNextFile() { return FsFile(open_); }

 private:
  bool open_ = false;
};

struct FsDateTime {
  template <class T>
  static void setCallback(T) {}
};
