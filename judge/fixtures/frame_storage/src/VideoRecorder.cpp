#include "VideoRecorder.h"

void VideoRecorder::record(const std::vector<Frame>& batch) {
    ++calls_;
    received_ = batch;
}
