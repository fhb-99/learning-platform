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

private:
    std::size_t capacity_;
    std::deque<Frame> frames_;
};
