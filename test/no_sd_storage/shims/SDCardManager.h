#pragma once
#include <string>
#include <vector>

#include <BoardConfig.h>
#include <Print.h>
#include <SdFat.h>
#include <StorageFakeControl.h>

class SDCardManager {
 public:
  static SDCardManager& getInstance() {
    static SDCardManager instance;
    return instance;
  }

  bool begin() {
    ++storage_fake::beginCalls;
    return storage_fake::mountable.load();
  }
  bool ready() const { return storage_fake::mountable.load(); }

  std::vector<String> listFiles(const char*, int) {
    storage_fake::touch();
    return {String("book.epub")};
  }
  String readFile(const char*) {
    storage_fake::touch();
    return String("{}");
  }
  bool readFileToStream(const char*, Print&, size_t) {
    storage_fake::touch();
    return true;
  }
  size_t readFileToBuffer(const char*, char* buffer, size_t size, size_t) {
    storage_fake::touch();
    if (buffer && size) buffer[0] = '\0';
    return 0;
  }
  bool writeFile(const char*, const String&) {
    storage_fake::touch();
    return true;
  }
  bool ensureDirectoryExists(const char*) {
    storage_fake::touch();
    return true;
  }
  uint64_t sdTotalBytes() const { return 1024; }
  uint64_t sdUsedBytes() {
    storage_fake::touch();
    return 0;
  }

  FsFile open(const char*, oflag_t) {
    storage_fake::touch();
    return FsFile(true);
  }
  bool mkdir(const char*, bool) {
    storage_fake::touch();
    return true;
  }
  bool exists(const char*) {
    storage_fake::touch();
    return true;
  }
  bool remove(const char*) {
    storage_fake::touch();
    return true;
  }
  bool rename(const char*, const char*) {
    storage_fake::touch();
    return true;
  }
  bool rmdir(const char*) {
    storage_fake::touch();
    return true;
  }
  bool removeDir(const char*) {
    storage_fake::touch();
    return true;
  }
  bool openFileForRead(const char*, const char*, FsFile& file) {
    storage_fake::touch();
    file = FsFile(true);
    return true;
  }
  bool openFileForWrite(const char*, const char*, FsFile& file) {
    storage_fake::touch();
    file = FsFile(true);
    return true;
  }
};
