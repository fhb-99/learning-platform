#pragma once

#include "Frame.h"

#include <cstddef>
#include <list>
#include <map>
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
    std::map<int, std::list<Frame>> channels_;
};
