import { readFileSync } from 'node:fs';
import { Kernel } from '../../src/core/kernel.ts';
export const K = Kernel.openSync(readFileSync(new URL('../../src/wasm/engine.wasm', import.meta.url)));
