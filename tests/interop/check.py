"""toEdl·toFcpxml·toOtio 결과를 OpenTimelineIO(업계 표준 라이브러리)와 그 어댑터로 읽어, 8COUNT 문서와 프레임까지 같은지 본다.
쓰는 법: python check.py <make.mjs가 만든 폴더>  (pip install OpenTimelineIO otio-cmx3600-adapter otio-fcpx-xml-adapter)"""
import json, sys, math
import opentimelineio as otio
from xml.etree import ElementTree as ET
from fractions import Fraction
D = sys.argv[1]; bad = 0; good = 0
def ok(c, m):
    global bad, good
    if c: good += 1
    else: bad += 1; print('  ✗', m)
def frames(t, fps): return round(t.rescaled_to(fps).value)
for key in ('30', '2997', '23976'):
    j = json.load(open(f'{D}/{key}.json')); fps = j['fps']
    # ── OTIO
    t = otio.adapters.read_from_file(f'{D}/{key}.otio'); vs, aus = list(t.video_tracks()), list(t.audio_tracks()); want = j['tracks']
    got = [x for x in list(t.tracks) if len(list(x.find_clips()))]
    ok(len(got) == len(want), f'{key} otio 트랙 수 {len(got)}/{len(want)}')
    for w, g in zip(want, got):
        cs = list(g.find_clips()); ok(len(cs) == len(w['clips']), f'{key} otio 클립 수')
        for a, b in zip(w['clips'], cs):
            r = b.range_in_parent(); ok(frames(r.start_time, fps) == a['from'] and frames(r.duration, fps) == a['len'], f"{key} otio 자리 {a['name']} {frames(r.start_time, fps)}+{frames(r.duration, fps)} ≠ {a['from']}+{a['len']}")
            ok(abs(b.source_range.start_time.to_seconds() - a['srcSec']) < 0.5 / fps, f"{key} otio 원본 시각 {b.source_range.start_time.to_seconds()} ≠ {a['srcSec']}")
            sp = [e.time_scalar for e in b.effects if isinstance(e, otio.schema.LinearTimeWarp)]; ok((sp or [1])[0] == a['v'], f'{key} otio 속도 {sp}')
    mk = list(t.tracks.markers); ok([frames(m.marked_range.start_time, fps) for m in mk] == [m['f'] for m in j['marks']], f'{key} otio 표시')
    ok(len([x for t2 in t.tracks for x in t2 if isinstance(x, otio.schema.Transition)]) == 1, f'{key} otio 디졸브')
    # ── EDL
    e = otio.adapters.read_from_file(f'{D}/{key}.edl', adapter_name='cmx_3600', rate=round(fps) if not j['drop'] else fps)
    prog = next(x for x in want if x['role'] == 'program'); ev = list(e.video_tracks())[0]; cs = list(ev.find_clips()); ok(len(cs) == len(prog['clips']), f'{key} edl 영상 클립 수 {len(cs)}')
    R = round(fps) if not j['drop'] else fps
    ok(len([x for x in ev if isinstance(x, otio.schema.Transition)]) == 1, f'{key} edl 디졸브')
    for a, b in zip(prog['clips'], cs):
        ok(b.name == a['name'], f'{key} edl 이름 {b.name}')
        s = frames(b.source_range.start_time, R); ok(abs(s - (a['src'] + a['tc0'])) <= 0, f"{key} edl 원본 시작 {s} ≠ {a['src'] + a['tc0']}")
        sp = [x.time_scalar for x in b.effects if isinstance(x, otio.schema.LinearTimeWarp)]; ok(abs((sp or [1])[0] - a['v']) < 0.01, f'{key} edl 속도 {sp} ≠ {a["v"]}')
    ends = [frames(c.range_in_parent().end_time_exclusive(), R) for c in cs]; ok(ends[-1] == prog['clips'][-1]['from'] + prog['clips'][-1]['len'], f'{key} edl 끝 {ends}')
    # ── FCPXML: 표준 라이브러리로 열리고, 모든 시각이 프레임 격자 위의 유리수다
    raw = open(f'{D}/{key}.fcpxml', encoding='utf8').read(); root = ET.fromstring(raw.replace('<!DOCTYPE fcpxml>', '')); fd = Fraction(root.find('.//format').get('frameDuration')[:-1]); sec = lambda s: Fraction(s[:-1])
    ids = {x.get('id') for x in root.find('resources')}; spine = root.find('.//spine'); at = Fraction(0); n = 0
    ref = {x.get('id') for x in root.iter() if x.get('id')}; ok(all(x.get('ref') in ref for x in root.iter() if x.get('ref')), f'{key} fcpxml 없는 자료를 가리킴')
    clips = []
    for c in spine:
        if c.tag == 'transition':
            a, d = sec(c.get('offset')), sec(c.get('duration')); ok((a / fd).denominator == 1 and (d / fd).denominator == 1 and a <= at <= a + d, f'{key} fcpxml 디졸브 자리'); continue
        ok(sec(c.get('offset')) == at, f"{key} fcpxml 이어짐 {c.get('name')}"); d = sec(c.get('duration')); ok((d / fd).denominator == 1 and (at / fd).denominator == 1, f'{key} fcpxml 격자')
        if c.tag == 'asset-clip': w = prog['clips'][n]; n += 1; clips.append((c.get('name'), at / fd, d / fd)); ok(round(at / fd) == w['from'] and round(d / fd) == w['len'] and c.get('name') == w['name'], f'{key} fcpxml 클립 {n}')
        for k in c:  # 붙어 있는 클립·표시의 자리: 부모 자리 + (자기 자리 − 부모 시작)
            if k.tag in ('asset-clip', 'title', 'video'): clips.append((k.get('name'), (at + sec(k.get('offset')) - sec(c.get('start'))) / fd, sec(k.get('duration')) / fd))
            if k.tag in ('marker', 'chapter-marker'): m = (at + sec(k.get('start')) - sec(c.get('start'))) / fd; ok(any(m == z['f'] and k.get('value') == z['name'] for z in j['marks']), f'{key} fcpxml 표시 {m}')
        at += d
    ok(sorted(clips) == sorted((c['name'], Fraction(c['from']), Fraction(c['len'])) for w in want for c in w['clips']), f'{key} fcpxml 자리 {clips}'); ok(len([1 for x in root.iter() if x.tag in ('marker', 'chapter-marker')]) == len(j['marks']), f'{key} fcpxml 표시 수')
    f = otio.adapters.read_from_file(f'{D}/{key}.fcpxml'); tl = f if isinstance(f, otio.schema.Timeline) else next(x for x in f if isinstance(x, otio.schema.Timeline)); names = sorted(c.name for x in tl.tracks for c in x.find_clips()); ok(names == sorted(c['name'] for w in want for c in w['clips']), f'{key} fcpxml 읽은 클립 {names}')
    if key == '30':  # 이 어댑터는 정수 프레임률만 정확히 다룬다(29.97을 29로 자른다). 나머지는 위에서 분수로 직접 확인했다
        for x in tl.tracks:
            for c in x.find_clips():
                s0 = frames(c.transformed_time_range(c.trimmed_range(), tl.tracks).start_time, fps); ok(any(k['from'] == s0 and k['name'] == c.name for z in want for k in z['clips']), f'{key} fcpxml 자리 {c.name} {s0}')
print(f'확인 {good}개 맞음, {bad}개 어긋남'); sys.exit(1 if bad else 0)
