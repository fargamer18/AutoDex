"""Export a checkpoint (or an untrained-head architecture) to ONNX float32, float16 and static INT8, and to NCNN.

The graph includes softmax-free logits; temperature scaling happens in the server using labels.json.
"""
import argparse, json, pathlib, random, subprocess, sys
import numpy as np, torch
from PIL import Image
from train import build
from data import Cars, load_split


def half(src, dst):
    """Store large weights as float16 behind a Cast. Every runtime computes in float32, so only rounding of the weights changes."""
    import onnx
    from onnx import TensorProto as TP, helper, numpy_helper
    m = onnx.load(str(src)); casts = []
    for t in m.graph.initializer:
        w = numpy_helper.to_array(t)
        if t.data_type == TP.FLOAT and w.size > 256 and np.abs(w).max() < 65504:
            name = t.name; t.CopyFrom(numpy_helper.from_array(w.astype(np.float16), name + "_f16")); casts.append(helper.make_node("Cast", [name + "_f16"], [name], to=TP.FLOAT, name=name + "_cast"))
    nodes = casts + list(m.graph.node); del m.graph.node[:]; m.graph.node.extend(nodes); onnx.checker.check_model(m); onnx.save(m, str(dst))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt"); ap.add_argument("--arch", default="mobilenet_v3_small"); ap.add_argument("--classes", type=int, default=500)
    ap.add_argument("--set", default="pilot"); ap.add_argument("--out", required=True); ap.add_argument("--calib", type=int, default=200)
    ap.add_argument("--float-convs", type=int, default=2, help="first N convolutions stay in float in the INT8 file; see quant_study.py")
    ap.add_argument("--size", type=int, default=224); a = ap.parse_args()
    out = pathlib.Path(a.out); out.mkdir(parents=True, exist_ok=True)
    if a.ckpt:
        c = torch.load(a.ckpt, map_location="cpu", weights_only=True)
        m = build(c["arch"], len(c["classes"]), False); m.load_state_dict(c["model"])
        rows = load_split(f"data/{a.set}", "train"); random.Random(0).shuffle(rows)
        ds = Cars(f"data/{a.set}", rows[:a.calib], c["classes"]); calib = [ds[i][0][None].numpy() for i in range(len(ds))]
    else:
        m = build(a.arch, a.classes); rng = np.random.default_rng(0)
        calib = [rng.standard_normal((1, 3, a.size, a.size), dtype=np.float32) for _ in range(16)]  # latency only, not accuracy
    m.eval(); x = torch.from_numpy(calib[0]); f32 = out / "model_f32.onnx"
    torch.onnx.export(m, (x,), f32, input_names=["input"], output_names=["logits"], opset_version=18, dynamo=True, external_data=False)

    import onnxruntime as ort
    from onnxruntime.quantization import CalibrationDataReader, QuantFormat, QuantType, quantize_static, CalibrationMethod
    from onnxruntime.quantization.shape_inference import quant_pre_process
    class R(CalibrationDataReader):
        def __init__(s): s.it = iter(calib)
        def get_next(s):
            v = next(s.it, None); return None if v is None else {"input": v}
    half(f32, out / "model_f16.onnx")
    import onnx
    pre = out / "pre.onnx"; quant_pre_process(str(f32), str(pre)); keep = [n.name for n in onnx.load(str(pre)).graph.node if n.op_type == "Conv"][:a.float_convs]
    quantize_static(str(pre), str(out / "model_int8.onnx"), R(), quant_format=QuantFormat.QDQ, per_channel=True,
                    weight_type=QuantType.QInt8, activation_type=QuantType.QUInt8, calibrate_method=CalibrationMethod.MinMax,
                    op_types_to_quantize=["Conv", "MatMul", "Gemm"], reduce_range=True, nodes_to_exclude=keep)  # 7-bit weights: 8-bit ones saturate on x86 without VNNI
    pre.unlink()
    ref = m(x).detach().numpy()
    for n in ("model_f32", "model_f16", "model_int8"):
        y = ort.InferenceSession(str(out / f"{n}.onnx"), providers=["CPUExecutionProvider"]).run(None, {"input": calib[0]})[0]
        print(n, f"{(out / f'{n}.onnx').stat().st_size / 1e6:.2f} MB", "max|Δlogit| vs torch", float(abs(y - ref).max()))
    if a.ckpt:  # accuracy of the files that would actually ship, on validation photos
        te = Cars(f"data/{a.set}", load_split(f"data/{a.set}", "val"), c["classes"]); te = [te[i] for i in range(len(te))]
        for n in ("model_f32", "model_f16", "model_int8"):
            s = ort.InferenceSession(str(out / f"{n}.onnx"), providers=["CPUExecutionProvider"])
            print(n, "val top1", round(float(np.mean([s.run(None, {"input": i[None].numpy()})[0].argmax() == y for i, y in te])), 4), "n", len(te))
    ts = out / "m.pt"; torch.jit.trace(m, x).save(str(ts))
    import pnnx
    for fp, x in ((0, ""), (1, "_f16")):
        subprocess.run([str(pathlib.Path(sys.executable).parent / "pnnx"), "m.pt", f"inputshape=[1,3,{a.size},{a.size}]", f"fp16={fp}",
                        f"ncnnparam=model{x}.ncnn.param", f"ncnnbin=model{x}.ncnn.bin"], cwd=out, check=True, stdout=subprocess.DEVNULL)
    for p in out.glob("m*pnnx*"): p.unlink()
    ts.unlink(); print({p.name: f"{p.stat().st_size / 1e6:.2f} MB" for p in sorted(out.glob("*.bin"))})


if __name__ == "__main__": main()
