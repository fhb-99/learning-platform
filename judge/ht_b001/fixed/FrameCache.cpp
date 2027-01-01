#include "FrameCache.h"

FrameCache::FrameCache(std::size_t capacity) : capacity_(capacity) {}

void FrameCache::push(const Frame& frame) {
    // 只检查本路长度，其他相机的历史不随本次写入改变。
    auto& history = channels_[frame.location];
    history.push_back(frame);
    if (history.size() > capacity_) {
        history.pop_front();
    }
}

std::vector<Frame> FrameCache::getFrames(int location) const {
    const auto it = channels_.find(location);
    if (it == channels_.end()) {
        return {};
    }
    return {it->second.begin(), it->second.end()};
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
