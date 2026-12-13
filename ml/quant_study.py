"""Why does INT8 lose accuracy, and what fixes it? Each variant changes one thing. Accuracy on val (never test), with logit error against float32.

`float-kernels` runs the same quantized graph with graph optimisation off, so DequantizeLinear -> float Conv: rounding
error only, no integer arithmetic. If that is accurate and the integer run is not, the kernels are at fault, not the quantizer.
"""
import argparse, json, pathlib, random, tempfile, warnings, logging
import numpy as np, onnx, onnxruntime as ort, torch
from onnxruntime.quantization import CalibrationDataReader, CalibrationMethod as M, QuantFormat, QuantType as Q, quantize_static
from onnxruntime.quantization.shape_inference import quant_pre_process
from data import Cars, load_split
logging.disable(logging.WARNING); warnings.filterwarnings("ignore")


class Reader(CalibrationDataReader):
    def __init__(s, xs): s.it = iter(xs)
    def get_next(s):
        v = next(s.it, None); return None if v is None else {"input": v}


def session(path, opt=True):
    o = ort.SessionOptions(); o.intra_op_num_threads = 6; o.log_severity_level = 3
    if not opt: o.graph_optimization_level = ort.GraphOptimizationLevel.ORT_DISABLE_ALL
    return ort.InferenceSession(str(path), o, providers=["CPUExecutionProvider"])


def run(path, xs, opt=True):
    s = session(path, opt); return np.concatenate([s.run(None, {"input": x})[0] for x in xs])


def se_nodes(path):
    """Squeeze-excite convolutions: those fed by a global pool, directly or through one activation."""
    g = onnx.load(str(path)).graph; made = {o: n for n in g.node for o in n.output}; out = []
    for n in g.node:
        if n.op_type != "Conv": continue
        p = made.get(n.input[0])
        for _ in range(3):
            if p is None: break
            if p.op_type in ("GlobalAveragePool", "ReduceMean"): out.append(n.name); break
            p = made.get(p.input[0])
    return out


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--set", default="pilot"); ap.add_argument("--model", required=True, help="dir with model_f32.onnx")
    ap.add_argument("--classes", required=True, help="labels.json"); ap.add_argument("--calib", type=int, default=200); a = ap.parse_args()
    classes = json.load(open(a.classes))["classes"]; root = f"data/{a.set}"
    rows = load_split(root, "train"); random.Random(0).shuffle(rows)
    get = lambda rs: [(x[None].numpy(), y) for x, y in (d[i] for d in [Cars(root, rs, classes)] for i in range(len(d)))]
    cal = [x for x, _ in get(rows[:a.calib])]; va = get(load_split(root, "val")); xs = [x for x, _ in va]; ys = np.array([y for _, y in va])
    tmp = pathlib.Path(tempfile.mkdtemp()); pre = tmp / "pre.onnx"; quant_pre_process(f"{a.model}/model_f32.onnx", str(pre))
    ref = run(pre, xs); acc = lambda z: round(float((z.argmax(1) == ys).mean()), 4); print(f"val n={len(ys)}  float32 {acc(ref)}", flush=True)
    se = se_nodes(pre); head = [n.name for n in onnx.load(str(pre)).graph.node if n.op_type in ("Gemm", "MatMul")]
    convs = [n.name for n in onnx.load(str(pre)).graph.node if n.op_type == "Conv"]
    base = dict(quant_format=QuantFormat.QDQ, per_channel=True, weight_type=Q.QInt8, activation_type=Q.QUInt8, calibrate_method=M.MinMax, op_types_to_quantize=["Conv", "MatMul", "Gemm"], reduce_range=False)
    out = {"float32": acc(ref), "n": len(ys)}
    for name, kw in {
        "original: 8-bit, MinMax": {},
        "7-bit weights": dict(reduce_range=True),
        "percentile calibration": dict(calibrate_method=M.Percentile),
        "entropy calibration": dict(calibrate_method=M.Entropy),
        "squeeze-excite in float": dict(nodes_to_exclude=se),
        **{f"first {k} convs in float, 8-bit": dict(nodes_to_exclude=convs[:k]) for k in (1, 2, 5)},
        **{f"first {k} convs in float, 7-bit": dict(reduce_range=True, nodes_to_exclude=convs[:k]) for k in (1, 2, 5, 10)},
        "first 2 convs + squeeze-excite in float, 7-bit": dict(reduce_range=True, nodes_to_exclude=convs[:2] + se),
        "first 10 convs + squeeze-excite + head in float, 7-bit": dict(reduce_range=True, nodes_to_exclude=convs[:10] + se + head),
    }.items():
        p = tmp / "q.onnx"; quantize_static(str(pre), str(p), Reader(cal[:64] if "entropy" in name or "percentile" in name else cal), **(base | kw))
        r = {}
        for k, o in (("integer", True), ("float-kernels", False)):
            z = run(p, xs, o); r[k] = acc(z); r[k + "_rmse"] = round(float(np.sqrt(((z - ref) ** 2).mean())), 3)
        out[name] = r; print(f"{name:50s} integer {r['integer']:.4f} (rmse {r['integer_rmse']:.3f})   float-kernels {r['float-kernels']:.4f} (rmse {r['float-kernels_rmse']:.3f})", flush=True)
    (pathlib.Path(a.model) / "quant_study.json").write_text(json.dumps(out, indent=1))


if __name__ == "__main__": main()
