cmake_minimum_required(VERSION 3.20)
project(FrameStorageBug LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

add_library(frame_cache src/FrameCache.cpp)
target_include_directories(frame_cache PUBLIC include)
add_executable(frame_storage src/main.cpp src/VideoRecorder.cpp)
target_link_libraries(frame_storage PRIVATE frame_cache)

enable_testing()
add_executable(legacy_example tests/legacy_example.cpp)
target_link_libraries(legacy_example PRIVATE frame_cache)
add_test(NAME HT-B001-legacy COMMAND legacy_example)
add_executable(public_tests tests/public_tests.cpp)
target_link_libraries(public_tests PRIVATE frame_cache)
add_test(NAME HT-B001-public COMMAND public_tests)

# 补测只编译公开接口，驱动单独链接实际缓存。
configure_file(include/Frame.h test_api/Frame.h COPYONLY)
configure_file(tests/LearnerTest.h test_api/LearnerTest.h COPYONLY)
configure_file(tests/learner_tests.cpp test_api/learner_tests.cpp COPYONLY)
add_library(learner_case OBJECT "${CMAKE_CURRENT_BINARY_DIR}/test_api/learner_tests.cpp")
add_executable(learner_tests tests/learner_driver.cpp $<TARGET_OBJECTS:learner_case>)
target_link_libraries(learner_tests PRIVATE frame_cache)
add_test(NAME HT-B001-learner
         COMMAND "${CMAKE_COMMAND}" "-DPROGRAM=$<TARGET_FILE:learner_tests>"
                 -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/check_learner.cmake")
