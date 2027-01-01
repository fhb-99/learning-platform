#pragma once

#include "Frame.h"

#include <cstddef>
#include <deque>
#include <vector>

class FrameCache {
public:
    explicit FrameCache(std::size_t capacity);
    void push(const Frame& frame);
    std::vector<Frame> getFrames() const;
    void clear();

    std::vector<Frame> getFrames(int location) const;
    void clear(int location);

private:
    std::size_t capacity_;
    std::deque<Frame> frames_;  // 旧版只有一路，内部结构可自行调整。
};
