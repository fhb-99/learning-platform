#include "FrameCache.h"

#include <algorithm>

FrameCache::FrameCache(std::size_t capacity) : capacity_(capacity) {}

void FrameCache::push(const Frame& frame) {
    history_.push_back(frame);
    if (history_.size() > capacity_) {
        history_.pop_front();
    }
}

std::vector<Frame> FrameCache::getFrames(int location) const {
    std::vector<Frame> batch;
    for (const auto& frame : history_) {
        if (frame.location == location) {
            batch.push_back(frame);
        }
    }
    return batch;
}

void FrameCache::clear(int location) {
    const auto match = [location](const Frame& frame) { return frame.location == location; };
    history_.erase(std::remove_if(history_.begin(), history_.end(), match), history_.end());
}

std::vector<Frame> FrameCache::getFrames() const {
    return getFrames(1);
}

void FrameCache::clear() {
    clear(1);
}
