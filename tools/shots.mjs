/** 안내서에 넣을 휴대폰 화면 그림: node tools/shots.mjs [--dir dist] → build/guide/shot/*.png */
import { copyFileSync, mkdirSync } from 'node:fs'; import { join } from 'node:path'; import { open, root } from '../tests/app/drive.mjs';
const i = process.argv.indexOf('--dir'), dir = join(root, i > 0 ? process.argv[i + 1] : 'dist'), out = join(root, 'build/guide/shot'); mkdirSync(out, { recursive: true });
const a = await open({ dir, gpu: 'webgl2', quiet: true, screen: 'phone' }), keep = async n => { await a.wait(500); copyFileSync(await a.shot(`guide-${n}`), join(out, `${n}.png`)); console.log(n); };
const panel = async (id, y = 0) => { await a.ev(id => { window.__eight.panel.value = id; }, id); await a.idle(); await a.wait(900); if (y) await a.ev(y => document.querySelector('.sheet .scroll')?.scrollTo(0, y), y); }, close = () => a.ev(() => { window.__eight.panel.value = null; });
await keep('home');
await a.pg.getByText('둘러보기').first().click(); await a.until(() => window.__eight.screen.value === 'edit' && window.__eight.doc.value.assets.length >= 5); await a.idle(); await a.wait(1500);
await a.ev(() => { const S = window.__eight; S.seek(2.6 * 254016000000); }); await a.idle(); await a.wait(1200);
await panel('auto'); const box = a.pg.locator('.sheet textarea, .sheet input[type=text], .sheet input:not([type])').first(); await box.fill('4박마다 잘라 주고 가운데 사람만 따라가 줘'); await a.pg.evaluate(() => document.activeElement?.blur()); await keep('auto');
await close(); await a.ev(() => { const S = window.__eight, q = S.seq.value, c = q.tracks.find(t => t.role === 'program').clips[0]; S.sel.value = [c.id]; }); await a.wait(700); await keep('edit');
await panel('find'); await a.pg.locator('.finder input').first().fill('네온'); await a.pg.evaluate(() => document.activeElement?.blur()); await keep('find');
await panel('export'); await keep('export'); await panel('practice'); await keep('practice');
if (a.errs.length) console.log('오류', a.errs.slice(0, 3)); await a.close();
