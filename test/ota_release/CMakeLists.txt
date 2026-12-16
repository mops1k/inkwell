add_executable(ReleaseJsonParserTest
  ReleaseJsonParserTest.cpp
  ${REPO_ROOT}/lib/JsonParser/ReleaseJsonParser.cpp
  ${REPO_ROOT}/lib/JsonParser/StreamingJsonParser.cpp
)

target_include_directories(ReleaseJsonParserTest PRIVATE
  ${REPO_ROOT}/test/shims
  ${REPO_ROOT}/lib
  ${REPO_ROOT}/lib/JsonParser
)

target_link_libraries(ReleaseJsonParserTest PRIVATE
  crosspoint_test_common
  GTest::gtest_main
)

gtest_discover_tests(ReleaseJsonParserTest)

add_executable(FirmwareManifestParserTest
  FirmwareManifestParserTest.cpp
  ${REPO_ROOT}/lib/JsonParser/FirmwareManifestParser.cpp
  ${REPO_ROOT}/lib/JsonParser/StreamingJsonParser.cpp
)

target_include_directories(FirmwareManifestParserTest PRIVATE
  ${REPO_ROOT}/test/shims
  ${REPO_ROOT}/lib
  ${REPO_ROOT}/lib/JsonParser
)

target_link_libraries(FirmwareManifestParserTest PRIVATE
  crosspoint_test_common
  GTest::gtest_main
)

gtest_discover_tests(FirmwareManifestParserTest)

add_executable(OtaValidateTest
  OtaValidateTest.cpp
)

target_include_directories(OtaValidateTest PRIVATE
  ${REPO_ROOT}/test/shims
  ${REPO_ROOT}/src
)

target_link_libraries(OtaValidateTest PRIVATE
  crosspoint_test_common
  GTest::gtest_main
)

gtest_discover_tests(OtaValidateTest)

find_package(Python3 COMPONENTS Interpreter REQUIRED)
add_test(NAME GenerateManifestTest
  COMMAND ${Python3_EXECUTABLE} ${CMAKE_CURRENT_SOURCE_DIR}/GenerateManifestTest.py
          ${REPO_ROOT}/scripts/generate_manifest.py
)
