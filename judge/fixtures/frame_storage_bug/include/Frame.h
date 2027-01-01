#pragma once

#include <cstdint>

struct Frame {
    int location;
    int id;
    std::int64_t timestamp;  // 本通道的毫秒时间戳
    bool key;
};
