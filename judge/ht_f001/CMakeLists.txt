cmake_minimum_required(VERSION 3.16)
project(HT_F001 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
set(CMAKE_RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/bin")
set(CMAKE_RUNTIME_OUTPUT_DIRECTORY_RELEASE "${CMAKE_BINARY_DIR}/bin")
file(WRITE "${CMAKE_BINARY_DIR}/toolchain.txt"
     "${CMAKE_CXX_COMPILER_ID} ${CMAKE_CXX_COMPILER_VERSION}, C++17, CMake ${CMAKE_VERSION}")

set(fixture "${CMAKE_CURRENT_SOURCE_DIR}/../fixtures/frame_storage_multi")

# 每一对候选头文件和实现只编译在自己的目标中，调用方也要看到同一份类定义。
function(add_cache name headers source)
    add_library(cache_${name} STATIC "${source}")
    target_include_directories(cache_${name} PUBLIC "${headers}" "${fixture}/include")
endfunction()

function(add_programs name cache receiver)
    add_executable(ht_f001_${name} "${fixture}/src/main.cpp" "${receiver}")
    target_link_libraries(ht_f001_${name} PRIVATE cache_${cache})
    add_executable(legacy_${name} "${fixture}/tests/legacy_example.cpp")
    target_link_libraries(legacy_${name} PRIVATE cache_${cache})
endfunction()

set(recorder "${fixture}/src/VideoRecorder.cpp")
add_cache(starter "${fixture}/include" "${fixture}/src/FrameCache.cpp")
add_cache(reference reference reference/FrameCache.cpp)
foreach(name IN ITEMS starter reference)
    add_programs(${name} ${name} "${recorder}")
    add_executable(public_${name} "${fixture}/tests/public_tests.cpp" "${recorder}")
    target_link_libraries(public_${name} PRIVATE cache_${name})
endforeach()

foreach(fault IN ITEMS wrong_route shared_capacity clear_all legacy_read legacy_clear)
    add_cache(${fault} variants variants/FrameCache.cpp)
    string(TOUPPER "${fault}" flag)
    target_compile_definitions(cache_${fault} PRIVATE ${flag})
    add_programs(${fault} ${fault} "${recorder}")
endforeach()

foreach(fault IN ITEMS drop_delivery wrong_delivery)
    add_programs(${fault} reference variants/VideoRecorder.cpp)
    string(TOUPPER "${fault}" flag)
    target_compile_definitions(ht_f001_${fault} PRIVATE ${flag})
endforeach()
