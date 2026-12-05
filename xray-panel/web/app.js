const $ = s => document.querySelector(s);
const api = (p, b) => fetch(p, b ? {method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(b)} : {}).then(r=>r.json());
const ago = t => { if(!t) return "—"; const s=((Date.now()/1000)-t); return s<60?"только что":s<3600?`${Math.floor(s/60)} мин`:`${Math.floor(s/3600)} ч`; };

let SERVERS = [], SELECTED = null;

function setConn(state, text){
  const c=$("#conn"); c.dataset.state=state; c.textContent=text;
}

async function loadStatus(){
  const s = await api("/api/status");
  SELECTED = s.selected;
  const x=$("#mXray"); x.textContent = s.xray_active?"вкл":"выкл"; x.className="metric-value "+(s.xray_active?"ok":"bad");
  const sv=$("#mServer"); sv.textContent = SELECTED!=null && s.servers[SELECTED] ? s.servers[SELECTED].remarks : "—";
  const pg=$("#mPing"); if(s.last_ping){ pg.textContent = s.last_ping.code+" · "+s.last_ping.ms+"мс"; pg.className="metric-value "+(s.last_ping.code==="200"||s.last_ping.code==="204"?"ok":"bad"); } else { pg.textContent="—"; }
  $("#mSub").textContent = ago(s.sub_updated);
  $("#mGeo").textContent = ago(s.geo_updated);
  $("#btnMode").textContent = "Режим: " + (s.mode==="geo"?"гео":"прокси");
  $("#updated").textContent = "обновлено "+new Date().toLocaleTimeString();
  setConn(s.xray_active?"ok":"error", s.xray_active?"Xray активен":"Xray выключен");
}

async function loadServers(){
  const r = await api("/api/servers");
  SERVERS = r.servers||[];
  const ul=$("#servers");
  $("#listStatus").textContent = SERVERS.length?`${SERVERS.length} серверов`:"Серверы не загружены";
  ul.innerHTML = SERVERS.map(s=>`
    <li data-i="${s.index}">
      <div class="srv ${s.index===SELECTED?"active":""}">
        <div>
          <div class="srv-name"><span class="srv-dot"></span>${s.remarks}</div>
          <div class="srv-addr mono">${s.address}</div>
        </div>
        <div class="row-actions">
          <button class="pingbtn" data-ping="${s.index}">Пинг</button>
          <button data-sel="${s.index}">${s.index===SELECTED?"Выбран":"Выбрать"}</button>
        </div>
      </div>
    </li>`).join("");
  ul.querySelectorAll("[data-sel]").forEach(b=>b.onclick=()=>select(+b.dataset.sel));
  ul.querySelectorAll("[data-ping]").forEach(b=>b.onclick=()=>ping(+b.dataset.ping,b));
}

async function select(i){
  const r = await api("/api/select",{index:i});
  if(!r.ok){ alert("Ошибка: "+(r.error||"не выбран")); return; }
  SELECTED=i; await loadStatus(); await loadServers();
}
async function ping(i,btn){
  btn.disabled=true; const old=btn.textContent; btn.textContent="…";
  const r = await api("/api/ping?index="+i);
  btn.disabled=false; btn.textContent=old;
  await loadStatus();
  const li=document.querySelector(`li[data-i="${i}"]`);
  if(li){ const p=li.querySelector(".srv-ping")||document.createElement("div"); p.className="srv-ping "+(r.ok?"ok":"bad"); p.textContent=r.ok?`${r.ms} мс`:`ошибка ${r.code||""}`; li.querySelector(".srv").appendChild(p); }
  if(!r.ok) alert("Пинг не прошёл: "+(r.error||r.code||"нет ответа"));
}

$("#btnStart").onclick=async()=>{ await api("/api/start",{}); await loadStatus(); };
$("#btnStop").onclick=async()=>{ await api("/api/stop",{}); await loadStatus(); };
$("#btnMode").onclick=async()=>{ const cur=(await api("/api/status")).mode; const next=cur==="proxy"?"geo":"proxy"; await api("/api/mode",{mode:next}); await loadStatus(); };
$("#btnRefresh").onclick=async()=>{ $("#btnRefresh").disabled=true; const r=await api("/api/refresh",{}); $("#btnRefresh").disabled=false; await loadStatus(); await loadServers(); };

(async()=>{ await loadStatus(); await loadServers(); })();