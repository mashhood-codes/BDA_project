"""Build the self-contained Plotly dashboard from actual pipeline outputs."""

import html
import json
import sys
from pathlib import Path

import plotly.graph_objects as go


out, destination = map(Path, sys.argv[1:])


def read(name):
    return json.loads((out / f"{name}.json").read_text(encoding="utf-8"))


def figure(trace, *, x_title="", y_title="", margin_left=56):
    plot = go.Figure(trace)
    plot.update_layout(
        height=280, template="plotly_white",
        font={"family": "Arial, sans-serif", "size": 12, "color": "#21334b"},
        margin={"l": margin_left, "r": 18, "t": 12, "b": 48},
        xaxis_title=x_title, yaxis_title=y_title, paper_bgcolor="white",
    )
    return plot


def card(title, caption, chart, bundled=False):
    return (
        f"<figure><h2>{html.escape(title)}</h2>"
        + chart.to_html(full_html=False, include_plotlyjs=bundled,
                        config={"displayModeBar": False, "responsive": True})
        + f"<figcaption>{html.escape(caption)}</figcaption></figure>"
    )


manifest = read("manifest")
quality = read("quality")
metrics = read("model_metrics")
segments = read("segments")
products = read("01_best_sellers")[:7]
monthly = [row for row in read("02_monthly_sales") if row["month"] != "2011-12"]
baskets = read("basket_rules")
rules = [
    row for row in baskets["rules"]
    if row["all_segments"] == 1 and row["enough_pairs"] and row["test_lift"] is not None
]
pairs = {}
for row in sorted(rules, key=lambda item: (-item["test_lift"], -item["pair_count"], item["lhs"], item["rhs"])):
    pair = tuple(sorted((row["lhs"], row["rhs"])))
    pairs.setdefault(pair, row)
rules = list(pairs.values())[:7]
teal, navy = "#147d77", "#245787"
top = products[0]
bars = list(reversed(products))
sales_fig = figure(go.Bar(
    x=[p["units"] for p in bars], y=[p["stock_code"] for p in bars],
    customdata=[p["description"] for p in bars], orientation="h", marker_color=teal,
    hovertemplate="%{customdata}<br>%{x:,} units<extra></extra>",
), x_title="Units sold")
peak = max(monthly, key=lambda row: row["sales_gbp"])
monthly_fig = figure(go.Scatter(
    x=[p["month"] for p in monthly], y=[p["sales_gbp"] for p in monthly],
    line={"color": navy, "width": 3}, mode="lines",
    hovertemplate="%{x}<br>£%{y:,.0f}<extra></extra>",
), y_title="Merchandise sales (GBP)")
highest = max(segments, key=lambda row: row["observed_repeat_rate"])
segment_fig = figure(go.Bar(
    x=[f'Segment {s["segment"]}' for s in segments],
    y=[s["observed_repeat_rate"] for s in segments],
    customdata=[s["customers"] for s in segments], marker_color=teal,
    hovertemplate="%{x}<br>%{y:.1%}<br>%{customdata:,} customers<extra></extra>",
), y_title="Observed 60-day repeat rate")
segment_fig.update_yaxes(tickformat=".0%", range=[0, 1])
rule_fig = figure(go.Bar(
    x=[r["test_lift"] for r in reversed(rules)],
    y=[" + ".join(sorted((r["lhs"], r["rhs"]))) for r in reversed(rules)],
    customdata=[[r["lhs_description"], r["rhs_description"], r["pair_count"]]
                for r in reversed(rules)],
    marker_color=navy, orientation="h",
    hovertemplate="%{customdata[0]} + %{customdata[1]}<br>Lift %{x:.2f}<br>"
                  "%{customdata[2]} matching baskets<extra></extra>",
), x_title="Lift in later invoices", margin_left=104)
rule_fig.add_vline(x=1, line_dash="dash", line_color="#67788a")
if rules:
    strongest = rules[0]
    rule_caption = (f'{strongest["lhs"]} and {strongest["rhs"]} reached '
                    f'{strongest["test_lift"]:.2f} lift across {strongest["pair_count"]} matching later baskets.')
else:
    rule_caption = "The selected rules had fewer than 20 matching later baskets."
    rule_fig.add_annotation(text=rule_caption, showarrow=False, x=0.5, y=0.5, xref="paper", yref="paper")

cards = "".join([
    card("Best-selling products", f'{top["stock_code"]} led unit sales with {top["units"]:,} units.', sales_fig, True),
    card("Monthly merchandise sales", f'{peak["month"]} had the highest complete-month sales at £{peak["sales_gbp"]:,.0f}.', monthly_fig),
    card("Repeat purchasing by segment", f'Segment {highest["segment"]} had the highest observed 60-day repeat rate at {highest["observed_repeat_rate"]:.1%}.', segment_fig),
    card("Cross-selling rules in later invoices", rule_caption, rule_fig),
])
page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Online Retail II | Retention and Cross-Selling</title>
<style>
* {{box-sizing:border-box}}
body {{margin:0;background:#edf2f6;color:#17283e;font-family:Arial,sans-serif}}
main {{max-width:1350px;margin:auto;padding:27px 34px 25px}}
header {{padding:4px 0 14px;border-bottom:1px solid #cdd9e3}}
h1 {{font-size:33px;margin:0 0 7px;letter-spacing:-.6px}}
header p,footer {{margin:0;color:#435971;font-size:14px}}
.metrics {{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin:16px 0}}
.metric,figure {{background:#fff;border:1px solid #d6e0e9;border-radius:6px}}
.metric {{padding:11px 14px;color:#435971;font-size:13px}}
.metric strong {{display:block;color:#17283e;font-size:23px;margin-bottom:4px}}
.charts {{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}}
figure {{margin:0;padding:10px 12px}}
h2 {{margin:3px 0 0;font-size:16px}}
figcaption {{border-top:1px solid #e5edf3;padding:8px 0 2px;font-size:13px;min-height:30px}}
footer {{margin-top:14px;line-height:1.5}}
@media(max-width:760px) {{ main {{padding:18px}} .charts {{grid-template-columns:1fr}}
.metrics {{grid-template-columns:repeat(2,1fr)}} }}
</style></head>
<body><main>
<header><h1>Customer Retention and Cross-Selling</h1>
<p>UCI Online Retail II · UK online retailer · December 2009 to December 2011</p></header>
<section class="metrics" aria-label="Key metrics">
<div class="metric"><strong>{manifest["raw_invoice_lines"]:,}</strong>Raw invoice lines</div>
<div class="metric"><strong>{quality["eligible_invoices"]:,}</strong>Eligible merchandise invoices</div>
<div class="metric"><strong>{metrics["test_repeat_rate"]:.1%}</strong>Observed 60-day repeat rate</div>
<div class="metric"><strong>{metrics["roc_auc"]:.3f}</strong>Retention model ROC AUC</div>
</section><section class="charts" aria-label="Retail analytics charts">{cards}</section>
<footer>Retention cohort scored on {metrics["test_cutoff"]}. December 2011 is partial and is omitted from the monthly comparison.
Basket-rule evaluation uses {baskets["evaluation_baskets"]:,} later invoices.</footer>
</main></body></html>"""
destination.parent.mkdir(parents=True, exist_ok=True)
destination.write_text(page, encoding="utf-8")
print(destination)
