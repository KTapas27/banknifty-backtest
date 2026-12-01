"""Static HTML dashboard for backtest runs (Quantman-style, dark, no interaction).

Sections: run summary (equity curve + stat cards), transactions analytics
(trade type, day-of-week entry/exit, monthly P&L heatmap), full transactions
table in the user's Quantman CSV column format. Also writes a matching .csv.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path

from .portfolio import Leg

GREEN, RED, TEAL, AMBER = "#35c46a", "#e05252", "#2b9aa8", "#e8a33d"


@dataclass
class CycleResult:
    label: str                     # e.g. "Jan 2024"
    legs: list[Leg] = field(default_factory=list)
    fees: float = 0.0
    base: float = 0.0              # position cost (margin est.) -- the user's % denominator

    @property
    def gross(self) -> float:
        return sum(l.realized() for l in self.legs)

    @property
    def net(self) -> float:
        return self.gross - self.fees

    @property
    def pct(self) -> float:
        return 100.0 * self.net / self.base if self.base else 0.0


def _instrument_name(leg: Leg) -> str:
    e = leg.instrument.expiry
    return f"BANKNIFTY{e.strftime('%d%b%y').upper()}{leg.instrument.strike}{leg.instrument.opt_type}"


def _fmt(x: float) -> str:
    return f"{x:,.1f}".rstrip("0").rstrip(".")


def write_transactions_csv(cycles: list[CycleResult], path: str | Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    cum = 0.0
    with open(path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["Transaction", "Instrument", "Qty", "Entry", "Entry Price", "Entry Time",
                    "Exit", "Exit Price", "Exit Time", "Profit", "Cumulative Profit"])
        for i, c in enumerate(cycles, 1):
            cum += c.gross
            for l in c.legs:
                w.writerow([i, _instrument_name(l), l.qty, l.side, l.entry_price,
                            l.entry_ts.strftime("%d %b %Y %H:%M:%S"),
                            "BUY" if l.side == "SELL" else "SELL", l.exit_price,
                            l.exit_ts.strftime("%d %b %Y %H:%M:%S"),
                            round(l.realized(), 2), round(cum, 2)])


def _stat(title: str, value: str, sub: str = "", color: str = "#e8eaed") -> str:
    return (f'<div class="card"><div class="k">{title}</div>'
            f'<div class="v" style="color:{color}">{value}</div>'
            f'<div class="s">{sub}</div></div>')


def _hbar(pos: float, neg: float, w: int = 220) -> str:
    tot = pos + neg
    pw = int(w * pos / tot) if tot else 0
    return (f'<div class="bar" style="width:{w}px">'
            f'<span style="width:{pw}px;background:{GREEN}"></span>'
            f'<span style="width:{w-pw}px;background:{RED}"></span></div>')


def _hitbar(hit: int, miss: int, w: int = 220) -> str:
    tot = hit + miss
    hw = int(w * hit / tot) if tot else 0
    return (f'<div class="bar" style="width:{w}px">'
            f'<span style="width:{hw}px;background:{TEAL}"></span>'
            f'<span style="width:{w-hw}px;background:{AMBER}"></span></div>')


def _equity_svg(cycles: list[CycleResult], width: int = 980, height: int = 260) -> str:
    xs, cum = [0.0], 0.0
    for c in cycles:
        cum += c.net
        xs.append(cum)
    lo, hi = min(min(xs), 0), max(max(xs), 0)
    span = (hi - lo) or 1.0
    px = lambda i: 40 + i * (width - 60) / max(len(xs) - 1, 1)
    py = lambda v: 20 + (hi - v) * (height - 50) / span
    pts = " ".join(f"{px(i):.1f},{py(v):.1f}" for i, v in enumerate(xs))
    y0 = py(0)
    area = f"M {px(0):.1f},{y0:.1f} L {pts.replace(' ', ' L ')} L {px(len(xs)-1):.1f},{y0:.1f} Z"
    labels = "".join(f'<text x="{px(i+1):.0f}" y="{height-8}" class="ax" text-anchor="middle">{c.label.split()[0]}</text>'
                     for i, c in enumerate(cycles))
    gl = "".join(f'<line x1="40" x2="{width-20}" y1="{py(v):.0f}" y2="{py(v):.0f}" class="grid"/>'
                 f'<text x="34" y="{py(v)+4:.0f}" class="ax" text-anchor="end">{v/1000:.0f}k</text>'
                 for v in (lo, lo/2, 0, hi/2, hi) if hi > lo)
    return (f'<svg viewBox="0 0 {width} {height}" style="width:100%">'
            f'<defs><clipPath id="above"><rect x="0" y="0" width="{width}" height="{y0:.1f}"/></clipPath>'
            f'<clipPath id="below"><rect x="0" y="{y0:.1f}" width="{width}" height="{height-y0:.1f}"/></clipPath></defs>'
            f'{gl}'
            f'<path d="{area}" fill="{GREEN}" opacity="0.18" clip-path="url(#above)"/>'
            f'<path d="{area}" fill="{RED}" opacity="0.22" clip-path="url(#below)"/>'
            f'<polyline points="{pts}" fill="none" stroke="{GREEN}" stroke-width="2.5"/>'
            f'<line x1="40" x2="{width-20}" y1="{y0:.1f}" y2="{y0:.1f}" stroke="#5b5e66" stroke-width="1"/>'
            f'{labels}</svg>')


def _comparison_html(series: list[tuple[str, dict[str, float]]]) -> str:
    """Multi-column comparison: each series is (name, {month -> gain%})."""
    months = [m for m in ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug",
                          "Sep", "Oct", "Nov", "Dec") if any(m in d for _, d in series)]
    head = "".join(f'<th class="num">{name}</th>' for name, _ in series)
    rows = ""
    for m in months:
        cells = ""
        for _, d in series:
            v = d.get(m)
            cells += ('<td class="num">—</td>' if v is None else
                      f'<td class="num" style="color:{GREEN if v > 0 else RED}">{v:+.1f}%</td>')
        rows += f'<tr><td class="lbl">{m}</td>{cells}</tr>'
    totals = ""
    for _, d in series:
        t = sum(d.values())
        totals += f'<td class="num"><b style="color:{GREEN if t > 0 else RED}">{t:+.1f}%</b></td>'
    rows += f'<tr style="border-top:1px solid #2a2e36"><td class="lbl"><b>Total</b></td>{totals}</tr>'
    return f"""<div class="panel"><h2 style="margin-top:0">Manual vs python — all runs (gain% on position cost)</h2>
<table class="an"><tr><th></th>{head}</tr>{rows}</table></div>"""


def render(cycles: list[CycleResult], path: str | Path, *, title: str,
           capital: float, lot_size: int, entry_time: str,
           csv_path: str | Path | None = None,
           comparison: list[tuple[str, dict[str, float]]] | None = None) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if csv_path:
        write_transactions_csv(cycles, csv_path)

    nets = [c.net for c in cycles]
    pcts = [c.pct for c in cycles]
    total_pct = sum(pcts)
    wins = [n for n in nets if n > 0]
    losses = [n for n in nets if n <= 0]
    total_net, total_fees = sum(nets), sum(c.fees for c in cycles)
    cum, peak, mdd = 0.0, 0.0, 0.0
    streak = w_st = l_st = 0
    prev_sign = 0
    for n in nets:
        cum += n
        peak = max(peak, cum)
        mdd = max(mdd, peak - cum)
        sign = 1 if n > 0 else -1
        streak = streak + 1 if sign == prev_sign else 1
        prev_sign = sign
        if sign > 0:
            w_st = max(w_st, streak)
        else:
            l_st = max(l_st, streak)

    # trade-type + day-of-week analytics off individual legs
    types: dict[str, dict[str, float]] = {}
    dow_e: dict[str, dict[str, float]] = {}
    dow_x: dict[str, dict[str, float]] = {}
    for c in cycles:
        for l in c.legs:
            tname = f"{'Call' if l.instrument.opt_type=='CE' else 'Put'} option {'short' if l.side=='SELL' else 'long'}"
            for store, key in ((types, tname),
                               (dow_e, l.entry_ts.strftime("%A")),
                               (dow_x, l.exit_ts.strftime("%A"))):
                d = store.setdefault(key, {"hit": 0, "miss": 0, "profit": 0.0, "loss": 0.0})
                p = l.realized()
                d["hit" if p > 0 else "miss"] += 1
                d["profit" if p > 0 else "loss"] += p

    def _rows(store: dict) -> str:
        out = ""
        for k, d in store.items():
            out += (f'<tr><td class="lbl">{k}</td>'
                    f'<td><span class="mini">Hit {d["hit"]}</span>{_hitbar(d["hit"], d["miss"])}'
                    f'<span class="mini am">Miss {d["miss"]}</span></td>'
                    f'<td><span class="mini gr">₹{_fmt(d["profit"])}</span>{_hbar(d["profit"], -d["loss"])}'
                    f'<span class="mini rd">-₹{_fmt(-d["loss"])}</span></td></tr>')
        return out

    months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    bym = {c.label.split()[0]: c for c in cycles}
    mmax = max((abs(c.net) for c in cycles), default=1) or 1
    heat = ""
    for m in months:
        c = bym.get(m)
        if c is None:
            heat += f'<div class="cell" style="background:#22252c"><span>{m}</span></div>'
        else:
            a = 0.25 + 0.6 * abs(c.net) / mmax
            bg = f"rgba(53,196,106,{a:.2f})" if c.net > 0 else f"rgba(224,82,82,{a:.2f})"
            heat += (f'<div class="cell" style="background:{bg}"><span>{m}</span>'
                     f'<b>{c.net/1000:+.1f}k</b><i>{c.pct:+.1f}%</i></div>')

    tx_rows, cum2 = "", 0.0
    for i, c in enumerate(cycles, 1):
        cum2 += c.gross
        for l in c.legs:
            p = l.realized()
            tx_rows += (f'<tr><td>{i}</td><td class="mono">{_instrument_name(l)}</td><td>{l.qty}</td>'
                        f'<td>{l.side}</td><td>{_fmt(l.entry_price)}</td>'
                        f'<td>{l.entry_ts.strftime("%d %b %Y %H:%M")}</td>'
                        f'<td>{"BUY" if l.side=="SELL" else "SELL"}</td><td>{_fmt(l.exit_price)}</td>'
                        f'<td>{l.exit_ts.strftime("%d %b %Y %H:%M")}</td>'
                        f'<td style="color:{GREEN if p>0 else RED}">{p:,.0f}</td>'
                        f'<td>{cum2:,.0f}</td></tr>')

    html = f"""<!doctype html><html><head><meta charset="utf-8"><title>{title}</title><style>
body{{background:#131519;color:#e8eaed;font-family:-apple-system,'Segoe UI',sans-serif;margin:0;padding:24px}}
h1{{font-size:20px;font-weight:600;margin:0 0 4px}} h2{{font-size:15px;font-weight:600;margin:26px 0 12px;color:#c8cbd2}}
.sub{{color:#8a8f99;font-size:13px;margin-bottom:20px}}
.panel{{background:#1a1d23;border:1px solid #2a2e36;border-radius:12px;padding:18px 20px;margin-bottom:18px}}
.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px}}
.card{{background:#1f232b;border-radius:10px;padding:12px 14px}}
.k{{color:#8a8f99;font-size:12px}} .v{{font-size:20px;font-weight:600;margin-top:4px}} .s{{color:#6d727c;font-size:11.5px;margin-top:2px}}
table.an{{border-collapse:collapse}} table.an td{{padding:7px 12px;vertical-align:middle;font-size:13px}}
.lbl{{color:#aab0ba;min-width:130px}}
.bar{{display:inline-block;height:8px;border-radius:4px;overflow:hidden;vertical-align:middle;margin:0 8px}}
.bar span{{display:inline-block;height:8px;float:left}}
.mini{{font-size:12px;color:#c8cbd2}} .gr{{color:{GREEN}}} .rd{{color:{RED}}} .am{{color:{AMBER}}}
.heat{{display:grid;grid-template-columns:repeat(12,1fr);gap:6px}}
.cell{{border-radius:8px;height:68px;display:flex;flex-direction:column;align-items:center;justify-content:center}}
.cell span{{font-size:11px;color:#dfe2e8;opacity:.85}} .cell b{{font-size:12.5px;color:#fff}}
.cell i{{font-size:10.5px;font-style:normal;color:#f2f4f8;opacity:.85}}
.num{{text-align:right;font-variant-numeric:tabular-nums}}
.cbar{{display:inline-block;width:124px;height:8px;vertical-align:middle}}
.cbar span{{display:inline-block;height:8px;border-radius:4px}}
table.an th{{color:#8a8f99;font-weight:500;font-size:12px;padding:4px 12px}}
table.tx{{width:100%;border-collapse:collapse;font-size:12.5px}}
table.tx th{{text-align:left;color:#8a8f99;font-weight:500;padding:8px 10px;border-bottom:1px solid #2a2e36;position:sticky;top:0;background:#1a1d23}}
table.tx td{{padding:7px 10px;border-bottom:1px solid #22252c}}
.mono{{font-family:ui-monospace,Menlo,monospace;font-size:12px}}
.grid{{stroke:#23262d;stroke-width:1}} .ax{{fill:#6d727c;font-size:11px}}
.cols{{display:grid;grid-template-columns:1fr 1fr;gap:18px}}
</style></head><body>
<h1>{title}</h1>
<div class="sub">lot size {lot_size} · entry {entry_time} · {len(cycles)} cycles · % = gain on position cost (margin est. ≈ 14.5% of one-side notional) · fees included in net</div>

<div class="panel"><h2 style="margin-top:0">Run summary</h2>{_equity_svg(cycles)}
<div class="cards" style="margin-top:14px">
{_stat("Net P&amp;L", f"₹{total_net:,.0f}", f"{total_pct:+.1f}% (sum of monthly % on position cost)", GREEN if total_net>0 else RED)}
{_stat("Winning probability", f"{100*len(wins)/max(len(nets),1):.0f}%", f"win:loss {len(wins)}:{len(losses)}")}
{_stat("Avg profit / avg loss", f"₹{(sum(wins)/len(wins) if wins else 0):,.0f} ({(sum(p for p in pcts if p>0)/max(len([p for p in pcts if p>0]),1)):+.1f}%)", f"avg loss ₹{(sum(losses)/len(losses) if losses else 0):,.0f} ({(sum(p for p in pcts if p<=0)/max(len([p for p in pcts if p<=0]),1)):+.1f}%)")}
{_stat("Max profit / max loss", f"₹{max(nets, default=0):,.0f} ({max(pcts, default=0):+.1f}%)", f"max loss ₹{min(nets, default=0):,.0f} ({min(pcts, default=0):+.1f}%)")}
{_stat("Win / loss streak", f"{w_st} / {l_st}")}
{_stat("Max drawdown", f"₹{mdd:,.0f}", "on cycle-close equity")}
{_stat("Fees paid", f"₹{total_fees:,.0f}", "brokerage+STT+txn+GST+stamp")}
</div></div>

<div class="panel"><h2 style="margin-top:0">Transactions analytics</h2>
<div class="cols">
<div><h2>Trade type</h2><table class="an">{_rows(types)}</table></div>
<div><h2>Monthly P&amp;L</h2><div class="heat">{heat}</div></div>
</div>
<div class="cols" style="margin-top:8px">
<div><h2>Day of week — entry</h2><table class="an">{_rows(dow_e)}</table></div>
<div><h2>Day of week — exit</h2><table class="an">{_rows(dow_x)}</table></div>
</div></div>

{_comparison_html(comparison) if comparison else ""}

<div class="panel"><h2 style="margin-top:0">Transactions</h2>
<table class="tx"><tr><th>#</th><th>Instrument</th><th>Qty</th><th>Entry</th><th>Entry price</th><th>Entry time</th>
<th>Exit</th><th>Exit price</th><th>Exit time</th><th>Profit</th><th>Cumulative</th></tr>
{tx_rows}</table></div>
</body></html>"""
    path.write_text(html)
    return path
