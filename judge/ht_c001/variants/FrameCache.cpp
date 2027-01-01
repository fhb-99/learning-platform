#include "FrameCache.h"

#include <algorithm>

// 每次构建只启用一种教学错误。此文件和参考实现均不进入学习者工程。
FrameCache::FrameCache(std::size_t capacity) : capacity_(capacity) {}

void FrameCache::push(const Frame& frame) {
#ifdef CAPACITY_ONE
    // 容量为 1 时误保留最早一帧。
    if (capacity_ == 1 && !frames_.empty()) {
        return;
    }
#endif
    frames_.push_back(frame);
#ifdef LOSE_KEY
    frames_.back().key = false;
#endif
#ifdef EARLY_EVICT
    if (frames_.size() >= capacity_) {
#else
    if (frames_.size() > capacity_) {
#endif
        frames_.pop_front();
    }
}

std::vector<Frame> FrameCache::getFrames() const {
    std::vector<Frame> result(frames_.begin(), frames_.end());
#ifdef SORT_IDS
    std::stable_sort(result.begin(), result.end(),
                     [](const Frame& a, const Frame& b) { return a.id < b.id; });
#endif
    return result;
}

void FrameCache::clear() {
#ifndef IGNORE_CLEAR
    frames_.clear();
#endif
}
