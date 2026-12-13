// Usage: bench-ncnn model.param model.bin THREADS ITERS. Prints one CSV row.
#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>
#include "net.h"
using Clock = std::chrono::steady_clock;
static double since(Clock::time_point t) { return std::chrono::duration<double, std::milli>(Clock::now() - t).count(); }
int main(int, char** a) {
    int threads = atoi(a[3]), iters = atoi(a[4]);
    auto t = Clock::now();
    ncnn::Net net;
    net.opt.num_threads = threads;
    net.opt.use_vulkan_compute = false;
    if (net.load_param(a[1]) || net.load_model(a[2])) { fprintf(stderr, "load failed\n"); return 1; }
    double load = since(t);
    ncnn::Mat in(224, 224, 3);
    for (int c = 0; c < 3; c++)
        for (int i = 0; i < 224 * 224; i++) in.channel(c)[i] = ((c * 224 * 224 + i) * 7919LL % 1000) / 250.f - 2.f;
    std::vector<double> ms;
    for (int i = 0; i < iters + 20; i++) {
        t = Clock::now();
        ncnn::Extractor ex = net.create_extractor();
        ncnn::Mat out;
        if (ex.input(net.input_names()[0], in) || ex.extract(net.output_names()[0], out)) { fprintf(stderr, "run failed\n"); return 1; }
        if (i >= 20) ms.push_back(since(t));
    }
    std::sort(ms.begin(), ms.end());
    char line[256]; double hwm = 0;
    FILE* f = fopen("/proc/self/status", "r");
    while (fgets(line, sizeof line, f)) if (!strncmp(line, "VmHWM", 5)) hwm = atof(line + 6) / 1024;
    fclose(f);
    printf("ncnn,%s,%d,%.2f,%.2f,%.1f,%.1f\n", a[2], threads, ms[iters / 2], ms[iters * 95 / 100], load, hwm);
}
