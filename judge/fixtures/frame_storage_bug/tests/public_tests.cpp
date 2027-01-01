#include "FrameCache.h"

#include <algorithm>
#include <iostream>

namespace {
bool same(const Frame& a, const Frame& b) {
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
    if (std::equal(actual.begin(), actual.end(), expected.begin(), expected.end(), same)) {
        return true;
    }
    std::cerr << step << " expected ";
    show(expected);
    std::cerr << " got ";
    show(actual);
    std::cerr << '\n';
    return false;
}

bool replay() {
    FrameCache cache(3);
    const Frame a{1, 101, 1000, true}, b{1, 102, 1040, false}, c{1, 103, 1080, false};
    const Frame x{-2, 201, 2000, true}, y{-2, 202, 2040, false};
    for (const auto& frame : {a, b, c}) {
        cache.push(frame);
    }
    bool ok = expect("B2 first read 1", cache.getFrames(1), {a, b, c});
    cache.push(x);
    cache.push(y);
    ok &= expect("B2 second read 1", cache.getFrames(1), {a, b, c});
    ok &= expect("B2 read -2", cache.getFrames(-2), {x, y});
    return ok;
}

bool regression() {
    FrameCache cache(3);
    const Frame a{1, 9, 1000, true}, b{1, 2, 1040, false}, c{-2, 2, 5000000000LL, true};
    for (const auto& frame : {a, b, a, b}) {
        cache.push(frame);
    }
    bool ok = expect("B3 limit", cache.getFrames(), {b, a, b});
    cache.clear();
    ok &= expect("B3 default clear", cache.getFrames(1), {});
    cache.push(a);
    cache.push(c);
    cache.clear(0);
    ok &= expect("B3 unknown", cache.getFrames(0), {});
    ok &= expect("B3 retained", cache.getFrames(-2), {c});
    cache.clear(-2);
    ok &= expect("B3 cleared", cache.getFrames(-2), {});
    ok &= expect("B3 default read", cache.getFrames(), {a});
    return ok;
}
}  // namespace

int main() {
    const bool repaired = replay();
    const bool compatible = regression();
    std::cout << (repaired ? "B2 PASS\n" : "B2 FAIL\n")
              << (compatible ? "B3 PASS\n" : "B3 FAIL\n");
    return repaired && compatible ? 0 : 1;
}
