#include "FrameCache.h"

#include <algorithm>

// 对照组同用到达顺序表，每个目标只启用一种故障。
namespace {
int route(const Frame& frame) {
#ifdef WRONG_ROUTE
    if (frame.location < 0) {
        return 1;
    }
#endif
    return frame.location;
}
}  // namespace

FrameCache::FrameCache(std::size_t capacity) : capacity_(capacity) {}

void FrameCache::push(const Frame& frame) {
    history_.push_back(frame);
#ifdef SHARED_CAPACITY
    if (history_.size() > capacity_) {
        history_.pop_front();
    }
#else
    const auto same = [&](const Frame& old) { return route(old) == route(frame); };
    const auto count = std::count_if(history_.begin(), history_.end(), same);
    if (static_cast<std::size_t>(count) > capacity_) {
        history_.erase(std::find_if(history_.begin(), history_.end(), same));
    }
#endif
}

std::vector<Frame> FrameCache::getFrames(int location) const {
    std::vector<Frame> result;
    for (const auto& frame : history_) {
        if (route(frame) == location) {
            result.push_back(frame);
        }
    }
    return result;
}

void FrameCache::eraseChannel(int location) {
    const auto match = [location](const Frame& frame) { return route(frame) == location; };
    history_.erase(std::remove_if(history_.begin(), history_.end(), match), history_.end());
}

void FrameCache::clear(int location) {
#ifdef CLEAR_ALL
    (void)location;
    history_.clear();
#else
    eraseChannel(location);
#endif
}

std::vector<Frame> FrameCache::getFrames() const {
#ifdef LEGACY_READ
    return getFrames(-2);
#else
    return getFrames(1);
#endif
}

void FrameCache::clear() {
#ifdef LEGACY_CLEAR
    history_.clear();
#else
    eraseChannel(1);
#endif
}
