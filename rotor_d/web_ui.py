# ROTOR-D — измерение диаграммы направленности антенн
# Copyright (C) 2026  <Mimicria>
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.

INDEX_HTML = r"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ROTOR-D — удалённое управление</title>
<style>
:root{--bg:#14181d;--card:#1d232b;--border:#2c3540;--fg:#dfe6ee;--muted:#8a97a5;
--accent:#4fa3ff;--ok:#4caf7d;--warn:#e0a53c;--bad:#e05c5c;}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);
font:14px/1.45 "Segoe UI",Arial,sans-serif}
header{display:flex;align-items:center;gap:12px;padding:10px 16px;
background:var(--card);border-bottom:1px solid var(--border)}
header b{font-size:18px}
.pill{padding:2px 10px;border-radius:12px;font-size:12px;background:var(--border)}
.pill.on{background:var(--ok)}.pill.off{background:var(--bad)}
main{display:grid;grid-template-columns:1fr 1fr;gap:12px;padding:12px;max-width:1400px;margin:0 auto}
@media(max-width:900px){main{grid-template-columns:1fr}}
.card{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:12px}
.card h2{margin:0 0 10px;font-size:15px}
.full{grid-column:1/-1}
label{display:block;font-size:12px;color:var(--muted);margin-top:6px}
input{width:100%;padding:6px 8px;background:var(--bg);border:1px solid var(--border);
border-radius:6px;color:var(--fg)}
button{padding:8px 14px;border:0;border-radius:6px;background:var(--border);
color:var(--fg);cursor:pointer;font-size:14px}
button:hover{filter:brightness(1.2)}
button.accent{background:var(--accent);color:#fff;font-weight:600}
button:disabled{opacity:.45;cursor:default}
.row{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-top:8px}
canvas{width:100%;background:var(--bg);border:1px solid var(--border);border-radius:6px}
#stage{white-space:pre-line;background:var(--bg);border:1px solid var(--border);
border-radius:6px;padding:10px;min-height:60px;margin:8px 0}
progress{width:100%;height:10px}
table{width:100%;border-collapse:collapse;font-size:12px;max-height:220px;
display:block;overflow:auto}
th,td{padding:3px 8px;border-bottom:1px solid var(--border);text-align:right}
th{position:sticky;top:0;background:var(--card)}
select{width:100%;padding:6px;background:var(--bg);border:1px solid var(--border);
border-radius:6px;color:var(--fg)}
.mut{color:var(--muted);font-size:12px}
#log{font-size:12px;color:var(--muted);max-height:110px;overflow:auto;
white-space:pre-line}
.mono{font-family:Consolas,monospace}
</style>
</head>
<body>
<header>
<b>ROTOR-D</b>
<span id="hw" class="pill off">подключение…</span>
<span class="mut">платформа: <b id="pos" class="mono">—</b></span>
<span class="mut" style="margin-left:auto">клиентов: <b id="cl" class="mono">0</b></span>
</header>
<main>
<div class="card full">
<h2>Настройки</h2>
<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px">
<div><label>Частота сигнала, МГц</label><input id="freq_mhz"></div>
<div><label>Уровень генератора, dBm</label><input id="gen_dbm"></div>
<div><label>Шаг поворота, °</label><input id="step_deg"></div>
<div><label>RX gain, dB</label><input id="gain_db"></div>
<div><label>Адрес Pluto+</label><input id="uri"></div>
</div>
<div class="row">
<button class="accent" onclick="saveSettings()">Применить настройки</button>
<span class="mut">Применение сразу выставляет частоту и gain на Pluto+</span>
</div>
</div>

<div class="card full">
<h2>Спектр</h2>
<canvas id="spec" height="220"></canvas>
<div class="row">
<button id="b_spec" class="accent" onclick="toggleSpec()">▶ Запуск спектра</button>
<span id="spec_info" class="mut mono"></span>
</div>
</div>

<div class="card">
<h2>Поворот платформы</h2>
<div class="row">
<button onclick="servoDelta(-1)">⟲ −шаг</button>
<button onclick="servoZero()">В ноль</button>
<button onclick="servoDelta(1)">+шаг ⟳</button>
<span class="mut">шаг из настроек</span>
</div>
<div id="stage">Сканирование не запущено.</div>
<div class="row">
<button id="b_scan" class="accent" onclick="scanStart()">Запустить сканирование</button>
<button id="b_cont" style="display:none" class="accent" onclick="scanContinue()">Источник включён</button>
<button id="b_run" style="display:none" class="accent" onclick="scanRun()">Запуск прогона</button>
<button onclick="scanStop()">Прервать</button>
</div>
<progress id="prog" value="0" max="100"></progress>
<table id="tbl"><thead><tr><th>Угол,°</th><th>dBm</th><th>dBFS</th></tr></thead>
<tbody></tbody></table>
</div>

<div class="card">
<h2>Диаграмма направленности</h2>
<canvas id="polar" height="340"></canvas>
<div id="dn_info" class="mut">ДН появится после завершения сканирования.</div>
</div>

<div class="card full">
<h2>Результаты</h2>
<div class="row" style="align-items:flex-start">
<div style="flex:1;min-width:260px"><select id="scans" size="6"></select></div>
<div>
<button onclick="loadSelected()">Показать ДН</button>
<button onclick="exportSelected()">Экспорт CSV</button>
</div>
</div>
</div>

<div class="card full">
<h2>Журнал</h2>
<div id="log"></div>
</div>
</main>
<script>
const $=id=>document.getElementById(id);
let ws=null, specOn=false, scanState="idle", lastScan=null;

function log(t){const el=$("log");el.textContent+=new Date().toLocaleTimeString()+"  "+t+"\n";
el.scrollTop=el.scrollHeight;}
function send(o){if(ws&&ws.readyState===1)ws.send(JSON.stringify(o));}

function connect(){
 ws=new WebSocket("ws://"+location.hostname+":8081/ws");
 ws.onopen=()=>{log("WebSocket: подключено");refreshState();refreshScans();};
 ws.onclose=()=>{log("WebSocket: разрыв, переподключение через 2 с");setTimeout(connect,2000);};
 ws.onmessage=e=>{
  const m=JSON.parse(e.data);
  if(m.type==="spectrum")drawSpec(m);
  else if(m.type==="servo"){$("pos").textContent=m.pos.toFixed(1)+"°";}
  else if(m.type==="stage")onStage(m);
  else if(m.type==="point")onPoint(m);
  else if(m.type==="scan_done"){lastScan=m.scan;drawPolar(m.scan);
   $("dn_info").textContent=metaTxt(m.scan);refreshScans();log("Сканирование завершено");scanButtons("idle");}
  else if(m.type==="scan_error"){log("Ошибка сканирования: "+m.text);$("stage").textContent=m.text;scanButtons("idle");}
  else if(m.type==="error")log("Ошибка: "+m.text);
  else if(m.type==="settings")fillSettings(m.settings);
 };
}
function refreshState(){
 fetch("/api/state").then(r=>r.json()).then(s=>{
  $("hw").textContent=s.hw_status||(s.connected?"Pluto+ подключён":"нет связи");
  $("hw").className="pill "+(s.connected?"on":"off");
  $("cl").textContent=s.web_clients;
  if(s.servo_pos!==null)$("pos").textContent=s.servo_pos.toFixed(1)+"°";
  fillSettings(s.settings);
  if(scanState==="idle")scanButtons(s.scan_state==="idle"?"idle":"busy");
 }).catch(()=>{});
}
function fillSettings(s){for(const k of["freq_mhz","gen_dbm","step_deg","gain_db","uri"])
 if(document.activeElement!==$(k))$(k).value=s[k];}
function saveSettings(){
 const v={};for(const k of["freq_mhz","gen_dbm","step_deg","gain_db","uri"])v[k]=$(k).value;
 fetch("/api/settings",{method:"POST",body:JSON.stringify(v)}).then(r=>r.json()).then(r=>{
  log(r.ok?"Настройки применены":"Ошибка настроек: "+r.error);refreshState();});
}
setInterval(refreshState,5000);

/* ---------- спектр (как в локальной вкладке: МГц / dBFS, сетка, маркер пика) ---------- */
function toggleSpec(){specOn=!specOn;$("b_spec").textContent=specOn?"■ Стоп спектра":"▶ Запуск спектра";
 send({cmd:"spectrum",on:specOn});}
function niceStep(range,target){
 const raw=range/target,mag=Math.pow(10,Math.floor(Math.log10(raw))),norm=raw/mag;
 return (norm<1.5?1:norm<3.5?2:norm<7.5?5:10)*mag;
}
function drawSpec(m){
 const d=m.data,n=d.length;
 const dfm=m.df/1e6;                       // шаг по частоте, МГц
 const f0=m.f0/1e6,f1=f0+dfm*(n-1);
 let mn=Infinity,mx=-Infinity,k=0;
 for(let i=0;i<n;i++){if(d[i]<mn)mn=d[i];if(d[i]>mx){mx=d[i];k=i;}}
 const ymin=Math.min(-100,mn-5),ymax=Math.max(-10,mx+5);   // как в spectrum_tab.py
 const c=$("spec"),ctx=c.getContext("2d");
 if(c.width!==c.clientWidth*2){c.width=c.clientWidth*2;c.height=440;}
 const W=c.width,H=c.height,padL=74,padR=14,padT=14,padB=38;
 ctx.clearRect(0,0,W,H);
 const xPix=f=>padL+(f-f0)/(f1-f0)*(W-padL-padR);
 const yPix=v=>padT+(ymax-v)/(ymax-ymin)*(H-padT-padB);
 // сетка и подписи делений
 ctx.font="20px monospace";ctx.fillStyle="#8a97a5";ctx.strokeStyle="#2c3540";
 ctx.lineWidth=1;
 const xs=niceStep(f1-f0,6);
 for(let f=Math.ceil(f0/xs)*xs;f<=f1+1e-9;f+=xs){
  const x=xPix(f);
  ctx.beginPath();ctx.moveTo(x,padT);ctx.lineTo(x,H-padB);ctx.stroke();
  ctx.fillText(f.toFixed(xs<1?2:xs<10?1:0),x-16,H-padB+26);}
 const ys=niceStep(ymax-ymin,5);
 for(let v=Math.ceil(ymin/ys)*ys;v<=ymax+1e-9;v+=ys){
  const y=yPix(v);
  ctx.beginPath();ctx.moveTo(padL,y);ctx.lineTo(W-padR,y);ctx.stroke();
  ctx.fillText(v.toFixed(0),padL-42,y+7);}
 // подписи осей (как в matplotlib-версии: «МГц» и «dBFS»)
 ctx.fillText("МГц",W/2-16,H-8);
 ctx.save();ctx.translate(20,H/2+26);ctx.rotate(-Math.PI/2);ctx.fillText("dBFS",0,0);ctx.restore();
 // рамка
 ctx.strokeRect(padL,padT,W-padL-padR,H-padT-padB);
 // линия спектра
 ctx.strokeStyle="#4fa3ff";ctx.lineWidth=1.6;ctx.beginPath();
 for(let i=0;i<n;i++){const x=xPix(f0+dfm*i),y=yPix(d[i]);
  i?ctx.lineTo(x,y):ctx.moveTo(x,y);}
 ctx.stroke();
 // маркер пика (оранжевый треугольник, как локально)
 const px=xPix(f0+dfm*k),py=yPix(d[k]);
 ctx.fillStyle="#e0a53c";ctx.beginPath();
 ctx.moveTo(px,py);ctx.lineTo(px-8,py-14);ctx.lineTo(px+8,py-14);ctx.closePath();ctx.fill();
 // сводка пика (та же строка, что в локальной вкладке)
 $("spec_info").textContent="пик "+(f0+dfm*k).toFixed(4)+" МГц   "+d[k].toFixed(1)+" dBFS";
}

/* ---------- серво ---------- */
function servoDelta(dir){const st=parseFloat($("step_deg").value)||5;
 send({cmd:"servo",delta:dir*st});}
function servoZero(){send({cmd:"servo",zero:true});}

/* ---------- сканирование ---------- */
function scanStart(){send({cmd:"scan_start"});}
function scanContinue(){send({cmd:"scan_continue"});$("b_cont").style.display="none";}
function scanRun(){send({cmd:"scan_run"});$("b_run").style.display="none";}
function scanStop(){send({cmd:"scan_stop"});}
function scanButtons(state){
 $("b_scan").disabled=state!=="idle";
 if(state==="idle"){$("b_cont").style.display="none";$("b_run").style.display="none";}
}
function onStage(m){
 if(m.stage==="noise"){$("stage").textContent=m.text;$("tbl").querySelector("tbody").innerHTML="";
  $("prog").value=0;scanButtons("busy");}
 else if(m.stage==="noise_done"){$("stage").textContent=m.text+"\nШум: "+m.noise_dbfs.toFixed(1)+" dBFS";
  $("b_cont").style.display="";}
 else if(m.stage==="ready"){$("stage").textContent=m.text;$("b_run").style.display="";}
 else if(m.stage==="running"){$("stage").textContent=m.text;}
}
function onPoint(m){
 $("prog").max=m.total;$("prog").value=m.idx;
 $("stage").textContent="Сканирование: "+m.idx+"/"+m.total+"  угол "+m.angle.toFixed(1)+"°";
 const tb=$("tbl").querySelector("tbody");
 const tr=document.createElement("tr");
 tr.innerHTML="<td>"+m.angle.toFixed(1)+"</td><td>"+m.dbm.toFixed(2)+"</td><td>"+m.dbfs.toFixed(1)+"</td>";
 tb.appendChild(tr);tb.parentElement.scrollTop=1e6;
}
function metaTxt(s){const mt=s.meta;
 return "Точек: "+s.points.length+"  |  HPBW "+mt.hpbw_deg.toFixed(0)+"°  |  F/B "+
 mt.fb_db.toFixed(1)+" дБ  |  максимум "+(mt.peak_dir>0?"+":"")+mt.peak_dir+"°  |  "+
 s.freq_hz/1e6+" МГц, "+s.timestamp;}

/* ---------- полярный график ---------- */
function drawPolar(scan){
 const c=$("polar"),ctx=c.getContext("2d");
 if(c.width!==c.clientWidth*2){c.width=c.clientWidth*2;c.height=680;}
 const W=c.width,H=c.height,cx=W/2,cy=H/2,R=Math.min(cx,cy)-40;
 ctx.clearRect(0,0,W,H);
 const pts=scan.points,n=pts.length;
 const rmax=Math.max(40,Math.ceil(-Math.min(...pts.map(p=>p[2]))/10)*10);
 // сетка
 ctx.strokeStyle="#2c3540";ctx.fillStyle="#8a97a5";ctx.font="20px monospace";
 for(let db=0;db<=rmax;db+=10){const r=R*db/rmax;
  ctx.beginPath();ctx.arc(cx,cy,r,0,7);ctx.stroke();
  ctx.fillText("-"+db,ctx.measureText("-"+db).width,cy-r+4);}
 for(let a=0;a<360;a+=30){const t=a*Math.PI/180;
  ctx.beginPath();ctx.moveTo(cx,cy);ctx.lineTo(cx+R*Math.sin(t),cy-R*Math.cos(t));ctx.stroke();
  ctx.fillText(a,cx+(R+22)*Math.sin(t)-10,cy-(R+22)*Math.cos(t)+6);}
 // кривая: интерполируем углы
 const by={};pts.forEach(p=>by[Math.round(p[0])]=p[2]);
 ctx.strokeStyle="#4fa3ff";ctx.lineWidth=2.5;ctx.beginPath();
 for(let a=-180;a<=180;a++){const t=a*Math.PI/180;
  let v=by[a];if(v===undefined){// ближайший известный
   for(let dd=1;dd<8;dd++){if(by[a-dd]!==undefined){v=by[a-dd];break;}
    if(by[a+dd]!==undefined){v=by[a+dd];break;}}}
  if(v===undefined)continue;
  const r=R*Math.max(0,(v+rmax))/rmax;
  const x=cx+r*Math.sin(t),y=cy-r*Math.cos(t);
  a===-180?ctx.moveTo(x,y):ctx.lineTo(x,y);}
 ctx.stroke();
}

/* ---------- результаты ---------- */
function refreshScans(){
 fetch("/api/scans").then(r=>r.json()).then(rs=>{
  const sel=$("scans");const cur=sel.value;
  sel.innerHTML=rs.map(s=>'<option value="'+s.id+'">'+s.timestamp+"  "+
   (s.freq_hz/1e6).toFixed(1)+" МГц  шаг "+s.step+"°</option>").join("");
  sel.value=cur;});
}
function getSelectedId(){return parseInt($("scans").value);}
function loadSelected(){
 fetch("/api/scans").then(r=>r.json()).then(rs=>{
  const s=rs.find(x=>x.id===getSelectedId());
  if(s){lastScan=s;drawPolar(s);$("dn_info").textContent=metaTxt(s);}});}
function exportSelected(){window.open("/api/export?id="+getSelectedId());}

connect();
</script>
</body>
</html>
"""
