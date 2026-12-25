/** 맛보기 무대를 연다. 정의에 없는 조절값이나 뜻밖의 오류를 모두 실패로 본다. */
export const demo = async a => { await a.ev(() => { globalThis.__strict = true; }); await a.pg.getByText('둘러보기').first().click(); await a.until(() => window.__eight.screen.value === 'edit' && window.__eight.doc.value.assets.length >= 5, null, 60000); await a.idle(); };
