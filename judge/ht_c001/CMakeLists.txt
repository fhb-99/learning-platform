cmake_minimum_required(VERSION 3.16)
project(HT_C001 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
set(CMAKE_RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/bin")
set(CMAKE_RUNTIME_OUTPUT_DIRECTORY_RELEASE "${CMAKE_BINARY_DIR}/bin")
file(WRITE "${CMAKE_BINARY_DIR}/toolchain.txt"
     "${CMAKE_CXX_COMPILER_ID} ${CMAKE_CXX_COMPILER_VERSION}, C++17, CMake ${CMAKE_VERSION}")

set(fixture "${CMAKE_CURRENT_SOURCE_DIR}/../fixtures/frame_storage")
include_directories("${fixture}/include")
add_library(driver OBJECT "${fixture}/src/main.cpp")
add_library(recorder OBJECT "${fixture}/src/VideoRecorder.cpp")
add_library(public_checks OBJECT "${fixture}/tests/public_tests.cpp")
add_library(starter OBJECT "${fixture}/src/FrameCache.cpp")
add_library(reference OBJECT reference/FrameCache.cpp)

# 学习起点、参考实现及反例均使用同一业务入口。
foreach(version IN ITEMS starter reference)
    add_executable(ht_c001_${version} $<TARGET_OBJECTS:driver>
                   $<TARGET_OBJECTS:${version}> $<TARGET_OBJECTS:recorder>)
    add_executable(public_${version} $<TARGET_OBJECTS:public_checks>
                   $<TARGET_OBJECTS:${version}> $<TARGET_OBJECTS:recorder>)
endforeach()

foreach(fault IN ITEMS early_evict sort_ids lose_key ignore_clear capacity_one)
    add_executable(ht_c001_${fault} $<TARGET_OBJECTS:driver>
                   variants/FrameCache.cpp $<TARGET_OBJECTS:recorder>)
    string(TOUPPER "${fault}" flag)
    target_compile_definitions(ht_c001_${fault} PRIVATE ${flag})
endforeach()

add_executable(ht_c001_drop_delivery $<TARGET_OBJECTS:driver>
               $<TARGET_OBJECTS:reference> variants/drop_delivery.cpp)
