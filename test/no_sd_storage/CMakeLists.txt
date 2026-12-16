find_package(Threads REQUIRED)

add_executable(NoSdStorageTest NoSdStorageTest.cpp
  ${REPO_ROOT}/lib/hal/HalStorage.cpp
  ${REPO_ROOT}/lib/hal/HalSpiBus.cpp)
target_include_directories(NoSdStorageTest PRIVATE
  ${CMAKE_CURRENT_SOURCE_DIR}/shims
  ${REPO_ROOT}/lib/hal)
target_link_libraries(NoSdStorageTest PRIVATE GTest::gtest_main Threads::Threads)
gtest_discover_tests(NoSdStorageTest)
