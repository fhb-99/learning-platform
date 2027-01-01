#pragma once

#include "Frame.h"

#include <cstddef>
#include <deque>
#include <unordered_map>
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
    std::unordered_map<int, std::deque<Frame>> channels_;
};
