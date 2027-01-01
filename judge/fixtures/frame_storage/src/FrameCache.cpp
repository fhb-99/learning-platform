#include "FrameCache.h"

FrameCache::FrameCache(std::size_t capacity) : capacity_(capacity) {}

void FrameCache::push(const Frame& /*frame*/) {
    // TODO：按到达顺序写入，并限制保留的帧数。
}

std::vector<Frame> FrameCache::getFrames() const {
    // TODO：返回缓存快照，保留每帧的所有字段。
    return {};
}

void FrameCache::clear() {
    // TODO：清空后仍能按原容量继续接收。
}
