# 디딤 찾기를 배운다. 넘파이만 쓴다: python3 tools/feet.py [loo]
#   없음  시험용 네 편을 뺀 나머지로 배워 src/dance/feet.net.ts를 쓴다
#   loo   한 편씩 빼고 배워 그 편을 재는 점검(결과는 build/feet/loo_*.npy)
import base64, json, os, sys
os.environ.setdefault('OPENBLAS_NUM_THREADS', '1')  # 넘파이를 부르기 전에 정해야 듣는다(프로세스 넷이 실을 넷씩 쓰지 않게)
import numpy as np
from concurrent.futures import ProcessPoolExecutor
R = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'); F = os.path.join(R, 'build/feet'); np.seterr(all='ignore')
M = json.load(open(f'{F}/meta.json')); D, N, L = M['D'], M['N'], M['l']; X = np.nan_to_num(np.fromfile(f'{F}/x.f32', np.float32).reshape(N, D)); Y = np.fromfile(f'{F}/y.u8', np.uint8); S = np.zeros(N, int); HELD = np.zeros(N, bool); near = np.zeros(N, np.float32)
for m in L:
    a, n = m['at'], m['len']; S[a:a + n] = m['set']; HELD[a:a + n] = m['held']; y = Y[a:a + n]
    for i in np.where(y[1:] != y[:-1])[0] + 1: near[a + max(0, i - 2):a + min(n, i + 2)] = 1
KIND = {'both': (77, (72, 20)), 'pose': (43, (48, 16))}
def learn(kind, idx, seed, ep=26, lr=2e-3, wd=2e-3):
    """단단한 자리(바뀌는 앞뒤 두 장)를 더 무겁게, 특징에 잔잡음을 섞어 배운다."""
    d, H = KIND[kind]; mu, sd = X[idx, :d].mean(0), X[idx, :d].std(0) + 1e-3; Z = (X[:, :d] - mu) / sd; r = np.random.default_rng(seed); sz = [d, *H, 1]; P = [r.normal(0, np.sqrt(1.6 / a), (a, b)).astype(np.float32) for a, b in zip(sz, sz[1:])] + [np.zeros(b, np.float32) for b in sz[1:]]; K = len(sz) - 1; m = [np.zeros_like(p) for p in P]; v = [np.zeros_like(p) for p in P]; t = 0; steps = ep * (len(idx) // 256)
    for _ in range(ep):
        q = r.permutation(idx)
        for k in range(0, len(idx) - 255, 256):
            j = q[k:k + 256]; h = [Z[j] + r.normal(0, 0.18, (256, d)).astype(np.float32)]
            for i in range(K): z = h[-1] @ P[i] + P[K + i]; h.append(np.tanh(z) if i < K - 1 else z)
            g = ((1 / (1 + np.exp(-h[-1][:, 0])) - (Y[j] * 0.96 + 0.02)) * (1 + 2.2 * near[j]) / 256)[:, None].astype(np.float32); G = [None] * (2 * K)
            for i in range(K - 1, -1, -1):
                G[i] = h[i].T @ g + wd / 256 * P[i]; G[K + i] = g.sum(0)
                if i: g = (g @ P[i].T) * (1 - h[i] ** 2)
            t += 1; a = lr * 0.5 * (1 + np.cos(np.pi * t / steps)) + 1e-5
            for i, (p, e) in enumerate(zip(P, G)): m[i] = 0.9 * m[i] + 0.1 * e; v[i] = 0.999 * v[i] + 0.001 * e * e; p -= (a * (m[i] / (1 - 0.9 ** t)) / (np.sqrt(v[i] / (1 - 0.999 ** t)) + 1e-8)).astype(np.float32)
    return mu, sd, P[:K], P[K:]
def run(net, x):
    mu, sd, W, B = net; h = (x[:, :len(mu)] - mu) / sd
    for i in range(len(W)): h = h @ W[i] + B[i]; h = np.tanh(h) if i < len(W) - 1 else h
    return h[:, 0]
def fold(a): kind, s = a; tr = np.where((S != s) & (Y < 2))[0]; te = np.where(S == s)[0]; return te, sum(run(learn(kind, tr, k), X[te]) for k in range(2)) / 2
def full(a): kind, seed = a; return learn(kind, np.where(~HELD & (Y < 2))[0], seed)
if __name__ == '__main__':
    with ProcessPoolExecutor(4) as ex:
        if 'loo' in sys.argv:
            for kind in KIND:
                o = np.zeros(N, np.float32)
                for te, z in ex.map(fold, [(kind, s) for s in sorted(set(S))]): o[te] = z
                o.tofile(f'{F}/loo_{kind}.f32'); print(kind, '끝')
        else:
            out = []
            for kind, name in (('both', 'BOTH'), ('pose', 'POSE')):
                nets = list(ex.map(full, [(kind, s) for s in range(3)])); mu, sd = nets[0][0], nets[0][1]; q, scale = [], []
                def put(a): a = np.asarray(a, np.float32).ravel(); s = float(np.abs(a).max()) or 1.0; scale.append(float(f'{s:.6g}')); q.append(np.round(a / scale[-1] * 32767).clip(-32767, 32767).astype('<i2'))
                put(mu); put(sd)
                for _, _, W, B in nets:
                    for w, b in zip(W, B): put(w); put(b)
                sz = [KIND[kind][0], *KIND[kind][1], 1]; out.append(f"export const {name} = {{ sizes: {json.dumps(sz)}, n: {len(nets)}, scale: {json.dumps(scale)}, q: '{base64.b64encode(np.concatenate(q).tobytes()).decode()}' }};")
            open(os.path.join(R, 'src/dance/feet.net.ts'), 'w').write('/** 디딤 찾기 신경망의 무게. tools/feet.py가 쓴다(손으로 고치지 않는다). */\n' + '\n'.join(out) + '\n'); print('src/dance/feet.net.ts', os.path.getsize(os.path.join(R, 'src/dance/feet.net.ts')) // 1024, 'KB')
