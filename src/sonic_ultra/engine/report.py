"""The improvement report: measured values only, no invented quality score.

``build_report`` returns plain data (also written as JSON); ``to_html`` renders
it as one self-contained page that can be opened without a network connection.
"""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime
from html import escape
from pathlib import Path
from typing import Any

import numpy as np

from .. import APP_NAME, __version__
from ..analysis.analyzer import Analysis
from ..i18n import language, reason, tr
from .enhancer import EnhanceResult
from .pipeline import ORDER


def noise_floor(a: Analysis) -> float | None:
    """Noise floor in LUFS, or None when the music never uncovers one."""
    return a.noise.level_lufs if a.noise.confidence > 0.35 else None


def metrics(a: Analysis) -> dict[str, float | None]:
    return {
        "integrated": a.loudness.integrated,
        "short_term": a.loudness.max_short_term,
        "lra": a.loudness.lra,
        "true_peak": a.true_peak_max,
        "plr": a.dynamics.plr,
        "dr": a.dynamics.dr,
        "noise": noise_floor(a),
        "clipping": float(a.clipping.runs),
        "clicks": float(a.clicks.count),
        "correlation": a.stereo.correlation,
        "mono_loss": a.stereo.mono_loss_db,
        "balance": a.stereo.balance_db,
        "harshness": a.tone.harshness_p90,
        "attack": a.dynamics.attack_contrast_db,
    }


UNITS = {
    "integrated": "LUFS", "short_term": "LUFS", "lra": "LU", "true_peak": "dBTP", "plr": "dB", "dr": "dB", "noise": "LUFS",
    "clipping": "", "clicks": "", "correlation": "", "mono_loss": "dB", "balance": "dB", "harshness": "dB", "attack": "dB",
}  # fmt: skip
WHOLE = {"clipping", "clicks", "dr"}
PLAIN = {"correlation"}


def _digits(key: str) -> int:
    return 2 if key in PLAIN else 0 if key in WHOLE else 1


def fmt(key: str, v: float | None) -> str:
    if v is None:
        return tr("value.noise_hidden")
    d = _digits(key)
    return f"{round(v, d) + 0.0:.{d}f} {UNITS[key]}".strip()  # "+ 0.0" turns -0.0 into 0.0


def fmt_change(key: str, x: float | None, y: float | None) -> str:
    if x is None or y is None:
        return ""
    d = _digits(key)
    v = round(y - x, d) + 0.0
    return f"{v:+.{d}f}" if v else f"{0:.{d}f}"


def build_report(r: EnhanceResult, name: str = "", export: Any = None) -> dict:
    a, b = r.before, r.after
    shift = a.loudness.integrated - b.loudness.integrated  # aligns the enhanced curves
    step = max(1, a.loudness.short_term.size // 600)
    st_a, st_b = a.loudness.short_term[::step], b.loudness.short_term[::step]
    n = min(st_a.size, st_b.size)
    plan = r.plan
    return {
        "app": APP_NAME, "version": __version__, "created": datetime.now().astimezone().isoformat(timespec="seconds"),
        "file": name or (a.info.name if a.info else ""),
        "format": _format(a), "duration": a.duration,
        "preset": plan.preset, "intensity": plan.intensity,
        "no_action": r.no_action, "target_lufs": plan.target_lufs,
        "match": {"original_db": r.gain_original, "enhanced_db": r.gain_enhanced},
        "before": metrics(a), "after": metrics(b),
        "generated_db": r.generated_db,
        "notes": [reason(n) for n in plan.notes],
        "limiter_max_gr": r.meters.get("limiter.max_gr", 0.0),
        "modules": [
            {
                "key": k, "active": plan.effective(k) > 0 and not m.idle, "applied": plan.effective(k), "safe_limit": plan.limit(k),
                "reasons": [reason(q) for q in m.reasons], "off_reason": reason(("skip.idle", {}) if m.idle and plan.effective(k) > 0 else m.disabled_reason),
            }
            for k, m in ((k, plan.modules[k]) for k in ORDER)
        ],
        "limits": [asdict(f) for f in r.findings if f.limiting],
        "adjustments": [{"module": k, "strength": s, "check": c} for k, s, c in r.adjustments],
        "checks": [
            {"key": c.key, "passed": bool(c.passed), "value": c.value, "limit": c.limit, "unit": c.unit}
            for c in (r.verification.checks if r.verification else [])
        ],
        "spectrum": {
            "freqs": a.tone.third_freqs.tolist(),
            "before": a.tone.third_db.tolist(),
            "after": (b.tone.third_db + shift).tolist(),
        },
        "loudness": {
            "seconds": (np.arange(n) * step / 10).tolist(),
            "before": st_a[:n].tolist(), "after": (st_b[:n] + shift).tolist(),
        },
        "sections": [{"start": s.start, "end": s.end, "label": s.label} for s in a.sections],
        "export": asdict(export) if export is not None else None,
    }  # fmt: skip


def _format(a: Analysis) -> str:
    i = a.info
    if i is None:
        return f"{a.sr / 1000:g} kHz"
    depth = f" · {i.bit_depth} bit" if i.bit_depth else f" · {i.bitrate_bps / 1000:.0f} kbps"
    return f"{i.codec.upper()} · {a.sr / 1000:g} kHz{depth}"


def save_json(report: dict, path: Path) -> None:
    path.write_text(json.dumps(report, ensure_ascii=False, indent=1, allow_nan=False, default=float), "utf-8")


# --- HTML ------------------------------------------------------------------

W, H, L, R, T, B = 860, 300, 46, 16, 14, 30


def _ticks(lo: float, hi: float, n: int = 5) -> list[float]:
    raw = (hi - lo) / n
    mag = 10 ** np.floor(np.log10(raw))
    step = next(m * mag for m in (1, 2, 5, 10) if m * mag >= raw)
    return [float(v) for v in np.arange(np.ceil(lo / step) * step, hi + 1e-9, step)]


def _time_ticks(end: float) -> list[float]:
    step = next((s for s in (5, 10, 15, 30, 60, 120, 300, 600, 900, 1800) if end / s <= 9), 3600)
    return [float(v) for v in range(0, int(end) + 1, step)]


def _hz(f: float) -> str:
    return f"{f / 1000:g}k" if f >= 1000 else f"{f:.0f}"


def _mmss(s: float) -> str:
    return f"{int(s) // 60}:{int(s) % 60:02d}"


def _frame(sx, sy, xticks, yticks, unit) -> list[str]:
    out = [f'<text class="tick" x="{L + 6}" y="{T + 4}">{unit}</text>']
    for v in yticks:
        out.append(f'<line class="grid" x1="{L}" x2="{W - R}" y1="{sy(v):.1f}" y2="{sy(v):.1f}"/>')
        out.append(f'<text class="tick" x="{L - 8}" y="{sy(v) + 4:.1f}" text-anchor="end">{v:g}</text>')
    for v, label in xticks:
        out.append(f'<text class="tick" x="{sx(v):.1f}" y="{H - 8}" text-anchor="middle">{label}</text>')
    return out


def _line_chart(cid: str, xs, series, xfmt, xticks, log: bool, unit: str, title: str) -> str:
    xs = np.asarray(xs, float)
    data = [np.asarray(s, float) for _, s in series]
    top = max(float(d.max()) for d in data)
    keep = [np.maximum(d, top - 60) for d in data]  # below that is silence; it would flatten the plot
    lo, hi = min(float(d.min()) for d in keep) - 1, top + 2
    px = np.log2(xs) if log else xs
    x0, x1 = px[0], max(px[-1], px[0] + 1e-6)
    fx = lambda v: L + ((np.log2(v) if log else v) - x0) / (x1 - x0) * (W - L - R)  # noqa: E731
    fy = lambda v: T + (hi - v) / (hi - lo) * (H - T - B)  # noqa: E731
    body = _frame(fx, fy, [(v, t) for v, t in xticks if xs[0] <= v <= xs[-1]], _ticks(lo, hi), unit)
    for i, d in enumerate(keep):
        pts = " ".join(f"{fx(x):.1f},{fy(y):.1f}" for x, y in zip(xs, d, strict=True))
        body.append(f'<polyline class="s{i + 1}" points="{pts}"/>')
    body.append(f'<line class="cross" y1="{T}" y2="{H - B}"/>')
    payload = {"x": [round(float(fx(v)), 1) for v in xs], "label": [xfmt(v) for v in xs],
               "series": [{"name": n, "v": [round(float(q), 1) for q in d]} for (n, _), d in zip(series, data, strict=True)],
               "unit": unit}  # fmt: skip
    legend = "".join(f'<span class="key"><i class="k{i + 1}"></i>{escape(n)}</span>' for i, (n, _) in enumerate(series))
    return _figure(cid, title, legend, body, payload)


def _change_chart(cid: str, xs, change, title: str, unit: str) -> str:
    xs, change = np.asarray(xs, float), np.asarray(change, float)
    m = max(2.0, float(np.abs(change).max()) * 1.15)
    band = (W - L - R) / xs.size
    fx = lambda i: L + (i + 0.5) * band  # noqa: E731
    fy = lambda v: T + (m - v) / (2 * m) * (H - T - B)  # noqa: E731
    marks = {31, 63, 125, 250, 500, 1000, 2000, 4000, 8000, 16000}
    ticks = [(i, _hz(q)) for q in sorted(marks) for i in [int(np.argmin(np.abs(np.log2(xs / q))))] if abs(np.log2(xs[i] / q)) < 0.1]
    body = _frame(fx, fy, ticks, _ticks(-m, m, 4), unit)
    w = min(16.0, band - 2)
    for i, v in enumerate(change):
        y0, y1 = fy(0), fy(v)
        h, r = abs(y1 - y0), min(4.0, abs(y1 - y0), w / 2)
        if h < 0.6:
            continue
        x, s = fx(i) - w / 2, 1 if y1 < y0 else -1
        body.append(
            f'<path class="bar" d="M{x:.1f},{y0:.1f}V{y1 + s * r:.1f}Q{x:.1f},{y1:.1f} {x + r:.1f},{y1:.1f}'
            f'H{x + w - r:.1f}Q{x + w:.1f},{y1:.1f} {x + w:.1f},{y1 + s * r:.1f}V{y0:.1f}Z"/>'
        )
    body.append(f'<line class="axis" x1="{L}" x2="{W - R}" y1="{fy(0):.1f}" y2="{fy(0):.1f}"/>')
    body.append(f'<line class="cross" y1="{T}" y2="{H - B}"/>')
    payload = {"x": [round(fx(i), 1) for i in range(xs.size)], "label": [f"{_hz(round(q))} Hz" for q in xs], "unit": unit,
               "series": [{"name": title, "v": [round(float(v), 2) for v in change]}]}  # fmt: skip
    return _figure(cid, title, "", body, payload)


def _figure(cid: str, title: str, legend: str, body: list[str], payload: dict) -> str:
    head = "".join(f"<th>{escape(s['name'])}</th>" for s in payload["series"])
    every = max(1, len(payload["label"]) // 60)
    rows = "".join(
        f"<tr><td>{escape(t)}</td>" + "".join(f"<td>{s['v'][i]:.1f}</td>" for s in payload["series"]) + "</tr>"
        for i, t in enumerate(payload["label"]) if i % every == 0
    )  # fmt: skip
    data = json.dumps(payload, ensure_ascii=False).replace("<", "\\u003c")
    return (
        f'<figure class="card" id="{cid}"><figcaption>{escape(title)}<span class="legend">{legend}</span></figcaption>'
        f'<div class="plot"><svg viewBox="0 0 {W} {H}" role="img" tabindex="0" aria-label="{escape(title)}">{"".join(body)}</svg>'
        f'<div class="tip" hidden></div></div><script type="application/json">{data}</script>'
        f'<details><summary>{escape(tr("report.table"))}</summary><table class="num"><tr><th></th>{head}</tr>{rows}</table></details></figure>'
    )


def _num(v: float) -> str:
    return f"{round(v, 2) + 0.0:.2f}" if v % 1 else f"{v:.0f}"


def _metric_rows(rep: dict) -> str:
    rows = []
    for k, x in rep["before"].items():
        y = rep["after"][k]
        delta = "" if rep["no_action"] else fmt_change(k, x, y)
        after = "" if rep["no_action"] else escape(fmt(k, y))
        rows.append(f"<tr><td>{escape(tr('field.' + k))}</td><td>{escape(fmt(k, x))}</td><td>{after}</td><td>{delta}</td></tr>")
    return "".join(rows)


def to_html(rep: dict) -> str:
    t = tr
    parts: list[str] = []
    preset = t(f"preset.{rep['preset']}")
    if rep["no_action"]:
        parts.append(f'<p class="verdict">{escape(t("result.no_action"))}</p>')
    else:
        gain = rep["match"]["enhanced_db"] - rep["match"]["original_db"]
        parts.append(f'<p class="lead">{escape(t("report.match", gain=gain))}</p>')
        if rep["generated_db"] is not None:
            parts.append(f'<p class="lead">{escape(t("report.generated", level=rep["generated_db"]))}</p>')
    parts += [f'<p class="lead">{escape(n)}</p>' for n in rep["notes"]]
    head = f"<tr><th></th><th>{t('ab.original')}</th><th>{t('ab.enhanced')}</th><th>{t('report.change')}</th></tr>"
    parts.append(f'<section class="card"><h2>{t("report.measurements")}</h2><table class="num">{head}{_metric_rows(rep)}</table></section>')
    if not rep["no_action"]:
        sp, ld = rep["spectrum"], rep["loudness"]
        names = (t("ab.original"), t("ab.enhanced"))
        ft = [(f, _hz(f)) for f in (30, 60, 125, 250, 500, 1000, 2000, 4000, 8000, 16000)]
        parts.append(_line_chart("spectrum", sp["freqs"], [(names[0], sp["before"]), (names[1], sp["after"])],
                                 lambda f: f"{_hz(round(f))} Hz", ft, True, "dB", t("report.spectrum")))  # fmt: skip
        parts.append(_change_chart("change", sp["freqs"], np.array(sp["after"]) - np.array(sp["before"]), t("report.band_change"), "dB"))
        if len(ld["seconds"]) > 8:
            end = ld["seconds"][-1]
            tt = [(v, _mmss(v)) for v in _time_ticks(end)]
            parts.append(_line_chart("loudness", ld["seconds"], [(names[0], ld["before"]), (names[1], ld["after"])],
                                     _mmss, tt, False, "LUFS", t("report.loudness")))  # fmt: skip
    active = [m for m in rep["modules"] if m["active"]]
    if active:
        items = "".join(
            f"<li><b>{escape(t('module.' + m['key']))}</b>"
            + ("" if m["key"] == "mastering" else f'<span class="amount">{m["applied"] * 100:.0f}%</span>')
            + "".join(f"<p>{escape(q)}</p>" for q in m["reasons"]) + "</li>" for m in active
        )  # fmt: skip
        parts.append(f'<section class="card"><h2>{t("report.applied")}</h2><ul class="mods">{items}</ul></section>')
    idle = [m for m in rep["modules"] if not m["active"] and m["off_reason"]]
    if idle:
        items = "".join(f"<li><b>{escape(t('module.' + m['key']))}</b><p>{escape(m['off_reason'])}</p></li>" for m in idle)
        parts.append(f'<section class="card"><h2>{t("report.not_applied")}</h2><ul class="mods quiet">{items}</ul></section>')
    if rep["limits"] or rep["adjustments"]:
        rows = [t("report.limit_row", module=t("module." + q["module"]), pct=q["safe_max"] * 100, what=t("guard." + q["limiting"]))
                for q in rep["limits"]]  # fmt: skip
        rows += [t("report.adjust_row", module=t("module." + q["module"]), pct=q["strength"] * 100, what=t("guard." + q["check"]))
                 for q in rep["adjustments"]]  # fmt: skip
        parts.append(f'<section class="card"><h2>{t("report.limits")}</h2><ul class="mods">{"".join(f"<li>{escape(q)}</li>" for q in rows)}</ul></section>')
    if rep["checks"]:
        rows = "".join(
            f'<tr><td><span class="{"ok" if c["passed"] else "bad"}">{"✓" if c["passed"] else "!"} {t("report.pass") if c["passed"] else t("report.fail")}</span></td>'
            f"<td>{escape(t('check.' + c['key']))}</td><td>{_num(c['value'])} {c['unit']}</td><td>{_num(c['limit'])} {c['unit']}</td></tr>"
            for c in rep["checks"]
        )
        head = f"<tr><th></th><th></th><th>{t('report.value')}</th><th>{t('report.limit')}</th></tr>"
        parts.append(f'<section class="card"><h2>{t("report.checks")}</h2><table class="num wide">{head}{rows}</table></section>')
    meta = f"{preset} · {t('ui.intensity')} {rep['intensity'] * 100:.0f}% · {escape(rep['format'])} · {_mmss(rep['duration'])}"
    return _PAGE.format(
        lang=language(), title=escape(rep["file"] or APP_NAME), app=APP_NAME, heading=escape(t("report.title")), meta=meta,
        body="".join(parts), foot=escape(t("report.method")), version=f"{APP_NAME} {rep['version']} · {rep['created']}",
    )  # fmt: skip


def save_html(rep: dict, path: Path) -> None:
    path.write_text(to_html(rep), "utf-8")


_PAGE = """<!doctype html>
<html lang="{lang}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title} · {app}</title><style>
:root{{color-scheme:dark;--bg:#070b16;--surface:#0d1326;--line:#1e2743;--text:#eaf0ff;--dim:#97a3c0;--s1:#c98500;--s2:#3d8bff;--good:#0aac23;--bad:#f18a59}}
@media print{{:root{{color-scheme:light;--bg:#fff;--surface:#fff;--line:#d9deea;--text:#14192a;--dim:#55607a;--s1:#a86400;--s2:#1f6fd6;--good:#006c10;--bad:#b3261e}}}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--text);font:15px/1.65 Pretendard,"Apple SD Gothic Neo","Malgun Gothic","Noto Sans KR",system-ui,sans-serif;word-break:keep-all}}
main{{max-width:940px;margin:0 auto;padding:48px 20px 64px}}h1{{font-size:28px;line-height:1.3;margin:0 0 4px;overflow-wrap:anywhere}}h2{{font-size:17px;margin:0 0 14px}}
.kicker,.meta,footer{{color:var(--dim)}}.kicker{{margin:0 0 8px}}.meta{{margin:0 0 24px}}.lead{{margin:0 0 10px;max-width:70ch}}.verdict{{font-size:20px;margin:0 0 20px}}
.card{{background:var(--surface);border:1px solid var(--line);border-radius:14px;padding:22px;margin:22px 0;break-inside:avoid}}
figcaption{{display:flex;flex-wrap:wrap;gap:6px 18px;justify-content:space-between;font-weight:600;font-size:17px;margin-bottom:12px}}
.legend{{font-weight:400;font-size:13px;color:var(--dim)}}.key{{margin-left:16px;white-space:nowrap}}.key i{{display:inline-block;width:18px;height:2px;margin-right:6px;vertical-align:middle}}.k1{{background:var(--s1)}}.k2{{background:var(--s2)}}
.plot{{position:relative}}svg{{display:block;width:100%;height:auto;outline-offset:4px}}.grid{{stroke:var(--line)}}.axis{{stroke:var(--dim)}}.tick{{fill:var(--dim);font-size:12px}}
polyline{{fill:none;stroke-width:2;stroke-linejoin:round;stroke-linecap:round}}.s1{{stroke:var(--s1)}}.s2{{stroke:var(--s2)}}.bar{{fill:var(--s2)}}.cross{{stroke:var(--dim);visibility:hidden}}
.tip{{position:absolute;top:0;pointer-events:none;background:var(--bg);border:1px solid var(--line);border-radius:8px;padding:8px 12px;font-size:13px;white-space:nowrap}}.tip b{{font-size:14px}}.tip i{{display:inline-block;width:14px;height:2px;margin-right:6px;vertical-align:middle}}.tip span{{color:var(--dim);margin-left:6px}}
table{{border-collapse:collapse;width:100%}}td,th{{padding:7px 10px;text-align:left;border-bottom:1px solid var(--line);font-weight:400}}th{{color:var(--dim);font-size:13px}}.num td:not(:first-child),.num th:not(:first-child){{text-align:right;font-variant-numeric:tabular-nums}}.wide td:nth-child(2),.wide th:nth-child(2){{text-align:left}}
tr:last-child td{{border-bottom:0}}details{{margin-top:10px;color:var(--dim);font-size:13px}}summary{{cursor:pointer}}
.mods{{list-style:none;margin:0;padding:0}}.mods li{{padding:10px 0;border-bottom:1px solid var(--line)}}.mods li:last-child{{border:0}}.mods p{{margin:2px 0 0;color:var(--dim)}}.mods b{{font-weight:600}}.amount{{float:right;font-variant-numeric:tabular-nums}}
.ok{{color:var(--good)}}.bad{{color:var(--bad)}}.ok,.bad{{white-space:nowrap}}footer{{font-size:13px;margin-top:28px;max-width:80ch}}
</style></head><body><main><p class="kicker">{app} · {heading}</p><h1>{title}</h1><p class="meta">{meta}</p>{body}<footer><p>{foot}</p><p>{version}</p></footer></main>
<script>
for(const f of document.querySelectorAll("figure")){{const d=JSON.parse(f.querySelector("script").textContent),s=f.querySelector("svg"),t=f.querySelector(".tip"),c=f.querySelector(".cross");let k=-1;
const show=i=>{{k=Math.max(0,Math.min(d.x.length-1,i));c.setAttribute("x1",d.x[k]);c.setAttribute("x2",d.x[k]);c.style.visibility="visible";t.hidden=false;t.textContent="";
const h=document.createElement("div");h.textContent=d.label[k];t.append(h);d.series.forEach((q,j)=>{{const r=document.createElement("div"),i2=document.createElement("i"),b=document.createElement("b"),n=document.createElement("span");
i2.className=d.series.length>1?"k"+(j+1):"k2";b.textContent=q.v[k].toFixed(1)+" "+d.unit;n.textContent=d.series.length>1?q.name:"";r.append(i2,b,n);t.append(r)}});
const w=s.clientWidth,x=d.x[k]/{w}*w;t.style.left=(x+t.offsetWidth+16>w?x-t.offsetWidth-10:x+10)+"px"}};
const hide=()=>{{t.hidden=true;c.style.visibility="hidden"}};
s.addEventListener("pointermove",e=>{{const b=s.getBoundingClientRect(),x=(e.clientX-b.left)/b.width*{w};let m=0;d.x.forEach((v,i)=>{{if(Math.abs(v-x)<Math.abs(d.x[m]-x))m=i}});show(m)}});
s.addEventListener("pointerleave",hide);s.addEventListener("focus",()=>show(k<0?0:k));s.addEventListener("blur",hide);
s.addEventListener("keydown",e=>{{const g={{ArrowRight:1,ArrowLeft:-1}}[e.key];if(g){{show(k+g);e.preventDefault()}}}})}}
</script></body></html>
""".replace("{w}", str(W))
