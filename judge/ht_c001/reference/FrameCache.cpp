#include "FrameCache.h"

FrameCache::FrameCache(std::size_t capacity) : capacity_(capacity) {}

void FrameCache::push(const Frame& frame) {
    frames_.push_back(frame);
    if (frames_.size() > capacity_) {
        frames_.pop_front();
    }
}

std::vector<Frame> FrameCache::getFrames() const {
    return {frames_.begin(), frames_.end()};
}

void FrameCache::clear() {
    frames_.clear();
}
