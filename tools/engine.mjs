// 러스트 엔진을 wasm으로 묶어 src/wasm/engine.wasm에 둔다. cargo가 없으면 저장소에 든 파일을 그대로 쓴다.
import { execFileSync, spawnSync } from 'node:child_process'; import { copyFileSync, existsSync, mkdirSync, readFileSync, statSync, readdirSync } from 'node:fs'; import { join, dirname } from 'node:path'; import { fileURLToPath } from 'node:url'; import { homedir } from 'node:os';
const root = join(dirname(fileURLToPath(import.meta.url)), '..'), dst = join(root, 'src/wasm/engine.wasm'); mkdirSync(dirname(dst), { recursive: true });
const cargo = [join(homedir(), '.cargo/bin/cargo'), 'cargo'].find(c => spawnSync(c, ['--version']).status === 0);
const src = join(root, 'engine/src'), newest = Math.max(...readdirSync(src).map(f => statSync(join(src, f)).mtimeMs));
if (!cargo) { if (!existsSync(dst)) throw new Error('러스트가 없고 미리 만든 engine.wasm도 없습니다'); console.log('cargo 없음: 저장소의 engine.wasm 사용'); }
else if (!existsSync(dst) || statSync(dst).mtimeMs < newest || process.argv.includes('--force')) { execFileSync(cargo, ['build', '--release', '--target', 'wasm32-unknown-unknown', '--lib', '-q'], { cwd: join(root, 'engine'), stdio: 'inherit' }); copyFileSync(join(root, 'engine/target/wasm32-unknown-unknown/release/eight_engine.wasm'), dst); console.log(`engine.wasm ${(readFileSync(dst).length / 1024).toFixed(0)} KB`); }
