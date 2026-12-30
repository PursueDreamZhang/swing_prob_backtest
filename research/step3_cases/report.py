"""离线重放分歧。选择前只渲染决策当时的板块横截面。"""

import json

from research.core import group_rows, require

from .analysis import TIME


def cases(tables):
    board = group_rows(tables["board.csv"], TIME)
    variants = {}
    for key, rows in group_rows(tables["members.csv"], (*TIME, "pair")).items():
        names = tuple(sorted(r["inst"] for r in rows))
        version = key[:-1], names
        if version not in variants:
            variants[version] = {
                "day": key[1],
                "time": rows[0]["time"],
                "ix": int(key[2]),
                "sign": key[3],
                "pairs": [],
                "board": board[key[:-1]],
                "outcomes": {},
            }
        scene = variants[version]
        scene["pairs"].append(key[-1])
        for r in rows:
            item = {
                k: r[k]
                for k in (
                    "end",
                    "end_time",
                    "lost_at",
                    "bars",
                    "next_close",
                    "second_close",
                    "move1",
                    "move2",
                    "extreme2",
                )
            }
            require(scene["outcomes"].setdefault(r["inst"], item) == item, "组合改变了候选的跟踪结果")
    return sorted(variants.values(), key=lambda r: (r["day"], r["ix"], r["pairs"][0]))


def render(cfg, meta, tables):
    scenes = cases(tables)
    payload = json.dumps(scenes, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    return PAGE.replace("__EXPERIMENT__", cfg["experiment_id"]).replace("__SCENES__", payload)


PAGE = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Step 3 · 同板块转向分歧</title>
<style>
:root{color-scheme:light dark;--ink:CanvasText;--soft:color-mix(in srgb,CanvasText 72%,Canvas);
--line:color-mix(in srgb,CanvasText 18%,Canvas);--accent:light-dark(#14579c,#9bceff);
--tint:color-mix(in srgb,var(--accent) 8%,Canvas)}
*{box-sizing:border-box}
body{margin:0;background:Canvas;color:var(--ink);font:15px/1.55 system-ui,sans-serif;font-variant-numeric:tabular-nums}
main{max-width:940px;margin:auto;padding:clamp(12px,3vw,30px)}
h1,h2,p{margin:0}h1{font-size:clamp(21px,3vw,28px)}h2{font-size:17px;margin:20px 0 8px}
small,footer,.muted{color:var(--soft);font-size:13px}
header{padding-bottom:15px}label{display:block}select,button{font:inherit;color:inherit;background:Canvas;
border:1px solid var(--line);border-radius:8px;padding:8px 13px;min-height:43px}
select{width:100%;min-width:0;margin-top:4px}button{cursor:pointer}
button:disabled{cursor:default;opacity:.5}button[aria-pressed=true],#show:enabled{background:var(--accent);color:Canvas}
nav{display:flex;flex-wrap:wrap;gap:8px}.scroll{overflow:auto}table{border-collapse:collapse;width:100%;white-space:nowrap}
th,td{text-align:right;font-weight:400;border-bottom:1px solid var(--line);padding:8px}
th{font-size:13px;color:var(--soft)}th:first-child,td:first-child{text-align:left}
tr.pool{background:var(--tint)}tr.pool td:first-child{font-weight:600;color:var(--accent)}
dl{display:grid;grid-template-columns:max-content 1fr;gap:7px 14px;margin:16px 0 0}
dt{font-weight:600}dd{margin:0}#notes{padding:10px 0}
footer{margin-top:20px;padding:12px 0;border-top:1px solid var(--line);overflow-wrap:anywhere}
@media(max-width:620px){body{font-size:14px}select{font-size:16px}td,th{padding:6px}dl{grid-template-columns:1fr;gap:4px}dd{margin-bottom:6px}}
</style>
<main><header><h1>板块转向有分歧时，先看谁？</h1>
<p class="muted">Step 3 · 2025.04.07 – 2026.06.04 · 真实合约 · 共同 30 分钟收盘</p></header>
<label>交易日与同组候选<select id="case"></select></label>
<h2 id="caption"></h2>
<div class="scroll"><table><thead><tr><th>全板块</th><th>收盘</th><th>转向价</th><th>状态</th><th>回试旧极值</th>
<th>幅度</th><th>力度</th><th>速度</th></tr></thead><tbody id="board"></tbody></table></div>
<small>带「入池」的合约可选。幅度和恢复按各自周 ATR 折算，速度从极值根收盘算起。</small>
<h2>先按当时的强弱选择</h2><nav id="pick" aria-label="候选品种"></nav>
<section aria-live="polite"><dl id="plans"></dl></section>
<button id="show" disabled>揭示后续</button>
<section id="future" hidden aria-live="polite"><h2>从当前收盘向后观察</h2>
<div class="scroll"><table><thead><tr><th>候选</th><th>下一根收盘</th><th>第二根收盘</th><th>两根变化 / ATR</th><th>原轮次确认</th></tr></thead>
<tbody id="later"></tbody></table></div>
<p id="notes"></p><small>正数表示顺向。两根变化包含已离池的行情，缺完整收盘留空。日终按最后一根完整的 14:45 收盘计。</small></section>
<footer>__EXPERIMENT__ · 日线 / 60m 分形各取 1 至 5。同一时刻仅合并候选与结果一致的参数组。没有历史人工选择或交易收益。<br>
重建入口 <code>python -B -m research.manage run __EXPERIMENT__ Codex</code></footer></main>
<script>
const scenes=__SCENES__;
const el=id=>document.getElementById(id), select=el('case'), fmt=x=>x===''?'—':Number(x).toFixed(3);
const status={confirmed:'已确认',unconfirmed:'未确认',fresh:'刷新极值',reset:'重置',opening:'窗口首根'};
const cells=a=>a.map(v=>'<td>'+v+'</td>').join('');
let scene, eligible, chosen;
for(const [i,s] of scenes.entries()){
 const day=s.day.slice(0,4)+'-'+s.day.slice(4,6)+'-'+s.day.slice(6);
 select.add(new Option(day+' '+s.time+' · '+(s.sign==='1'?'多':'空')+' · '+Object.keys(s.outcomes).join(' / '),i));
}
function reset(){
 scene=scenes[select.selectedIndex]; chosen=null;
 eligible=scene.board.filter(r=>Object.hasOwn(scene.outcomes,r.inst));
 el('caption').textContent='分形组合 '+scene.pairs.join('、')+'　'+scene.time+' 收盘';
 el('board').innerHTML=scene.board.map(r=>{
   const inPool=eligible.includes(r), old=r.old===''?'—':(r.held==='True'?'守住优势 ':'参照 ')+r.old;
   return '<tr class="'+(inPool?'pool':'')+'">'+cells([r.inst+(inPool?' · 入池':''),+r.close,+r.turn3,
     status[r.status],old,fmt(r.depth),fmt(r.F),fmt(r.V)])+'</tr>';
 }).join('');
 el('pick').replaceChildren(); el('plans').replaceChildren(); el('future').hidden=true;
 el('later').replaceChildren(); el('notes').textContent=''; el('show').disabled=true;
 for(const name of [...eligible.map(r=>r.inst),'继续观察']){
   const b=document.createElement('button'); b.textContent=name; b.setAttribute('aria-pressed',false);
   b.onclick=()=>choose(name); el('pick').appendChild(b);
 }
}
function choose(name){
 chosen=eligible.find(r=>r.inst===name);
 for(const b of el('pick').children)b.setAttribute('aria-pressed',b.textContent===name);
 const yes=eligible.find(r=>r.status==='confirmed').inst;
 const check=chosen?name+' 可继续检查执行资格':'先等强弱分明';
 const c=chosen&&chosen.inst!==yes?'保留 '+name+' 等待确认，原优势或在池资格变化时复核':check;
 el('plans').innerHTML='<dt>A　综合比较</dt><dd>'+check+'</dd><dt>B　先过滤</dt><dd>只剩 '+yes+
 ' 可比较，仍可放弃</dd><dt>C　先选后等</dt><dd>'+c+'</dd>';
 el('future').hidden=true; el('show').disabled=false;
}
el('show').onclick=()=>{
 const notes=[];
 el('later').innerHTML=eligible.map(r=>{
   const u=scene.outcomes[r.inst];
   if(u.lost_at)notes.push(r.inst+' 在 '+u.lost_at+' 原回试优势失效，需要重评。');
   const end={now:'当时已确认',left:u.end_time+' 已不在原轮',later:u.end_time+' 确认 · 等 '+u.bars+' 根',day_end:'日终仍未确认'};
   return '<tr class="'+(chosen===r?'pool':'')+'">'+cells([r.inst,u.next_close||'—',u.second_close||'—',fmt(u.move2),end[u.end]])+'</tr>';
 }).join('');
 el('notes').textContent=notes.join(' '); el('future').hidden=false; el('show').disabled=true;
};
select.onchange=reset;
const initial=scenes.findIndex(s=>s.board.some(r=>r.held==='True' && r.status!=='confirmed' && s.outcomes[r.inst])
 && s.board.every(r=>!s.outcomes[r.inst] || r.status!=='confirmed' || r.held!=='True'));
select.selectedIndex=initial<0?0:initial;reset();
</script></html>"""
