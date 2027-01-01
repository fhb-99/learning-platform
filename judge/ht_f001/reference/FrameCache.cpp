#include "FrameCache.h"

FrameCache::FrameCache(std::size_t capacity) : capacity_(capacity) {}

void FrameCache::push(const Frame& frame) {
    auto& queue = channels_[frame.location];
    queue.push_back(frame);
    if (queue.size() > capacity_) {
        queue.pop_front();
    }
}

std::vector<Frame> FrameCache::getFrames(int location) const {
    const auto channel = channels_.find(location);
    if (channel == channels_.end()) {
        return {};
    }
    const auto& queue = channel->second;
    return {queue.begin(), queue.end()};
}

void FrameCache::clear(int location) {
    channels_.erase(location);
}

std::vector<Frame> FrameCache::getFrames() const {
    return getFrames(1);
}

void FrameCache::clear() {
    clear(1);
}
