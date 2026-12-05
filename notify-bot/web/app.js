const $ = s => document.querySelector(s);
const api = (p, b) => fetch(p, b ? {method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(b)} : {}).then(r=>r.json());
let sent = 0;
try { sent = parseInt(localStorage.getItem("notify.sent")||"0",10)||0; } catch(e){}

function setConn(state, text){ const c=$("#conn"); c.dataset.state=state; c.textContent=text; }
function status(t){ $("#formStatus").textContent=t||""; }

async function loadStatus(){
  const s = await api("/api/status");
  const ok = s.configured;
  const m=$("#mStatus"); m.textContent = ok?"настроен":"не настроен"; m.className="metric-value "+(ok?"ok":"bad");
  $("#mSent").textContent = sent;
  if(s.transport) $("#transport").value = s.transport;
  if(s.worker_url) $("#workerurl").value = s.worker_url;
  setConn(ok?"ok":"error", ok?"Бот настроен":"Не настроен");
  $("#updated").textContent = "обновлено "+new Date().toLocaleTimeString();
}

$("#btnSave").onclick = async () => {
  const r = await api("/api/config",{token:$("#token").value, chatid:$("#chatid").value, transport:$("#transport").value, worker_url:$("#workerurl").value});
  status(r.ok?"Сохранено":"Ошибка");
  await loadStatus();
};
$("#btnTest").onclick = async () => {
  $("#btnTest").disabled=true; status("Отправляю…");
  const r = await api("/api/test",{});
  $("#btnTest").disabled=false;
  if(r.ok){ sent++; localStorage.setItem("notify.sent",sent); status("Тест отправлен ✅"); }
  else status("Ошибка: "+(r.error||"не отправилось"));
  await loadStatus();
};
$("#btnSend").onclick = async () => {
  const text=$("#text").value.trim(); if(!text){ status("Введите текст"); return; }
  $("#btnSend").disabled=true; status("Отправляю…");
  const r = await api("/api/send",{text});
  $("#btnSend").disabled=false;
  if(r.ok){ sent++; localStorage.setItem("notify.sent",sent); status("Отправлено ✅"); $("#text").value=""; }
  else status("Ошибка: "+(r.error||"не отправилось"));
  await loadStatus();
};

loadStatus();