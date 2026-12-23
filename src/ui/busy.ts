/** 오래 걸리는 일은 한 번에 하나만 시킨다. */
import { signal } from '@preact/signals'; export const busy = signal<string | null>(null), go = (k: string, f: () => Promise<unknown>): void => { if (busy.peek()) return; busy.value = k; void f().finally(() => { busy.value = null; }); };
