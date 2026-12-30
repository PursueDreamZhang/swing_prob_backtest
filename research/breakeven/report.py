"""生成可单独离线打开的平保逐笔对照。"""

import json


def render(spec, meta, tables):
    fields = [
        "scheme",
        "fill_id",
        "instrument_id",
        "direction",
        "entry_date",
        "entry_time",
        "be_rule",
        "exit_date",
        "exit_bar_time",
        "exit_reason",
        "exit_price",
        "net_pnl",
        "delta_vs_1r",
    ]
    data = [{k: x[k] for k in fields} for x in tables["trades.csv"]]
    return PAGE.replace(
        "__TRADES__", json.dumps(data, separators=(",", ":")).replace("<", "\\u003c")
    ).replace("__ID__", spec["experiment_id"])


PAGE = """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>推平保时点 · 逐笔对比</title>
<style>
*{box-sizing:border-box}body{background:#f5f7fa;color:#142337;font:15px/1.55 system-ui,sans-serif;font-variant-numeric:tabular-nums;margin:0}
main{max-width:1100px;margin:auto;padding:clamp(14px,4vw,42px) 16px}h1{font-size:clamp(22px,4vw,31px);margin:0}p,footer{margin:5px 0 16px;color:#506173}
section,header{display:flex;gap:12px;align-items:center;justify-content:space-between;flex-wrap:wrap}
button,select{background:white;color:inherit;cursor:pointer;font:inherit;border:1px solid #ccd6e0;border-radius:10px;padding:9px 14px}
nav{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin:18px 0}
button{text-align:left;padding:12px 15px;color:#536273}button[aria-pressed=true]{background:#164e91;border-color:#164e91;color:white}
strong{display:block;font-size:clamp(19px,3vw,27px);font-weight:620}small,footer{font-size:13px}
.table{margin:10px 0;overflow:auto;background:white;border-radius:12px;border:1px solid #dde4ed;max-height:59vh}
table{width:100%;border-spacing:0;white-space:nowrap;font-size:14px}th,td{padding:10px 13px;border-bottom:1px solid #e6edf3;text-align:left}
th{position:sticky;top:0;background:#e8eff6;z-index:2;color:#425772}td:nth-child(n+4),th:nth-child(n+4){text-align:right}
td small{display:block;color:#607184}td:last-child{font-weight:600;color:#526070}td.up{color:#006c61}td.down{color:#9e462a}
td i{display:block;height:3px;background:currentColor;margin:3px 0 0 auto;border-radius:2px}
@media(max-width:680px){nav{grid-template-columns:repeat(2,1fr)}button{font-size:14px;padding:9px 11px}}
</style><main><header><h1>推平保时点怎样影响出场？</h1>
<select id="scheme" aria-label="入场方案"><option value="all">跨方案去重</option><option value="A">方案 A</option><option value="B">方案 B</option><option value="C">方案 C</option></select></header>
<p>逐笔净盈亏合计（元） · 选择规则，与 1R 比较</p>
<nav aria-label="平保规则"></nav>
<section><span id="count" role="status"></span><label><input type="checkbox" id="changed"> 只看出场有变化的成交</label></section>
<div class="table"><table><thead><tr><th>合约与穿价</th><th>1R 出场</th><th id="current"></th><th>1R 净额</th><th>所选净额</th><th>差额</th></tr></thead><tbody></tbody></table></div>
<footer>日期为交易日，出场时间为所在 5 分钟线起点。汇总按当前方案全样本计算，未模拟账户资金占用。　__ID__</footer></main>
<script>
const trades=__TRADES__;
const el=id=>document.getElementById(id),num=x=>Number(x).toFixed(2),money=x=>(x>0?'+':'')+num(x);
const names={off:'不推平保','0.5R':'0.5R','1R':'1R','1.5R':'1.5R'};
const reasons={breakeven_stop:'平保',stop_loss:'止损',take_profit:'止盈'};
const date=x=>x.slice(0,4)+'-'+x.slice(4,6)+'-'+x.slice(6,8);
let rule='off';
function draw(){
 const scheme=el('scheme').value,byFill=new Map();
 for(const t of trades){
  if(scheme!=='all'&&scheme!==t.scheme)continue;
  if(!byFill.has(t.fill_id))byFill.set(t.fill_id,{});
  byFill.get(t.fill_id)[t.be_rule]=t;
 }
 const fills=[...byFill.values()].sort((a,b)=>a['1R'].entry_date.localeCompare(b['1R'].entry_date));
 const nav=document.querySelector('nav');nav.replaceChildren();
 for(const [key,name] of Object.entries(names)){
  const b=document.createElement('button');b.dataset.rule=key;b.setAttribute('aria-pressed',String(rule===key));
  b.textContent=name;
  const sum=k=>fills.reduce((total,f)=>total+Math.round(Number(f[key][k])*100),0)/100;
  b.appendChild(document.createElement('strong')).textContent=num(sum('net_pnl'));
  b.appendChild(document.createElement('small')).textContent=key==='1R'?'比较基准':'相差 '+money(sum('delta_vs_1r'));
  b.onclick=()=>{rule=key;draw()};nav.appendChild(b);
 }
 el('current').textContent=names[rule]+' 出场';
 const body=document.querySelector('tbody');body.replaceChildren();
 const max=Math.max(1,...fills.map(f=>Math.abs(f[rule].delta_vs_1r)));
 const cell=(tr,a,b)=>{const td=tr.insertCell();td.textContent=a;if(b)td.appendChild(document.createElement('small')).textContent=b;return td};
 for(const f of fills){
  const t=f[rule],base=f['1R'],delta=Number(t.delta_vs_1r);
  if(el('changed').checked&&['exit_date','exit_bar_time','exit_reason','exit_price'].every(k=>t[k]===base[k]))continue;
  const tr=body.insertRow();
  cell(tr,t.instrument_id+(t.direction==='1'?' 多':' 空'),date(t.entry_date)+' '+t.entry_time);
  for(const x of [base,t])cell(tr,reasons[x.exit_reason]+' · '+Number(x.exit_price),date(x.exit_date)+' '+x.exit_bar_time);
  cell(tr,num(base.net_pnl));cell(tr,num(t.net_pnl));
  const d=cell(tr,money(delta));d.className=delta>0?'up':delta<0?'down':'';
  d.appendChild(document.createElement('i')).style.width=(100*Math.abs(delta)/max)+'%';
 }
 el('count').textContent='显示 '+body.rows.length+' / '+fills.length+' 笔';
 document.querySelector('.table').scrollTop=0;
}
el('scheme').onchange=draw;el('changed').onchange=draw;draw();
</script></html>"""
