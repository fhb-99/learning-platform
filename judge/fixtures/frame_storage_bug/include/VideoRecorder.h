#pragma once

#include "Frame.h"

#include <cstddef>
#include <vector>

// 记录最近一次消费的通道与完整批次，空批次也算一次调用。
class VideoRecorder {
public:
    void record(int location, const std::vector<Frame>& batch);
    int location() const { return location_; }
    const std::vector<Frame>& received() const { return received_; }
    std::size_t calls() const { return calls_; }

private:
    int location_ = 0;
    std::vector<Frame> received_;
    std::size_t calls_ = 0;
};
