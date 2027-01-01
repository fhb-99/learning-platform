cmake_minimum_required(VERSION 3.16)
project(FrameStorage LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

add_library(frame_storage_lib src/FrameCache.cpp src/VideoRecorder.cpp)
target_include_directories(frame_storage_lib PUBLIC include)
add_executable(frame_storage src/main.cpp)
target_link_libraries(frame_storage PRIVATE frame_storage_lib)

enable_testing()
add_executable(public_tests tests/public_tests.cpp)
target_link_libraries(public_tests PRIVATE frame_storage_lib)
add_test(NAME HT-C001-public COMMAND public_tests)
