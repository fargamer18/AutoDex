"""Memory and speed check for the prepared distillation run, NOT training: 5 optimiser steps of a randomly initialised
MobileNetV3-Large student (24 + other outputs) with the frozen DINOv2 + probe teacher at the planned batch size, on random
tensors. Nothing is saved except the measurement in artifacts/teacher_probe/distill_smoke.json."""
import json, sys, time, pathlib
import torch
from torch.nn import functional as F
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import dinov2
from train import build

BS = int(sys.argv[1]) if len(sys.argv) > 1 else 48; dev = "cuda"
probe = torch.load("artifacts/teacher_probe/probe_other.pt", map_location="cpu", weights_only=True)
t = dinov2.Teacher(probe, dev); s = build("mobilenet_v3_large", len(probe["classes"]), False).to(dev).train()
opt = torch.optim.AdamW(s.parameters(), 1e-3); sc = torch.amp.GradScaler(dev); torch.cuda.reset_peak_memory_stats(); times = []
for i in range(6):
    x = torch.randn(BS, 3, 224, 224, device=dev); y = torch.randint(0, len(probe["classes"]), (BS,), device=dev); torch.cuda.synchronize(); t0 = time.time()
    with torch.autocast(dev, torch.float16):
        o = s(x)
        with torch.no_grad(): q = t(x)
        loss = 0.3 * F.cross_entropy(o, y) + 0.7 * 9 * F.kl_div(F.log_softmax(o.float() / 3, 1), F.softmax(q.float() / 3, 1), reduction="batchmean")
    opt.zero_grad(); sc.scale(loss).backward(); sc.step(opt); sc.update(); torch.cuda.synchronize(); times.append(time.time() - t0)
out = {"batch": BS, "peak_gpu_mb": round(torch.cuda.max_memory_allocated() / 2 ** 20), "gpu_total_mb": round(torch.cuda.get_device_properties(0).total_memory / 2 ** 20),
       "seconds_per_step_after_warmup": round(sum(times[1:]) / 5, 3)}
json.dump(out, open("artifacts/teacher_probe/distill_smoke.json", "w"), indent=1); print(out)
