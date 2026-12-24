/* 안내서의 찾기, 갈래 고르기, 하기 전 보기, 지금 장 표시 */
(() => {
  const $ = (s, r = document) => [...r.querySelectorAll(s)], was = JSON.parse(document.getElementById('was').textContent);
  const q = document.getElementById('q'), cnt = document.getElementById('cnt'), techs = $('.tech'), chips = $('.chips button'); let g = '';
  const plain = s => s.toLowerCase().normalize('NFC').replace(/[\s·\-_/,.()]/g, '');
  const words = new Map(techs.map(t => [t, plain(t.dataset.w)]));
  const sift = () => { const l = q.value.split(/\s+/).map(plain).filter(Boolean); let n = 0; for (const t of techs) { const ok = (l.length || !g || t.dataset.g === g || (g === 'D04' && t.dataset.g === 'X01')) && l.every(w => words.get(t).includes(w)); t.hidden = !ok; if (ok) n++; } cnt.textContent = n ? `${n}가지` : '찾는 기법이 없습니다. 다른 말로 찾아보세요.'; };
  q.addEventListener('input', sift);
  for (const c of chips) c.addEventListener('click', () => { g = c.dataset.g; q.value = ''; for (const z of chips) z.setAttribute('aria-pressed', String(z === c)); sift(); });
  /* 하기 전 그림은 여러 기법이 함께 쓰므로 한 번만 담아 두고 바꿔 끼운다 */
  document.addEventListener('click', e => { const b = e.target.closest?.('button[data-was]'); if (!b) return; const i = b.parentElement.querySelector('img'), on = b.getAttribute('aria-pressed') !== 'true'; i.dataset.now ??= i.src; i.src = on ? was[b.dataset.was] : i.dataset.now; b.setAttribute('aria-pressed', String(on)); b.textContent = on ? '한 뒤 보기' : '하기 전 보기'; });
  /* 표현에서 기법으로 건너오면 그 기법을 펼친다 */
  const open = () => { const t = location.hash && document.getElementById(decodeURIComponent(location.hash.slice(1))); if (t?.classList.contains('tech')) { g = ''; q.value = ''; for (const z of chips) z.setAttribute('aria-pressed', String(!z.dataset.g)); sift(); t.open = true; t.scrollIntoView({ block: 'center' }); } };
  addEventListener('hashchange', open); open();
  const nav = new Map($('nav a').map(a => [a.hash.slice(1), a]));
  const see = new IntersectionObserver(l => { for (const x of l) if (x.isIntersecting) { for (const a of nav.values()) a.removeAttribute('aria-current'); nav.get(x.target.id)?.setAttribute('aria-current', 'true'); } }, { rootMargin: '-20% 0px -70% 0px' });
  for (const s of $('main > section')) see.observe(s);
})();
