#include "FrameCache.h"
#include "VideoRecorder.h"

#include <iostream>
#include <limits>
#include <string>

namespace {
void printFrames(const std::vector<Frame>& frames) {
    std::cout << '[';
    bool first = true;
    for (const auto& frame : frames) {
        if (!first) {
            std::cout << ',';
        }
        first = false;
        std::cout << '[' << frame.location << ',' << frame.id << ','
                  << frame.timestamp << ',' << frame.key << ']';
    }
    std::cout << ']';
}

void readAndRecord(const FrameCache& cache, VideoRecorder& recorder) {
    const auto batch = cache.getFrames();
    recorder.record(batch);

    // 分别观察发送前的快照和录像端的实际收取结果。
    std::cout << "{\"cache\":";
    printFrames(batch);
    std::cout << ",\"recorder\":";
    printFrames(recorder.received());
    std::cout << ",\"calls\":" << recorder.calls() << "}\n";
}
}  // namespace

int main() {
    std::int64_t capacity;
    if (!(std::cin >> capacity) || capacity <= 0 ||
        static_cast<std::uint64_t>(capacity) > std::numeric_limits<std::size_t>::max()) {
        std::cerr << "Expected a positive capacity\n";
        return 2;
    }

    FrameCache cache(static_cast<std::size_t>(capacity));
    VideoRecorder recorder;
    std::string action;
    while (std::cin >> action) {
        if (action == "push") {
            Frame frame{};
            if (!(std::cin >> frame.location >> frame.id >> frame.timestamp >> frame.key)) {
                std::cerr << "Expected push <location> <id> <timestamp_ms> <0|1>\n";
                return 2;
            }
            cache.push(frame);
        } else if (action == "read") {
            readAndRecord(cache, recorder);
        } else if (action == "clear") {
            cache.clear();
        } else {
            std::cerr << "Unknown command: " << action << '\n';
            return 2;
        }
    }
    return std::cin.eof() ? 0 : 2;
}
