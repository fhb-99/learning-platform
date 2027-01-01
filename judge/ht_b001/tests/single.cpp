#include "LearnerTest.h"

void learnerTests() {
    begin(3);
    push({1, 101, 1000, true});
    push({1, 102, 1040, false});
    push({1, 103, 1080, false});
    expectIds(1, {101, 102, 103});
}
