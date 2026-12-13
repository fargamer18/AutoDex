"""Checks ml/dinov2.py against Meta's reference DINOv2 code (facebookresearch/dinov2 at the pinned commit, files kept in
/var/tmp/autodex/weights/dinov2/src) on a fixed image set, before any distillation run trusts it.

The reference files are copied into their original package layout in a temporary directory. Two modules this checkpoint never
executes at inference are stubbed: drop_path (drop_path_rate is 0, so DropPath is never built) and swiglu_ffn (ViT-S/14 uses
the plain MLP). xformers is disabled, so the reference uses its plain PyTorch attention. Both models load the same verified
checkpoint (strict) and run in float32 on the CPU. Inputs: 24 fixed validation photos (first per class, production 'full' view,
224 px) plus 4 of them at 280 x 224 to exercise position-embedding interpolation. No test, fresh or street photo is loaded.
Writes artifacts/distill/dinov2_parity.json; exits non-zero if the features differ beyond float32 tolerance."""
import importlib, json, os, pathlib, shutil, sys, tempfile
import torch
from torch.nn import functional as F

ROOT = pathlib.Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT / "ml"))
import dinov2
from data import Cars, load_split

SRC = pathlib.Path("/var/tmp/autodex/weights/dinov2/src")
LAYOUT = {"dinov2_layers_attention.py": "layers/attention.py", "dinov2_layers_block.py": "layers/block.py",
          "dinov2_layers_layer_scale.py": "layers/layer_scale.py", "dinov2_layers_mlp.py": "layers/mlp.py",
          "dinov2_layers_patch_embed.py": "layers/patch_embed.py", "dinov2_models_vision_transformer.py": "models/vision_transformer.py"}
STUBS = {
    "__init__.py": "", "models/__init__.py": "",
    "layers/__init__.py": "from .mlp import Mlp\nfrom .patch_embed import PatchEmbed\nfrom .swiglu_ffn import SwiGLUFFN, SwiGLUFFNFused\n"
                          "from .block import NestedTensorBlock\nfrom .attention import MemEffAttention\n",
    "layers/drop_path.py": "from torch import nn\nclass DropPath(nn.Module):\n    def __init__(s, p=None):\n        super().__init__(); assert not p, 'stub: drop_path is unused at inference'\n",
    "layers/swiglu_ffn.py": "from torch import nn\nclass SwiGLUFFN(nn.Module):\n    def __init__(s, *a, **k): raise NotImplementedError('stub: ViT-S/14 uses the plain MLP')\nSwiGLUFFNFused = SwiGLUFFN\n",
}


def reference():
    tmp = pathlib.Path(tempfile.mkdtemp()); pkg = tmp / "dinov2"
    for f, d in LAYOUT.items(): (pkg / d).parent.mkdir(parents=True, exist_ok=True); shutil.copy(SRC / f, pkg / d)
    for d, text in STUBS.items(): (pkg / d).write_text(text)
    os.environ["XFORMERS_DISABLED"] = "1"; sys.path.insert(0, str(tmp))
    saved = sys.modules.pop("dinov2")  # our module has the same name; load the reference package, then restore ours
    try:
        vits = importlib.import_module("dinov2.models.vision_transformer")
        # Same arguments as hubconf dinov2_vits14 (_make_dinov2_model defaults at this commit).
        m = vits.vit_small(patch_size=14, img_size=518, init_values=1.0, ffn_layer="mlp", block_chunks=0, num_register_tokens=0,
                           interpolate_antialias=False, interpolate_offset=0.1)
        m.load_state_dict(torch.load(dinov2.WEIGHTS, map_location="cpu", weights_only=True), strict=True)
    finally:
        for k in [k for k in sys.modules if k == "dinov2" or k.startswith("dinov2.")]: del sys.modules[k]
        sys.modules["dinov2"] = saved; sys.path.remove(str(tmp)); shutil.rmtree(tmp)
    return m.eval()


def main():
    torch.manual_seed(0)
    ours = dinov2.load("cpu"); ref = reference()  # dinov2.load verifies the checkpoint's SHA-256
    root = ROOT / "data/pilot"; va = load_split(root, "val"); classes = sorted({r["class"] for r in va})
    rows = [next(r for r in va if r["class"] == c) for c in classes]
    ds = Cars(root, rows, classes, view="full"); x = torch.stack([ds[i][0] for i in range(len(rows))])
    probe = torch.load(ROOT / "artifacts/teacher_probe/probe_other.pt", map_location="cpu", weights_only=True)
    res = {"reference": f"facebookresearch/dinov2 {(SRC / 'COMMIT').read_text().strip()}", "checkpoint_sha256": dinov2.PROVENANCE["sha256"],
           "images": [r["path"] for r in rows], "precision": "float32, CPU", "cases": {}}
    ok = True
    for name, inp in (("224x224", x), ("280x224 (position interpolation)", F.interpolate(x[:4], size=(280, 224), mode="bilinear", align_corners=False))):
        with torch.no_grad():
            a = ours(inp); r = ref.forward_features(inp); b = torch.cat([r["x_norm_clstoken"], r["x_norm_patchtokens"].mean(1)], 1)
        diff = (a - b).abs().max().item(); cos = F.cosine_similarity(a, b).min().item()
        lab = lambda f: (((f - probe["mu"]) / probe["sd"]) @ probe["W"].T + probe["b"]).argmax(1)
        same = (lab(a) == lab(b)).float().mean().item()
        res["cases"][name] = {"n": len(inp), "max_abs_diff": diff, "feature_scale": b.abs().max().item(), "min_cosine": cos, "probe_argmax_agree": same}
        ok &= diff < 1e-3 and cos > 0.99999 and same == 1.0
    res["pass"] = bool(ok); out = ROOT / "artifacts/distill"; out.mkdir(parents=True, exist_ok=True)
    (out / "dinov2_parity.json").write_text(json.dumps(res, indent=1)); print(json.dumps(res["cases"], indent=1), "PASS" if ok else "FAIL")
    sys.exit(0 if ok else 1)


if __name__ == "__main__": main()
