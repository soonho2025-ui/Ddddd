"""큰 float32 가중치를 float16으로 바꿔 모델 크기를 반으로 줄인다. 연산은 그대로 float32로 한다(시작할 때 한 번 되돌림).
쓰기: python -I tools/half.py 원본.tflite 결과.tflite   (pip: ai-edge-litert flatbuffers numpy)"""
import sys
import flatbuffers
import numpy as np
from ai_edge_litert import schema_py_generated as S
from ai_edge_litert.interpreter import Interpreter

src, dst = sys.argv[1], sys.argv[2]
raw = open(src, 'rb').read()
m = S.ModelT.InitFromObj(S.Model.GetRootAsModel(raw, 0))
code = next((i for i, c in enumerate(m.operatorCodes) if max(c.builtinCode, c.deprecatedBuiltinCode) == S.BuiltinOperator.DEQUANTIZE), None)
if code is None:
    c = S.OperatorCodeT(); c.builtinCode = c.deprecatedBuiltinCode = S.BuiltinOperator.DEQUANTIZE; c.version = 3; m.operatorCodes.append(c); code = len(m.operatorCodes) - 1
done = 0
for g in m.subgraphs:
    ops = []
    for i in range(len(g.tensors)):
        t = g.tensors[i]; b = m.buffers[t.buffer]
        if t.type != S.TensorType.FLOAT32 or b.data is None or len(b.data) < 4096: continue
        v = np.frombuffer(np.asarray(b.data, dtype=np.uint8).tobytes(), dtype=np.float32); h = v.astype(np.float16)
        assert np.isfinite(h).all()
        nb = S.BufferT(); nb.data = np.frombuffer(h.tobytes(), dtype=np.uint8); m.buffers.append(nb)
        n = S.TensorT(); n.shape = t.shape; n.type = S.TensorType.FLOAT16; n.buffer = len(m.buffers) - 1; n.name = (t.name if isinstance(t.name, bytes) else str(t.name).encode()) + b'_half'; g.tensors.append(n)
        t.buffer = 0; o = S.OperatorT(); o.opcodeIndex = code; o.inputs = [len(g.tensors) - 1]; o.outputs = [i]; ops.append(o); done += 1
    g.operators = ops + g.operators
used = {t.buffer for g in m.subgraphs for t in g.tensors} | {x.buffer for x in (m.metadata or [])}
for i, b in enumerate(m.buffers):
    if i not in used: b.data = None
fb = flatbuffers.Builder(1 << 24); fb.Finish(m.Pack(fb), b'TFL3'); out = bytes(fb.Output()); open(dst, 'wb').write(out)

# 같은 입력에서 결과가 얼마나 다른지 잰다
def run(b, xs):
    it = Interpreter(model_content=b, num_threads=4); it.allocate_tensors(); d = it.get_input_details(); o = it.get_output_details(); r = []
    for x in xs:
        it.set_tensor(d[0]['index'], x); it.invoke(); r.append([it.get_tensor(k['index']).copy() for k in o])
    return r
rng = np.random.default_rng(3); sh = Interpreter(model_content=raw).get_input_details()[0]['shape']
yy, xx = np.mgrid[0:sh[1], 0:sh[2]] / float(sh[1]); xs = []
for k in range(4):
    im = np.stack([0.5 + 0.4 * np.sin(6 * xx + k + c) * np.cos(5 * yy - c) for c in range(sh[3])], -1); cx, cy = 0.3 + 0.1 * k, 0.55
    body = ((xx - cx) / 0.12) ** 2 + ((yy - cy) / 0.33) ** 2 < 1; im[body] = [0.75, 0.55 - 0.1 * k, 0.45]; xs.append((im + rng.normal(0, 0.02, im.shape)).clip(0, 1).astype(np.float32)[None])
a, b = run(raw, xs), run(out, xs)
for i in range(len(a[0])):
    d = max(float(np.abs(p[i] - q[i]).max()) for p, q in zip(a, b)); top = np.mean([np.mean(p[i].argmax(-1) == q[i].argmax(-1)) for p, q in zip(a, b)]); print(f'출력 {i}: 가장 큰 차이 {d:.5f}, 같은 갈래로 고른 화소 {top * 100:.3f}%')
print(f'가중치 {done}개 · {len(raw) / 1e6:.2f} → {len(out) / 1e6:.2f} MB')
