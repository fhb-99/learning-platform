cmake_minimum_required(VERSION 3.16)
project(FrameStorageMulti LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

add_library(frame_cache src/FrameCache.cpp)
target_include_directories(frame_cache PUBLIC include)
add_library(recorder src/VideoRecorder.cpp)
target_include_directories(recorder PUBLIC include)
add_executable(frame_storage src/main.cpp)
target_link_libraries(frame_storage PRIVATE frame_cache recorder)

enable_testing()
add_executable(legacy_example tests/legacy_example.cpp)
target_link_libraries(legacy_example PRIVATE frame_cache)
add_test(NAME HT-F001-legacy COMMAND legacy_example)

add_executable(public_tests tests/public_tests.cpp)
target_link_libraries(public_tests PRIVATE frame_cache recorder)
add_test(NAME HT-F001-public COMMAND public_tests)
