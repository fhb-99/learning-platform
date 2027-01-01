#include "FrameCache.h"
#include "VideoRecorder.h"

#include <iostream>
#include <limits>
#include <sstream>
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

void recordAndPrint(VideoRecorder& recorder, int location, const std::vector<Frame>& batch) {
    recorder.record(location, batch);

    // 请求位置和录像端实收位置分开输出，空批次也能核对路由。
    std::cout << "{\"location\":" << location << ",\"cache\":";
    printFrames(batch);
    std::cout << ",\"recorder_location\":" << recorder.location() << ",\"recorder\":";
    printFrames(recorder.received());
    std::cout << ",\"calls\":" << recorder.calls() << "}\n";
}

bool execute(const std::string& line, FrameCache& cache, VideoRecorder& recorder) {
    std::istringstream input(line);
    std::string action;
    input >> action;
    if (action == "push") {
        Frame frame{};
        if (!(input >> frame.location >> frame.id >> frame.timestamp >> frame.key) ||
            !(input >> std::ws).eof()) {
            return false;
        }
        cache.push(frame);
        return true;
    }

    int location = 1;
    const bool specified = !(input >> std::ws).eof();
    if (specified && (!(input >> location) || !(input >> std::ws).eof())) {
        return false;
    }
    // 必须经过相应的重载，否则无法用原有调用方式验证向后兼容。
    if (action == "read") {
        const auto batch = specified ? cache.getFrames(location) : cache.getFrames();
        recordAndPrint(recorder, location, batch);
    } else if (action == "clear") {
        if (specified) {
            cache.clear(location);
        } else {
            cache.clear();
        }
    } else {
        return false;
    }
    return true;
}
}  // namespace

int main() {
    std::string line;
    std::getline(std::cin, line);
    std::istringstream input(line);
    std::int64_t capacity;
    if (!(input >> capacity) || capacity <= 0 || !(input >> std::ws).eof() ||
        static_cast<std::uint64_t>(capacity) > std::numeric_limits<std::size_t>::max()) {
        std::cerr << "Expected a positive capacity\n";
        return 2;
    }

    FrameCache cache(static_cast<std::size_t>(capacity));
    VideoRecorder recorder;
    while (std::getline(std::cin, line)) {
        if (!execute(line, cache, recorder)) {
            std::cerr << "Expected push <location> <id> <timestamp_ms> <0|1>, "
                         "read [location] or clear [location]\n";
            return 2;
        }
    }
    return std::cin.eof() ? 0 : 2;
}
