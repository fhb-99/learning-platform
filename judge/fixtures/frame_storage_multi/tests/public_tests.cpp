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

bool routing() {
    FrameCache cache(3);
    const Frame a{-2, 7, 5000000000LL, true}, b{2, 7, 1040, false};
    const Frame c{-2, 3, 5000000040LL, false};
    for (const auto& frame : {a, b, c}) {
        cache.push(frame);
    }
    const bool left = expect("F1 -2", cache.getFrames(-2), {a, c});
    const bool right = expect("F1 2", cache.getFrames(2), {b});
    return left && right;
}

bool separateLimits() {
    FrameCache cache(1);
    const Frame other{-2, 201, 2000, true}, latest{1, 102, 1040, false};
    cache.push({1, 101, 1000, true});
    cache.push(other);
    cache.push(latest);
    const bool replaced = expect("F2 1", cache.getFrames(1), {latest});
    const bool retained = expect("F2 -2", cache.getFrames(-2), {other});
    return replaced && retained;
}

bool clearOne() {
    FrameCache cache(3);
    const Frame a{1, 101, 1000, true}, b{-2, 201, 2000, false};
    cache.push(a);
    cache.push(b);
    cache.clear(99);
    bool ok = expect("F3 unknown", cache.getFrames(99), {});
    ok &= expect("F3 retained", cache.getFrames(-2), {b});
    cache.clear(-2);
    ok &= expect("F3 cleared", cache.getFrames(-2), {});
    ok &= expect("F3 sibling", cache.getFrames(1), {a});
    return ok;
}

bool defaultChannel() {
    FrameCache cache(3);
    const Frame a{1, 101, 1000, true}, b{-2, 201, 2000, false};
    cache.push(a);
    cache.push(b);
    bool ok = expect("F4 read", cache.getFrames(), {a});
    ok &= expect("F4 read 1", cache.getFrames(1), {a});
    cache.clear();
    ok &= expect("F4 cleared", cache.getFrames(1), {});
    ok &= expect("F4 sibling", cache.getFrames(-2), {b});
    return ok;
}

bool recording() {
    FrameCache cache(3);
    VideoRecorder recorder;
    std::size_t calls = 0;
    auto check = [&](int location, const std::vector<Frame>& expected) {
        const auto batch = cache.getFrames(location);
        recorder.record(location, batch);
        ++calls;
        const bool sent = expect("F5 cache", batch, expected);
        const bool received = expect("F5 recorder", recorder.received(), expected);
        if (!sent || !received || recorder.location() != location || recorder.calls() != calls) {
            std::cerr << "F5 expected location " << location << " call " << calls
                      << " got " << recorder.location() << " call " << recorder.calls() << '\n';
            return false;
        }
        return true;
    };

    const Frame a{1, 101, 1000, true}, b{1, 102, 1040, false};
    const Frame c{1, 103, 1080, false}, d{1, 104, 1120, false};
    const Frame x{-2, 201, 2000, true}, y{-2, 202, 2040, false}, z{-2, 203, 2080, true};
    for (const auto& frame : {a, b, c}) {
        cache.push(frame);
    }
    bool ok = check(1, {a, b, c});
    ok &= check(-2, {});
    cache.push(x);
    cache.push(y);
    ok &= check(1, {a, b, c});
    ok &= check(-2, {x, y});
    cache.push(d);
    ok &= check(1, {b, c, d});
    ok &= check(-2, {x, y});
    cache.clear(-2);
    ok &= check(1, {b, c, d});
    ok &= check(-2, {});
    cache.push(z);
    cache.clear();
    ok &= check(1, {});
    ok &= check(-2, {z});
    return ok;
}
}  // namespace

int main() {
    const bool results[]{routing(), separateLimits(), clearOne(), defaultChannel(), recording()};
    bool passed = true;
    int number = 0;
    for (const bool result : results) {
        std::cout << 'F' << ++number << (result ? " PASS\n" : " FAIL\n");
        passed = passed && result;
    }
    return passed ? 0 : 1;
}
