// 인물 분석 모델 받기: node tools/models.mjs [--all]  (Apache-2.0, MediaPipe 공개 모델)
// 받은 파일은 assets/models에 두고 크기와 SHA-256을 확인한다. 저장소에는 넣지 않는다.
// 영역 모델(parts)만 tools/half.py로 float16으로 줄인 것을 저장소에 넣어 두었다. 지우고 받으면 원본으로도 똑같이 돈다.
import { createHash } from 'node:crypto'; import { cpSync, existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'; import { dirname, join } from 'node:path'; import { fileURLToPath } from 'node:url'; import { execFileSync } from 'node:child_process';
const root = dirname(dirname(fileURLToPath(import.meta.url))), dir = join(root, 'assets/models'), B = 'https://storage.googleapis.com/mediapipe-models/'; mkdirSync(dir, { recursive: true });
export const MODELS = {
  'detect.tflite': ['object_detector/efficientdet_lite0/int8/1/efficientdet_lite0.tflite', 1],
  'pose.task': ['pose_landmarker/pose_landmarker_full/float16/1/pose_landmarker_full.task', 1],
  'parts.tflite': ['image_segmenter/selfie_multiclass_256x256/float32/latest/selfie_multiclass_256x256.tflite', 1],
  'detect2.tflite': ['object_detector/efficientdet_lite2/int8/1/efficientdet_lite2.tflite', 0],
  'pose_lite.task': ['pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task', 0],
  'deeplab.tflite': ['image_segmenter/deeplab_v3/float32/1/deeplab_v3.tflite', 0],
  'selfie.tflite': ['image_segmenter/selfie_segmenter/float16/1/selfie_segmenter.tflite', 0],
  'face.task': ['face_landmarker/face_landmarker/float16/1/face_landmarker.task', 0],
};
const lock = join(root, 'tools/models.lock.json'), L = existsSync(lock) ? JSON.parse(readFileSync(lock, 'utf8')) : {}, all = process.argv.includes('--all'); const sha = b => createHash('sha256').update(b).digest('hex');
await Promise.all(Object.entries(MODELS).filter(([, m]) => m[1] || all).map(async ([n, [u, keep]]) => { const p = join(keep ? dir : join(root, 'models'), n); mkdirSync(dirname(p), { recursive: true }); if (existsSync(p) && L[n] && [L[n].sha256, L[n].half?.sha256].includes(sha(readFileSync(p)))) return; execFileSync('curl', ['-sSfL', '--retry', '3', '-o', p, B + u]); const b = readFileSync(p), h = sha(b); if (L[n] && L[n].sha256 !== h) throw new Error(`${n}: 받은 파일이 기록과 다릅니다`); L[n] = { ...L[n], url: B + u, bytes: b.length, sha256: h }; console.log(`${n} ${(b.length / 1048576).toFixed(2)}MB`); }));
writeFileSync(lock, JSON.stringify(Object.fromEntries(Object.entries(L).sort()), null, 1) + '\n'); for (const f of ['vision_wasm_internal.js', 'vision_wasm_internal.wasm']) cpSync(join(root, 'node_modules/@mediapipe/tasks-vision/wasm', f), join(dir, f)); console.log('인물 분석 모델 준비 끝');
