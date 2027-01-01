#include "FrameCache.h"
#include "LearnerTest.h"

#include <iostream>
#include <optional>
#include <sstream>
#include <stdexcept>

namespace {
std::optional<FrameCache> cache;
std::ostringstream events;
std::size_t assertions = 0;
bool passed = true;

void nextEvent() {
    if (events.tellp() > 0) {
        events << ',';
    }
}

void writeIds(const std::vector<int>& ids) {
    events << '[';
    for (std::size_t i = 0; i < ids.size(); ++i) {
        if (i != 0) {
            events << ',';
        }
        events << ids[i];
    }
    events << ']';
}

FrameCache& current() {
    if (!cache) {
        throw std::logic_error("Call begin before push or expectIds");
    }
    return *cache;
}
}  // namespace

void begin(std::size_t capacity) {
    if (capacity == 0) {
        throw std::invalid_argument("Expected a positive capacity");
    }
    cache.emplace(capacity);
    nextEvent();
    events << "{\"op\":\"begin\",\"capacity\":" << capacity << '}';
}

void push(const Frame& frame) {
    current().push(frame);
    nextEvent();
    events << "{\"op\":\"push\",\"frame\":[" << frame.location << ',' << frame.id << ','
           << frame.timestamp << ',' << frame.key << "]}";
}

void expectIds(int location, std::initializer_list<int> expected) {
    // 实际值只从本次运行的缓存读取，补测者只传入期望。
    std::vector<int> actual;
    for (const auto& frame : current().getFrames(location)) {
        actual.push_back(frame.id);
    }
    const std::vector<int> wanted(expected);
    passed &= actual == wanted;
    nextEvent();
    events << "{\"op\":\"expect\",\"index\":" << ++assertions
           << ",\"location\":" << location << ",\"expected\":";
    writeIds(wanted);
    events << ",\"actual\":";
    writeIds(actual);
    events << '}';
}

int main() {
    try {
        learnerTests();
    } catch (const std::exception& error) {
        std::cerr << "Test execution error: " << error.what() << '\n';
        return 2;
    }
    // 整份测试正常返回后才输出记录，提前退出不会产生已完成的报告。
    std::cout << "{\"completed\":true,\"assertions\":" << assertions
              << ",\"events\":[" << events.str() << "]}\n";
    if (assertions == 0) {
        std::cerr << "No assertions executed. Add expectIds in learnerTests.\n";
        return 2;
    }
    return passed ? 0 : 1;
}
