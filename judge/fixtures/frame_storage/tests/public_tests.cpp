#include "FrameCache.h"
#include "VideoRecorder.h"

#include <algorithm>
#include <iostream>

namespace {
bool sameFrame(const Frame& a, const Frame& b) {
    return a.location == b.location && a.id == b.id &&
           a.timestamp == b.timestamp && a.key == b.key;
}

void show(const std::vector<Frame>& frames) {
    std::cerr << '[';
    for (const auto& frame : frames) {
        std::cerr << " (" << frame.location << ',' << frame.id << ','
                  << frame.timestamp << ',' << frame.key << ')';
    }
    std::cerr << " ]";
}

bool expect(const char* step, const std::vector<Frame>& actual,
            const std::vector<Frame>& expected) {
    if (std::equal(actual.begin(), actual.end(), expected.begin(), expected.end(), sameFrame)) {
        return true;
    }
    std::cerr << step << " expected ";
    show(expected);
    std::cerr << " got ";
    show(actual);
    std::cerr << '\n';
    return false;
}

bool orderAndCapacity() {
    FrameCache cache(3);
    const Frame a{1, 101, 1000, true}, b{1, 102, 1040, false};
    const Frame c{1, 103, 1080, false}, d{1, 104, 1120, false};
    for (const auto& frame : {a, b, c}) {
        cache.push(frame);
    }
    const bool full = expect("C1 full", cache.getFrames(), {a, b, c});
    cache.push(d);
    const bool next = expect("C1 overwrite", cache.getFrames(), {b, c, d});
    return full && next;
}

bool stableRead() {
    FrameCache cache(3);
    const bool empty = expect("C2 empty", cache.getFrames(), {});
    const Frame frame{-2, 17, 5000000000LL, true};
    cache.push(frame);
    const bool first = expect("C2 first", cache.getFrames(), {frame});
    const bool second = expect("C2 repeat", cache.getFrames(), {frame});
    return empty && first && second;
}

bool clearAndReuse() {
    FrameCache cache(3);
    cache.push({1, 104, 1120, false});
    cache.clear();
    cache.clear();
    const bool empty = expect("C3 cleared", cache.getFrames(), {});
    const Frame fresh{1, 105, 1160, true};
    cache.push(fresh);
    const bool reused = expect("C3 reuse", cache.getFrames(), {fresh});
    return empty && reused;
}

bool recordLatest() {
    FrameCache cache(1);
    VideoRecorder recorder;
    const Frame latest{1, 2, 1040, false};
    cache.push({1, 9, 1000, true});
    cache.push(latest);
    const auto batch = cache.getFrames();
    recorder.record(batch);
    const bool sent = expect("C4 cache", batch, {latest});
    const bool received = expect("C4 recorder", recorder.received(), {latest});
    return sent && received && recorder.calls() == 1;
}
}  // namespace

int main() {
    const bool results[]{orderAndCapacity(), stableRead(), clearAndReuse(), recordLatest()};
    bool passed = true;
    int number = 0;
    for (const bool result : results) {
        std::cout << 'C' << ++number << (result ? " PASS\n" : " FAIL\n");
        passed = passed && result;
    }
    return passed ? 0 : 1;
}
