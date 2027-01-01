#include "VideoRecorder.h"

// 仅更换消费者，保留参考缓存、入口、帧字段与调用计数。
void VideoRecorder::record(int location, const std::vector<Frame>& batch) {
    ++calls_;
    location_ = location;
    received_ = batch;
#ifdef DROP_DELIVERY
    if (!received_.empty()) {
        received_.erase(received_.begin());
    }
#elif defined(WRONG_DELIVERY)
    location_ = 1;
#endif
}
