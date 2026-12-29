/** 오래 걸리는 계산 사이에 다른 일이 끼어들 틈을 준다. 소리 작업자가 뒷일을 하느라 내보낼 소리를 놓치지 않게 한다. */
type Go = () => void; let put: ((f: Go) => void) | null = null;
const start = (): ((f: Go) => void) => { const im = (globalThis as any).setImmediate as ((f: Go) => void) | undefined; if (typeof im === 'function') return f => im(f); if (typeof MessageChannel === 'undefined') return f => { setTimeout(f, 0); }; /* setTimeout은 거듭 부르면 4ms씩 쉰다. 통로로 보내면 바로 돌아온다 */ const c = new MessageChannel(), q: Go[] = []; c.port1.onmessage = () => q.shift()?.(); return f => { q.push(f); c.port2.postMessage(0); }; };
/** 한 번 놓았다가 바로 이어서 한다 */
export const gap = (): Promise<void> => new Promise(z => (put ??= start())(z));
/** 부를 때마다 살펴서, ms 넘게 이어서 셈했으면 한 번 놓는다 */
export const breather = (ms = 6): (() => Promise<void> | undefined) => { let t = performance.now(); return () => (performance.now() - t < ms ? undefined : gap().then(() => { t = performance.now(); })); };
