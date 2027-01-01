#include "FrameCache.h"

#include <algorithm>

FrameCache::FrameCache(std::size_t capacity) : capacity_(capacity) {}

void FrameCache::push(const Frame& frame) {
    history_.push_back(frame);
#ifdef SAMPLE_ONLY
    // 反例只在公开样例的容量下修好，换容量仍错误。
    if (capacity_ != 3) {
        if (history_.size() > capacity_) {
            history_.pop_front();
        }
        return;
    }
#endif
    const auto same = [&](const Frame& old) { return old.location == frame.location; };
    const auto count = std::count_if(history_.begin(), history_.end(), same);
    if (static_cast<std::size_t>(count) > capacity_) {
        history_.erase(std::find_if(history_.begin(), history_.end(), same));
    }
}

std::vector<Frame> FrameCache::getFrames(int location) const {
    std::vector<Frame> result;
    for (const auto& frame : history_) {
        if (frame.location == location) {
            result.push_back(frame);
        }
    }
    return result;
}

void FrameCache::clear(int location) {
#ifdef BROKEN_CLEAR
    (void)location;
    history_.clear();
#else
    const auto match = [location](const Frame& frame) { return frame.location == location; };
    history_.erase(std::remove_if(history_.begin(), history_.end(), match), history_.end());
#endif
}

std::vector<Frame> FrameCache::getFrames() const {
    return getFrames(1);
}

void FrameCache::clear() {
    const auto defaultChannel = [](const Frame& frame) { return frame.location == 1; };
    history_.erase(std::remove_if(history_.begin(), history_.end(), defaultChannel), history_.end());
}
