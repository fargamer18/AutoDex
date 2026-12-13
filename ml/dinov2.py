"""DINOv2 ViT-S/14 (Meta, Apache 2.0) as a frozen feature extractor, written here instead of running torch.hub code.

Mirrors facebookresearch/dinov2 at the commit in PROVENANCE (models/vision_transformer.py, layers/block.py, attention.py):
pre-norm blocks with LayerScale, qkv bias, LayerNorm eps 1e-6, GELU MLP x4, no registers, position embeddings for a 37x37 grid
resized bicubically with the "+0.1" scale-factor offset. The checkpoint is loaded with weights_only=True and must match SHA256.
The feature of a photo is [normalised class token, mean of normalised patch tokens], 768 values, as in DINOv2's linear eval.
"""
import hashlib, math, pathlib
import torch
from torch import nn
from torch.nn import functional as F

WEIGHTS = pathlib.Path("/var/tmp/autodex/weights/dinov2/dinov2_vits14_pretrain.pth")
PROVENANCE = {
    "model": "DINOv2 ViT-S/14, no registers, pretrained on LVD-142M (Oquab et al. 2023)",
    "url": "https://dl.fbaipublicfiles.com/dinov2/dinov2_vits14/dinov2_vits14_pretrain.pth",
    "sha256": "b938bf1bc15cd2ec0feacfe3a1bb553fe8ea9ca46a7e1d8d00217f29aef60cd9", "bytes": 88283115,
    "licence": "Apache License 2.0 (LICENSE in the repository; code and weights)",
    "source": "https://github.com/facebookresearch/dinov2", "source_commit_file": "/var/tmp/autodex/weights/dinov2/src/COMMIT",
    "downloaded": "2026-12-12",
}
DIM, DEPTH, HEADS, PATCH, GRID = 384, 12, 6, 14, 37


class Block(nn.Module):
    def __init__(s):
        super().__init__()
        s.norm1, s.norm2 = nn.LayerNorm(DIM, eps=1e-6), nn.LayerNorm(DIM, eps=1e-6)
        s.attn = nn.Module(); s.attn.qkv = nn.Linear(DIM, 3 * DIM); s.attn.proj = nn.Linear(DIM, DIM)
        s.mlp = nn.Module(); s.mlp.fc1 = nn.Linear(DIM, 4 * DIM); s.mlp.fc2 = nn.Linear(4 * DIM, DIM)
        s.ls1, s.ls2 = nn.Module(), nn.Module(); s.ls1.gamma = nn.Parameter(torch.ones(DIM)); s.ls2.gamma = nn.Parameter(torch.ones(DIM))

    def forward(s, x):
        B, N, _ = x.shape
        q, k, v = s.attn.qkv(s.norm1(x)).reshape(B, N, 3, HEADS, DIM // HEADS).permute(2, 0, 3, 1, 4)
        a = F.scaled_dot_product_attention(q, k, v).transpose(1, 2).reshape(B, N, DIM)
        x = x + s.ls1.gamma * s.attn.proj(a)
        return x + s.ls2.gamma * s.mlp.fc2(F.gelu(s.mlp.fc1(s.norm2(x))))


class ViTS14(nn.Module):
    def __init__(s):
        super().__init__()
        s.cls_token = nn.Parameter(torch.zeros(1, 1, DIM)); s.pos_embed = nn.Parameter(torch.zeros(1, 1 + GRID * GRID, DIM))
        s.mask_token = nn.Parameter(torch.zeros(1, DIM))  # unused at inference; kept so the checkpoint loads strictly
        s.patch_embed = nn.Module(); s.patch_embed.proj = nn.Conv2d(3, DIM, PATCH, PATCH)
        s.blocks = nn.ModuleList(Block() for _ in range(DEPTH)); s.norm = nn.LayerNorm(DIM, eps=1e-6)

    def pos(s, h0, w0):
        if h0 == w0 == GRID: return s.pos_embed
        p = s.pos_embed.float(); g = p[:, 1:].reshape(1, GRID, GRID, DIM).permute(0, 3, 1, 2)
        g = F.interpolate(g, scale_factor=((h0 + 0.1) / GRID, (w0 + 0.1) / GRID), mode="bicubic", antialias=False)
        assert g.shape[-2:] == (h0, w0)
        return torch.cat([p[:, :1], g.permute(0, 2, 3, 1).reshape(1, -1, DIM)], 1).to(s.pos_embed.dtype)

    def forward(s, x):
        h0, w0 = x.shape[2] // PATCH, x.shape[3] // PATCH
        t = s.patch_embed.proj(x).flatten(2).transpose(1, 2)
        t = torch.cat([s.cls_token.expand(len(t), -1, -1), t], 1)
        t = t + s.pos(h0, w0).to(t.dtype)
        for b in s.blocks: t = b(t)
        t = s.norm(t)
        return torch.cat([t[:, 0], t[:, 1:].mean(1)], 1)


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()


def load(dev="cpu"):
    assert WEIGHTS.exists(), f"missing {WEIGHTS}; download {PROVENANCE['url']}"
    got = sha256(WEIGHTS); assert got == PROVENANCE["sha256"], f"checkpoint hash {got} does not match the recorded one"
    m = ViTS14(); m.load_state_dict(torch.load(WEIGHTS, map_location="cpu", weights_only=True), strict=True)
    for p in m.parameters(): p.requires_grad_(False)
    return m.eval().to(dev)


class Teacher(nn.Module):
    """Frozen DINOv2 + the linear probe, giving logits over the student's classes: the distillation teacher for train.py."""
    def __init__(s, probe, dev="cpu"):
        super().__init__(); s.backbone = load(dev)
        s.register_buffer("mu", probe["mu"]); s.register_buffer("sd", probe["sd"])
        s.head = nn.Linear(probe["W"].shape[1], probe["W"].shape[0]); s.head.weight.data, s.head.bias.data = probe["W"], probe["b"]
        s.classes = probe["classes"]; s.requires_grad_(False); s.eval().to(dev)

    def forward(s, x):
        return s.head((s.backbone(x).float() - s.mu) / s.sd)

    def train(s, mode=True): return super().train(False)  # always frozen
