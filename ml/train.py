"""Train a classifier. Checkpoints every epoch to artifacts/<name>/last.pt; rerun the same command to resume."""
import argparse, collections, json, pathlib, time
import torch, torchvision
from torch import nn
from torch.nn import functional as F
from data import OTHER, Cars, load_split


def build(arch, n, pretrained=True):
    m = getattr(torchvision.models, arch)(weights="DEFAULT" if pretrained else None)
    if hasattr(m, "fc"): m.fc = nn.Linear(m.fc.in_features, n)
    else: m.classifier[-1] = nn.Linear(m.classifier[-1].in_features, n)
    return m


def accuracy(model, dl, dev, other=False):
    model.eval(); ok1 = ok5 = n = 0
    with torch.inference_mode():
        for x, y in dl:
            o = model(x.to(dev)); o = o[:, :-1] if other else o; t = o.topk(min(5, o.shape[1])).indices.cpu(); n += len(y)
            ok1 += (t[:, 0] == y).sum().item(); ok5 += (t == y[:, None]).any(1).sum().item()
    return ok1 / n, ok5 / n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", default="pilot"); ap.add_argument("--name", required=True)
    ap.add_argument("--arch", default="mobilenet_v3_small"); ap.add_argument("--epochs", type=int, default=40)
    ap.add_argument("--bs", type=int, default=64); ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--teacher", help="artifacts/<name> of a trained teacher, or a DINOv2 probe .pt (artifacts/teacher_probe/probe_other.pt)")
    ap.add_argument("--kd", type=float, default=0.7); ap.add_argument("--T", type=float, default=3.0)
    ap.add_argument("--other", help="set of cars outside the catalogue, trained as one extra 'not recognised' output")
    ap.add_argument("--scratch", action="store_true", help="random start instead of ImageNet weights (licence study)")
    ap.add_argument("--seed", type=int, default=0); ap.add_argument("--workers", type=int, default=8); a = ap.parse_args()
    root = pathlib.Path("data") / a.set; out = pathlib.Path("artifacts") / a.name; out.mkdir(parents=True, exist_ok=True)
    if (out / "done.json").exists(): print("already trained"); return
    torch.manual_seed(a.seed); dev = "cuda" if torch.cuda.is_available() else "cpu"
    tr, va = load_split(root, "train"), load_split(root, "val"); classes = sorted({r["class"] for r in tr})
    if a.other:  # paths are made relative to the pilot set so that one Dataset serves both
        # Photographers who also appear in the unknown-car evaluation set are left out, so rejection is not measured on familiar backgrounds.
        seen = {r["person"] for r in load_split("data/unknown", None)}; o = [r for r in load_split(f"data/{a.other}", None) if r["person"] not in seen]
        assert not {r["sha256"] for r in o} & {r["sha256"] for r in load_split("data/unknown", None)}, "a photo is in both the other and the unknown set"
        print("other cars:", len(o)); classes = classes + [OTHER]
        tr = tr + [r | {"path": f"../{a.other}/{r['path']}", "class": OTHER} for r in o]
    cnt = collections.Counter(r["class"] for r in tr)
    cnt[OTHER] = max(1, cnt[OTHER] // 9)  # about three ordinary classes' worth of samples
    sampler = torch.utils.data.WeightedRandomSampler([cnt[r["class"]] ** -0.5 for r in tr], len(tr))
    mk = lambda rows, view, **k: torch.utils.data.DataLoader(Cars(root, rows, classes, view=view), a.bs, num_workers=a.workers,
                                                            pin_memory=True, persistent_workers=True, **k)
    dtr, dva = mk(tr, "mix", sampler=sampler, drop_last=True), mk(va, "full")
    model = build(a.arch, len(classes), not a.scratch).to(dev)
    teacher = None
    if a.teacher and a.teacher.endswith(".pt"):  # a frozen DINOv2 + linear probe from ml/teacher_probe.py
        import dinov2
        # Built under fork_rng: constructing the teacher's modules draws random numbers, which would otherwise shift the sampler
        # and augmentation stream away from the same-seed run without a teacher (the scratch baseline this is compared with).
        with torch.random.fork_rng(devices=[torch.cuda.current_device()] if dev == "cuda" else []):
            teacher = dinov2.Teacher(torch.load(a.teacher, map_location="cpu", weights_only=True), dev)
        assert teacher.classes == classes, "probe classes differ"
    elif a.teacher:
        t = torch.load(f"{a.teacher}/best.pt", map_location=dev, weights_only=True); assert t["classes"] == classes
        teacher = build(t["arch"], len(classes), False).to(dev); teacher.load_state_dict(t["model"]); teacher.eval()
    decay = [p for p in model.parameters() if p.ndim > 1]; rest = [p for p in model.parameters() if p.ndim <= 1]
    opt = torch.optim.AdamW([{"params": decay, "weight_decay": 0.05}, {"params": rest, "weight_decay": 0}], lr=a.lr)
    steps = a.epochs * len(dtr); sch = torch.optim.lr_scheduler.OneCycleLR(opt, a.lr, steps, pct_start=0.1)
    scaler = torch.amp.GradScaler(dev); start = 0; best = -1.0; last = out / "last.pt"
    if last.exists():
        c = torch.load(last, map_location=dev, weights_only=True)
        assert c["epochs"] == a.epochs and c["classes"] == classes and c["seed"] == a.seed, "checkpoint belongs to a different run"
        model.load_state_dict(c["model"]); opt.load_state_dict(c["opt"]); sch.load_state_dict(c["sch"])
        scaler.load_state_dict(c["scaler"]); start, best = c["epoch"], c["best"]; print("resumed at epoch", start)
        if "rng" in c:  # sampler and augmentation continue from the saved random state (worker seeds still differ after a restart)
            # The checkpoint was loaded with map_location=dev; RNG states must be CPU byte tensors.
            torch.set_rng_state(c["rng"].cpu())
            if dev == "cuda" and c.get("cuda_rng") is not None: torch.cuda.set_rng_state(c["cuda_rng"].cpu())
    for ep in range(start, a.epochs):
        model.train(); t0 = time.time(); tot = 0.0
        for x, y in dtr:
            x, y = x.to(dev, non_blocking=True), y.to(dev, non_blocking=True)
            with torch.autocast(dev, torch.float16 if dev == "cuda" else torch.bfloat16):
                o = model(x); loss = F.cross_entropy(o, y, label_smoothing=0.1)
                if teacher is not None:
                    with torch.no_grad(): q = teacher(x)
                    loss = (1 - a.kd) * loss + a.kd * a.T ** 2 * F.kl_div(F.log_softmax(o.float() / a.T, 1),
                                                                        F.softmax(q.float() / a.T, 1), reduction="batchmean")
            opt.zero_grad(set_to_none=True); scaler.scale(loss).backward(); scaler.unscale_(opt)
            nn.utils.clip_grad_norm_(model.parameters(), 2.0); scaler.step(opt); scaler.update(); sch.step(); tot += loss.item()
        v1, v5 = accuracy(model, dva, dev, bool(a.other))
        log = {"epoch": ep + 1, "loss": round(tot / len(dtr), 4), "val_top1": round(v1, 4), "val_top5": round(v5, 4), "s": round(time.time() - t0, 1)}
        print(json.dumps(log), flush=True); (out / "log.jsonl").open("a").write(json.dumps(log) + "\n")
        if v1 > best:
            best = v1; torch.save({"model": model.state_dict(), "classes": classes, "arch": a.arch}, out / "best.pt")
        tmp = out / "last.tmp"
        torch.save({"model": model.state_dict(), "opt": opt.state_dict(), "sch": sch.state_dict(), "scaler": scaler.state_dict(),
                    "epoch": ep + 1, "epochs": a.epochs, "seed": a.seed, "best": best, "classes": classes,
                    "rng": torch.get_rng_state(), "cuda_rng": torch.cuda.get_rng_state() if dev == "cuda" else None}, tmp); tmp.rename(last)
    (out / "done.json").write_text(json.dumps({"epochs": a.epochs, "best_val_top1": best, "seed": a.seed})); last.unlink(missing_ok=True)  # optimiser state is only needed to resume
    print("best val top1", best)


if __name__ == "__main__": main()
