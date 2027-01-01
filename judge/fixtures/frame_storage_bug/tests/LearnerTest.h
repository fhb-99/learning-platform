#pragma once

#include "Frame.h"

#include <cstddef>
#include <initializer_list>

// 只读驱动提供操作与断言。每次 begin 都创建一个新缓存。
void begin(std::size_t capacity);
void push(const Frame& frame);
void expectIds(int location, std::initializer_list<int> expected);

// 只在 learner_tests.cpp 中实现此函数，由驱动调用。
void learnerTests();
