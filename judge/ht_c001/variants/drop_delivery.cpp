#include "VideoRecorder.h"

// 对照组保留正确的缓存。只改变录像端，使它漏收每批的第一帧。
void VideoRecorder::record(const std::vector<Frame>& batch) {
    ++calls_;
    received_.assign(batch.empty() ? batch.begin() : batch.begin() + 1, batch.end());
}
