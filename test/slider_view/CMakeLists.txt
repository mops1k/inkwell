add_executable(SliderViewTest SliderViewTest.cpp)
target_include_directories(SliderViewTest PRIVATE ${REPO_ROOT}/src)
target_link_libraries(SliderViewTest PRIVATE crosspoint_test_common GTest::gtest_main)
gtest_discover_tests(SliderViewTest)
