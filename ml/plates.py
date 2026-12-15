"""Registration-plate detector, used to hide plates automatically. Train, evaluate and export.

Data: Open Images "Vehicle registration plate" boxes (annotations CC BY 4.0, photos CC BY 2.0), fetched by fetch_plates.py.
Open Images' own train / validation / test splits are kept: validation picks the threshold, test is only reported.
Model: MobileNetV3-Small, top-down fusion to stride 8, one centre heatmap and four distances to the box sides.
"""
import argparse, collections, csv, json, pathlib, time
import numpy as np, torch, torchvision
from PIL import Image
from torch import nn
from torch.nn import functional as F
from torchvision.transforms import v2 as T

SIZE, STRIDE = 512, 8
MEAN, STD = torch.tensor([.485, .456, .406])[:, None, None], torch.tensor([.229, .224, .225])[:, None, None]
PAD = 0.12  # each side of a hidden box grows by this share of its width/height. Same value as PLATE_PAD in server/src/vision.rs


def cbr(i, o, k=1, g=1): return nn.Sequential(nn.Conv2d(i, o, k, padding=k // 2, groups=g, bias=False), nn.BatchNorm2d(o), nn.ReLU(inplace=True))


class Net(nn.Module):
    def __init__(s, w=48, pretrained=True):
        super().__init__()
        f = torchvision.models.mobilenet_v3_small(weights="DEFAULT" if pretrained else None).features
        s.a, s.b, s.c = f[:4], f[4:9], f[9:12]  # strides 8, 16, 32 with 24, 48, 96 channels
        s.la, s.lb, s.lc = cbr(24, w), cbr(48, w), cbr(96, w)
        s.mix1 = nn.Sequential(cbr(w, w, 5, w), cbr(w, w)); s.mix2 = nn.Sequential(cbr(w, w, 5, w), cbr(w, w))
        s.head = nn.Sequential(cbr(w, w, 3, w), cbr(w, w)); s.heat = nn.Conv2d(w, 1, 1); s.ltrb = nn.Conv2d(w, 4, 1)
        nn.init.constant_(s.heat.bias, -4.6)
    def forward(s, x):
        a = s.a(x); b = s.b(a); c = s.c(b); up = lambda t: F.interpolate(t, scale_factor=2.0, mode="nearest")
        y = s.head(s.mix2(s.la(a) + up(s.mix1(s.lb(b) + up(s.lc(c))))))
        return torch.cat([s.heat(y), s.ltrb(y)], 1)  # log-odds of a centre; log(distance / stride) to left, top, right, bottom


AUDIT = pathlib.Path(__file__).resolve().parents[1] / "data/plates/licence_audit.csv"


def load(root, split, audited=False):
    """Photos with boxes. audited=True keeps only photos that ml/plates_licence_audit.py accepted (and refuses to run without
    its output), so a from-scratch model is trained on photos whose licence and attribution are on record."""
    ok = None
    if audited:
        if not AUDIT.exists(): raise SystemExit(f"{AUDIT} missing: run ml/plates_licence_audit.py first")
        ok = {r["image_id"] for r in csv.DictReader(AUDIT.open()) if r["split"] == split and r["status"] in ("recorded", "verified")}
    by = collections.defaultdict(list)
    for r in csv.DictReader((root / f"{split}-plates.csv").open()):
        by[r["ImageID"]].append([float(r[k]) for k in ("XMin", "YMin", "XMax", "YMax")] + [float(r["IsGroupOf"] == "1" or r["IsDepiction"] == "1")])
    return [(root / "img" / split / f"{i}.jpg", np.array(b, np.float32)) for i, b in by.items() if (root / "img" / split / f"{i}.jpg").exists() and (ok is None or i in ok)]


def letterbox(im):
    """Long side to SIZE, top-left aligned, zero-padded after normalisation. Must match server/src/vision.rs."""
    k = SIZE / max(im.size); w, h = max(1, round(im.width * k)), max(1, round(im.height * k))
    x = torch.zeros(3, SIZE, SIZE); x[:, :h, :w] = (T.functional.pil_to_tensor(im.resize((w, h), Image.BILINEAR)).float() / 255 - MEAN) / STD
    return x, w, h


class Data(torch.utils.data.Dataset):
    def __init__(s, items, train): s.items, s.train = items, train; s.col = T.Compose([T.ColorJitter(.4, .4, .4, .05), T.RandomGrayscale(.05), T.RandomApply([T.GaussianBlur(5, (.1, 1.5))], .2)])
    def __len__(s): return len(s.items)
    def __getitem__(s, i):
        f, b = s.items[i]; im = Image.open(f).convert("RGB"); b = b.copy(); b[:, [0, 2]] *= im.width; b[:, [1, 3]] *= im.height
        if s.train:
            k = float(torch.empty(1).uniform_(.35, 1.0)); cw, ch = im.width * k, im.height * k  # zoom in around a random point
            x0 = float(torch.rand(1)) * (im.width - cw); y0 = float(torch.rand(1)) * (im.height - ch)
            im = im.crop((int(x0), int(y0), int(x0 + cw), int(y0 + ch))); area = (b[:, 2] - b[:, 0]) * (b[:, 3] - b[:, 1]); b[:, :4] -= [int(x0), int(y0)] * 2
            b[:, [0, 2]] = b[:, [0, 2]].clip(0, im.width); b[:, [1, 3]] = b[:, [1, 3]].clip(0, im.height)
            left = (b[:, 2] - b[:, 0]) * (b[:, 3] - b[:, 1]) / np.maximum(area, 1e-6); b = b[left > .02]; left = left[left > .02]; b[left < .4, 4] = 1  # mostly cut off: ignore
            if torch.rand(1) < .5: im = im.transpose(Image.FLIP_LEFT_RIGHT); b[:, [0, 2]] = im.width - b[:, [2, 0]]
            im = s.col(im)
        x, w, _ = letterbox(im); b[:, :4] *= w / im.width
        n = SIZE // STRIDE; heat, box, at = torch.zeros(n, n), torch.zeros(4, n, n), torch.zeros(n, n); keep = torch.ones(n, n); yy, xx = torch.meshgrid(torch.arange(n) + .5, torch.arange(n) + .5, indexing="ij")
        for x0, y0, x1, y1, ign in b.tolist():
            c = [int(x0 // STRIDE), int(y0 // STRIDE), int(x1 // STRIDE) + 1, int(y1 // STRIDE) + 1]
            if ign or x1 - x0 < 8: keep[c[1]:c[3], c[0]:c[2]] = 0; continue
            cx, cy = (x0 + x1) / 2 / STRIDE, (y0 + y1) / 2 / STRIDE; sx, sy = max((x1 - x0) / STRIDE / 5, .6), max((y1 - y0) / STRIDE / 5, .6)
            g = torch.exp(-((xx - cx) ** 2 / (2 * sx ** 2) + (yy - cy) ** 2 / (2 * sy ** 2))); heat = torch.maximum(heat, g)
            i, j = min(int(cy), n - 1), min(int(cx), n - 1); heat[i, j] = 1
            for p, q in {(i + d, j + e) for d in (-1, 0, 1) for e in (-1, 0, 1)}:  # neighbours also learn the box
                if 0 <= p < n and 0 <= q < n and x0 < (q + .5) * STRIDE < x1 and y0 < (p + .5) * STRIDE < y1 or (p, q) == (i, j):
                    box[:, p, q] = torch.tensor([(q + .5) * STRIDE - x0, (p + .5) * STRIDE - y0, x1 - (q + .5) * STRIDE, y1 - (p + .5) * STRIDE]).clamp(1) / STRIDE; at[p, q] = 1
        return x, heat, box.log().nan_to_num(0, 0, 0), at, keep


def loss_fn(o, heat, box, at, keep):
    z = o[:, 0].float(); p = z.sigmoid(); pos = heat == 1; n = pos.sum().clamp(1)
    h = -(torch.where(pos, (1 - p) ** 2 * F.logsigmoid(z), (1 - heat) ** 4 * p ** 2 * F.logsigmoid(-z) * keep)).sum() / n
    return h + (F.l1_loss(o[:, 1:].float(), box, reduction="none").sum(1) * at).sum() / at.sum().clamp(1)


def decode(o, th, w, h):
    """Local maxima of the heatmap -> boxes as fractions of the photo. Mirrors server/src/vision.rs."""
    p = o[0].sigmoid(); top = F.max_pool2d(p[None, None], 3, 1, 1)[0, 0]; ii = ((p >= th) & (p == top)).nonzero().tolist(); d = o[1:].exp() * STRIDE; out = []
    for i, j in ii:
        l, t, r, b = d[:, i, j].tolist(); cx, cy = (j + .5) * STRIDE, (i + .5) * STRIDE; bw, bh = l + r, t + b
        q = [max(0, (cx - l - PAD * bw) / w), max(0, (cy - t - PAD * bh) / h), min(1, (cx + r + PAD * bw) / w), min(1, (cy + b + PAD * bh) / h)]
        if q[2] > q[0] and q[3] > q[1]: out.append((float(p[i, j]), q))
    return sorted(out, reverse=True)[:40]


def covered(gt, boxes, n=24):
    """Share of a true plate hidden by the union of predicted boxes."""
    xs = np.linspace(gt[0], gt[2], n); ys = np.linspace(gt[1], gt[3], n); X, Y = np.meshgrid(xs, ys); m = np.zeros_like(X, bool)
    for _, b in boxes: m |= (X >= b[0]) & (X <= b[2]) & (Y >= b[1]) & (Y <= b[3])
    return m.mean()


def raw(model, items, dev):
    model.eval(); out = []
    with torch.inference_mode():
        for f, b in items:
            x, w, h = letterbox(Image.open(f).convert("RGB")); out.append((model(x[None].to(dev))[0].float().cpu(), w, h, b))
    return out


def score(rs, th):
    """Plates by width as a share of the photo. 'hidden' = at least 90% of the plate covered, the measure that matters for privacy."""
    res = {"all": [], "legible": [], "large": []}; fp = area = 0
    for o, w, h, b in rs:
        d = decode(o, th, w, h)
        for g in b:
            if g[4]: continue
            c = covered(g, d) >= .9; s = g[2] - g[0]; res["all"].append(c)
            if s * w >= 20: res["legible"].append(c)   # at least 20 px wide at 512 px, about 50 px in a 1280 px photo
            if s >= .1: res["large"].append(c)
        bad = [q for _, q in d if not any(min(q[2], g[2]) > max(q[0], g[0]) and min(q[3], g[3]) > max(q[1], g[1]) for g in b)]
        fp += len(bad); area += sum((q[2] - q[0]) * (q[3] - q[1]) for q in bad)
    return {f"hidden_{k}": [round(float(np.mean(v)), 4), len(v)] for k, v in res.items()} | {"false_boxes_per_photo": round(fp / len(rs), 3), "false_area_share": round(area / len(rs), 5)}


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("cmd", choices=["train", "eval", "export"]); ap.add_argument("--data", default="/var/tmp/autodex/oi")
    ap.add_argument("--name", default="plates"); ap.add_argument("--epochs", type=int, default=30); ap.add_argument("--bs", type=int, default=24); ap.add_argument("--lr", type=float, default=2e-3)
    ap.add_argument("--scratch", action="store_true", help="random initialisation (no ImageNet weights) and audited photos only"); a = ap.parse_args()
    root = pathlib.Path(a.data); out = pathlib.Path("artifacts") / a.name; out.mkdir(parents=True, exist_ok=True); dev = "cuda" if torch.cuda.is_available() else "cpu"; last = out / "last.pt"
    if a.cmd == "train":
        torch.manual_seed(0); tr = load(root, "train", a.scratch); va = load(root, "validation", a.scratch)[:300]; print("train", len(tr), "val subset", len(va), "scratch" if a.scratch else "ImageNet start", flush=True); m = Net(pretrained=not a.scratch).to(dev)
        dl = torch.utils.data.DataLoader(Data(tr, True), a.bs, shuffle=True, num_workers=8, drop_last=True, persistent_workers=True, pin_memory=True)
        opt = torch.optim.AdamW(m.parameters(), a.lr, weight_decay=.02); sch = torch.optim.lr_scheduler.OneCycleLR(opt, a.lr, a.epochs * len(dl), pct_start=.1); sc = torch.amp.GradScaler(dev); ep0 = 0
        if last.exists(): c = torch.load(last, map_location=dev, weights_only=True); m.load_state_dict(c["m"]); opt.load_state_dict(c["o"]); sch.load_state_dict(c["s"]); sc.load_state_dict(c["g"]); ep0 = c["ep"]; print("resumed at", ep0)
        for ep in range(ep0, a.epochs):
            m.train(); t = time.time(); tot = 0
            for b in dl:
                b = [v.to(dev, non_blocking=True) for v in b]
                with torch.autocast(dev, torch.float16 if dev == "cuda" else torch.bfloat16): o = m(b[0])
                l = loss_fn(o, *b[1:]); opt.zero_grad(set_to_none=True); sc.scale(l).backward(); sc.unscale_(opt); nn.utils.clip_grad_norm_(m.parameters(), 5.); sc.step(opt); sc.update(); sch.step(); tot += l.item()
            r = {"epoch": ep + 1, "loss": round(tot / len(dl), 4), "s": round(time.time() - t)} | (score(raw(m, va, dev), .3) if ep % 3 == 2 or ep + 1 == a.epochs else {})
            print(json.dumps(r), flush=True); (out / "log.jsonl").open("a").write(json.dumps(r) + "\n")
            tmp = out / "last.tmp"; torch.save({"m": m.state_dict(), "o": opt.state_dict(), "s": sch.state_dict(), "g": sc.state_dict(), "ep": ep + 1}, tmp); tmp.rename(last)
        return
    m = Net(pretrained=False); m.load_state_dict(torch.load(last, map_location="cpu", weights_only=True)["m"]); m.eval()
    if a.cmd == "eval":
        m.to(dev); v = raw(m, load(root, "validation"), dev); curve = {th: score(v, th) for th in (.05, .1, .15, .2, .25, .3, .4, .5)}
        # A missed plate leaks; a false box only hides some bodywork. Take the most sensitive threshold with at most one false box per two photos.
        th = min((t for t, s in curve.items() if s["false_boxes_per_photo"] <= .5), default=.5); te = load(root, "test")
        rep = {"threshold": th, "validation": curve, "test_photos": len(te), "test": score(raw(m, te, dev), th)}; (out / "report.json").write_text(json.dumps(rep, indent=1)); print(json.dumps(rep, indent=1))
    else:
        f = out / "plates.onnx"; torch.onnx.export(m, (torch.zeros(1, 3, SIZE, SIZE),), f, input_names=["input"], output_names=["out"], opset_version=18, dynamo=True, external_data=False)
        (out / "plates.json").write_text(json.dumps({"threshold": json.loads((out / "report.json").read_text())["threshold"], "size": SIZE})); print(f"{f.stat().st_size / 1e6:.2f} MB")


if __name__ == "__main__": main()
