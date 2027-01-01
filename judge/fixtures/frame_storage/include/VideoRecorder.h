#pragma once

#include "Frame.h"

#include <cstddef>
#include <vector>

// 只记录消费端实际接收的最近一批帧元数据，不做媒体编码。
class VideoRecorder {
public:
    void record(const std::vector<Frame>& batch);
    const std::vector<Frame>& received() const { return received_; }
    std::size_t calls() const { return calls_; }

private:
    std::vector<Frame> received_;
    std::size_t calls_ = 0;
};
