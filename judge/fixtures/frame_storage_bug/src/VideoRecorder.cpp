#include "VideoRecorder.h"

void VideoRecorder::record(int location, const std::vector<Frame>& batch) {
    ++calls_;
    location_ = location;
    received_ = batch;
}
