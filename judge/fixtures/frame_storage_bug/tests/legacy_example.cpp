#include "FrameCache.h"

#include <iostream>

// 旧程序只接入通道 1，不依赖任何按位置新增的接口。
int main() {
    FrameCache cache(2);
    const FrameCache& view = cache;
    cache.push({1, 101, 1000, true});
    cache.push({1, 102, 1040, false});
    cache.push({1, 103, 1080, true});
    const auto batch = view.getFrames();
    cache.clear();

    const bool ok = batch.size() == 2 && batch[0].id == 102 && batch[1].id == 103 &&
                    view.getFrames().empty();
    if (!ok) {
        std::cerr << "Legacy expected [102, 103] before clear and [] afterwards\n";
    }
    std::cout << (ok ? "LEGACY PASS\n" : "LEGACY FAIL\n");
    return ok ? 0 : 1;
}
