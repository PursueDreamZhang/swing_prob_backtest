"""从运行明细生成一份可离线筛选的对照页。"""

import json

from .analysis import group_rows, is_comparable


def render(cfg, meta, tables):
    history = group_rows(tables["timeline.csv"], ["push"])
    cases = []
    for row in tables["primary.csv"]:
        if not row["at_entry"]:
            continue
        market = [r for r in history[row["push"],] if is_comparable(r)]
        first = market[0] if market else {}
        cases.append(
            {
                "push": row["push"],
                "entry": row["first"],
                "first": row["compare"],
                "state": row["state"],
                "outcome": row["outcome"],
                "confirmed": row["confirmed_at"],
                "wait": row["wait_bars"],
                "reason": row["end_reason"],
                "known": row["known_at"],
                "any": first.get("stamp"),
                "later": first.get("state"),
                "cycle": first.get("cycle"),
            }
        )
    payload = {
        "samples": sorted(cases, key=lambda r: (r["entry"], r["push"])),
        "slots": meta["slots"],
        "experiment": cfg["experiment_id"],
    }
    return PAGE.replace(
        "__DATA__", json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    )


PAGE = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Step 3 · 首次入池与后续入池</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f5f7fa;color:#142337;font:15px/1.5 system-ui,sans-serif;font-variant-numeric:tabular-nums}
main{max-width:1060px;padding:clamp(14px,4vw,44px) 18px;margin:auto}h1{font-size:clamp(23px,4vw,31px);margin:4px 0 0;letter-spacing:-.02em}
p,small{color:#596878;margin:6px 0 18px}button,input,select{font:inherit;color:inherit;border:1px solid #ced7e2;background:white;padding:8px 13px;border-radius:9px;max-width:100%}
button{cursor:pointer}button[aria-pressed=true]{background:#174f99;color:white;border-color:#174f99}
button:hover{border-color:#174f99}nav,section{display:flex;align-items:center;gap:9px;flex-wrap:wrap}
section{margin:18px 0 10px}section span{margin-left:auto;color:#4b627c}
article{background:white;border:1px solid #dce3eb;border-radius:14px;padding:17px 20px;margin-top:18px}
strong{display:block;font-size:32px;line-height:1.25;color:#154e97}article div{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;color:#526070}
article p{margin:14px 0 0;padding-top:11px;border-top:1px solid #edf0f4;font-size:14px}
.scroll{overflow:auto;max-height:55vh;border:1px solid #dce3eb;border-radius:10px;background:white}table{border-spacing:0;min-width:760px;width:100%;font-size:14px}
th,td{text-align:left;white-space:nowrap;padding:11px;border-bottom:1px solid #edf1f5}th{position:sticky;top:0;background:#e9eff6;color:#425772;font-weight:550}
tr.added{background:#fff6df}td:first-child{font-weight:650}td:last-child{color:#1a568a}footer{font-size:13px;margin:13px 0;color:#627186}
@media(max-width:520px){article{padding:14px}strong{font-size:26px}article span{font-size:13px}section span{margin:0}button,input,select{font-size:14px;padding:8px 10px}}
</style><main><h1>哪些入池机会能做板块比较？</h1>
<p>2025.04.07 – 2026.06.04　·　14 个板块　·　日线和 60 分钟分形均取 3</p>
<nav aria-label="观察范围"><button id="first" aria-pressed="true">首日首次在池</button>
<button id="any" aria-pressed="false">包含跨日与再入池</button>
<button id="diff" aria-pressed="false">只看新增</button></nav>
<article aria-live="polite"><div><span><strong id="total"></strong>首次可比较</span>
<span><strong id="yes"></strong>当时已确认</span><span><strong id="no"></strong>当时需等待</span></div>
<p id="note"></p></article>
<section><input type="search" aria-label="检索合约" placeholder="输入合约，如 NI2605" id="q">
<select id="filter" aria-label="筛选转向状态"><option value="">全部可比较</option>
<option value="yes">当时已确认</option><option value="no">当时需等待</option>
<option value="none">未出现可比窗口</option></select><span id="count" role="status"></span></section>
<div class="scroll"><table><thead><tr><th>合约 · 方向</th><th>首次入池</th><th>首次可比较</th>
<th>轮次</th><th>当时状态</th><th>首日首轮确认</th></tr></thead><tbody></tbody></table></div>
<footer>按交易日标注时间，夜盘在日盘之前。每段推动只计一次。未确认不代表亏损。<span id="id"></span></footer></main>
<script>
const {samples,slots,experiment}=__DATA__;
const el=id=>document.getElementById(id);
const names={confirmed:'已确认',opening:'窗口首根',fresh:'刷新极值',reset:'刚重置',unconfirmed:'尚未确认',off:'非共同收盘',no_window:'未形成窗口'};
const reasons={refresh:'自身极值刷新',day_end:'日终',band:'收盘越过带边',E:'突破 E 点'};
const time=t=>t?t.slice(0,4)+'-'+t.slice(4,6)+'-'+t.slice(6,8)+' '+slots[Number(t.slice(9))]:'—';
let mode='first';
function draw(){
 const base=samples.filter(x=>mode!=='diff'||(!x.first&&x.any));
 const selected=base.map(x=>({...x,at:mode==='first'?x.first:x.any,status:mode==='first'?x.state:(x.later||x.state)}));
 const valid=selected.filter(x=>x.at),n=valid.filter(x=>x.status==='confirmed').length;
 el('total').textContent=valid.length;el('yes').textContent=n;el('no').textContent=valid.length-n;
 const later=valid.filter(x=>x.outcome==='later').length;
 el('note').textContent=mode==='first'?('范围内共 '+base.length+' 段，'+(base.length-valid.length)+' 段在首日首次在池期间没有可比窗口。需等待的样本中，'+later+' 段随后确认，'+(valid.length-n-later)+' 段截至观察结束仍未确认。'):
 '浅黄色标出首日首轮没有可比窗口、后来才可比较的推动。后来的确认不回填到首日。';
 const query=el('q').value.trim().toUpperCase(), filter=el('filter').value;
 const rows=selected.filter(x=>x.push.split('/')[0].includes(query)&&(filter==='none'?!x.at:x.at&&(!filter||(filter==='yes')===(x.status==='confirmed'))));
 const body=document.querySelector('tbody');body.replaceChildren();
 for(const x of rows){
  const tr=body.insertRow(),[name,side]=x.push.split('/');
  if(!x.first&&x.at)tr.className='added';
  const end=x.confirmed?(x.wait==='0'?'当根':slots[Number(x.confirmed.slice(9))]+' · 等 '+x.wait+' 根'):(x.outcome?'未确认 · '+slots[Number(x.known.slice(9))]+' '+reasons[x.reason]:'—');
  for(const value of [name+(side==='1'?' 多':' 空'),time(x.entry),time(x.at),x.at?x.cycle:'—',names[x.status],end])tr.insertCell().textContent=value;
 }
 el('count').textContent='表内 '+rows.length+' 段';
 document.querySelector('.scroll').scrollTop=0;
}
for(const button of document.querySelectorAll('button'))button.onclick=()=>{
 mode=button.id;el('q').value='';el('filter').value='';
 for(const b of document.querySelectorAll('button'))b.setAttribute('aria-pressed',String(b===button));
 draw();
};
el('q').oninput=draw;el('filter').onchange=draw;el('id').textContent='　'+experiment;draw();
</script></html>
"""
