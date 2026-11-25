(() => {
 "use strict";
 const element=id=>document.getElementById(id);
 const status=element("learning-status"), runSelect=element("run-select"), report=element("learning-report");
 const base="/learning/v1";
 let capture=false;
 let generation=0;
 const actions={buy_item:"Comprou",buy_and_use_item:"Comprou e usou",sell_item:"Vendeu",
  reroll_shop:"Fez reroll",cash_out:"Avançou",select_blind:"Jogou a blind",skip_blind:"Pulou a blind",
  choose_pack_item:"Escolheu no pack",skip_pack:"Pulou o pack",play_cards:"Jogou cartas",
  discard_cards:"Descartou cartas",use_consumable:"Usou consumível",sort_hand:"Ordenou a mão",
  reorder_jokers:"Reordenou coringas",reorder_cards:"Reordenou cartas"};
 const outcomes={win:"Vitória",loss:"Derrota",left_run:"Saiu da partida",new_run:"Nova partida",
  capture_disabled:"Captura desativada",game_closed:"Jogo fechado",reconnected:"Reconexão",disconnected:"Desconexão"};
 function add(parent,tag,content) {
  const node=document.createElement(tag);
  node.textContent=content;
  parent.append(node);
  return node;
 }
 async function request(path,method="GET",body,key) {
  const headers={};
  if(body!==undefined) headers["Content-Type"]="application/json";
  if(key) headers["Idempotency-Key"]=key;
  const response=await fetch(base+path,{method,headers,body:body===undefined?undefined:JSON.stringify(body)});
  const data=await response.json();
  if(!response.ok) throw Error(data.error?.message || data.error || "A Bridge não respondeu.");
  return data;
 }
 async function refresh() {
  const previous=runSelect.value;
  const [setting, list]=await Promise.all([request("/capture"),request("/runs")]);
  capture=setting.enabled;
  element("capture-toggle").textContent=capture?"Desativar captura":"Ativar captura";
  runSelect.replaceChildren(...list.runs.map(run=>new Option(
   new Date(run.seen*1000).toLocaleString("pt-BR")+" · "+(outcomes[run.outcome] || "Em captura")+" · "+run.events+" eventos",
   run.id)));
  if(list.runs.some(run=>run.id===previous)) runSelect.value=previous;
  enableActions(list.runs);
  status.textContent=list.runs.length?"":capture?"Jogue uma partida com a Bridge ligada.":"Ative a captura para registrar partidas.";
 }
 function enableActions(runs) {
  const selected=runs.find(run=>run.id===runSelect.value);
  element("run-review").disabled=!selected?.outcome;
  element("run-discard").disabled=!selected?.outcome;
  element("run-export").disabled=!selected;
  runSelect.onchange=()=>{
   generation++;
   report.replaceChildren();
   enableActions(runs);
  };
 }
 function draw(analysis) {
  report.replaceChildren();
  const coverage=analysis.coverage;
  add(report,"h3","Análise · "+analysis.profile+" · revisão "+analysis.revision);
  add(report,"p",analysis.choices.length+" ações · "+analysis.items.length+" itens revelados · "+
   coverage.missing_events+" eventos ausentes"+(coverage.partial?" · captura parcial":""));
  const review=add(report,"section","");
  review.className="learning-card";
  add(review,"h3","Sugestões de estratégia");
  const selections=new Map();
  for(const suggestion of analysis.suggestions) {
   const row=add(review,"label","");
   row.className="learning-suggestion";
   const check=add(row,"input","");
   check.type="checkbox";
   let text;
   if(suggestion.type==="priority") {
    text="Preferir "+suggestion.item+" na Ante "+suggestion.ante+" por até $"+suggestion.price;
   } else if(suggestion.type==="skip") {
    text=(suggestion.amount>0?"Favorecer":"Desfavorecer")+" skip de "+suggestion.blind+" com "+suggestion.tag+" na Ante "+suggestion.ante;
   } else {
    text=suggestion.source+" → "+suggestion.target+" · "+suggestion.channel+" · Ante "+suggestion.ante;
   }
   if(suggestion.hypothesis) text+=" · hipótese por efeito semelhante";
   add(row,"span",text+" · escolhas "+suggestion.evidence.join(", "));
   const intensity=add(row,"input","");
   intensity.type="number";
   intensity.min=-5;
   intensity.max=5;
   intensity.step=.05;
   intensity.value=suggestion.amount;
   intensity.setAttribute("aria-label","Intensidade da sugestão");
   selections.set(suggestion.id,{check,intensity});
  }
  if(selections.size) {
   const apply=add(review,"button","Incorporar selecionadas");
   let lastPayload, key;
   apply.onclick=async()=>{
    const suggestions=Array.from(selections,([id,{check,intensity}])=>
     check.checked?{id,amount:intensity.valueAsNumber}:null).filter(Boolean);
    if(!suggestions.length) {status.textContent="Selecione pelo menos uma sugestão.";return;}
    const body={profile:analysis.profile,expected_revision:analysis.revision,suggestions};
    const json=JSON.stringify(body);
    if(lastPayload!==json) {lastPayload=json;key=crypto.randomUUID();}
    apply.disabled=true;
    try {
     const result=await request("/analyses/"+analysis.id+"/incorporate","POST",body,key);
     status.textContent="Sugestões incorporadas à revisão "+result.profile_revision+" de "+result.profile+".";
     window.dispatchEvent(new Event("strategy-updated"));
    } catch(error) {status.textContent=error.message;apply.disabled=false;}
   };
  } else {
   add(review,"p","As escolhas registradas não sustentaram sugestões para este perfil.");
  }
  const exposed=add(report,"details","");
  add(exposed,"summary","Itens revelados");
  for(const item of analysis.items) {
   add(exposed,"p",(item.name || item.id)+(item.cost!=null?" · $"+item.cost:"")+
    (item.viable_at_least_once?" · viável em pelo menos uma revisão":" · sem viabilidade confirmada"));
  }
  add(report,"h3","Escolhas e alternativas");
  for(const choice of analysis.choices) {
   const row=add(report,"details","");
   row.className="learning-card";
   const action=choice.chosen;
   add(row,"summary",choice.sequence+" · "+(actions[action.type] || action.type)+
    (choice.item?" "+(choice.item.name || choice.item.id):action.blind?" "+action.blind:"")+
    " · Ante "+(choice.ante ?? "—")+" · "+({human:"Manual",api:"API",unknown:"Origem incerta"}[choice.source])+
    " · "+(choice.status==="confirmed"?"confirmada":"sem confirmação"));
   const names=new Map(choice.offered.map(item=>[item.id,item.name]));
   for(const option of choice.viable) {
    add(row,"p",(actions[option.type] || option.type)+(option.id?" · "+(names.get(option.id) || option.id):""));
   }
   const details=add(row,"pre",JSON.stringify({escolha:action,caixa:choice.money,
    alternativas:choice.viable,resultado:choice.result,replay:choice.replay,
    perfil_observado:choice.strategy,replay_historico:choice.historical_replay},null,2));
   details.className="analysis-detail";
  }
 }
 async function review() {
  const serial=++generation;
  const run=runSelect.value;
  const profile=element("profile-select").value;
  report.replaceChildren();
  status.textContent="Preparando análise…";
  let analysis=await request("/runs/"+run+"/analyze","POST",{profile});
  while(analysis.status==="pending" && generation===serial) {
   await new Promise(resolve=>setTimeout(resolve,700));
   if(generation!==serial) return;
   analysis=await request("/analyses/"+analysis.id);
  }
  if(generation!==serial) return;
  if(analysis.status!=="ready") throw Error(analysis.reason || "A análise falhou.");
  status.textContent="";
  draw(analysis);
 }
 async function exportRun() {
  const run=runSelect.value, events=[];
  let cursor=0;
  for(;;) {
   const page=await request("/runs/"+run+"/events?limit=25&after="+cursor);
   events.push(...page.events);
   if(page.events.length<25) break;
   cursor=page.next_cursor;
  }
  const link=document.createElement("a");
  const url=URL.createObjectURL(new Blob([events.map(event=>JSON.stringify(event)).join("\n")+"\n"],
   {type:"application/x-ndjson"}));
  link.href=url;
  link.download="partida-"+run+".jsonl";
  link.click();
  setTimeout(()=>URL.revokeObjectURL(url),1000);
 }
 function handle(work) {
  return ()=>work().catch(error=>{status.textContent=error.message;});
 }
 element("capture-toggle").onclick=handle(async()=>{
  await request("/capture","PUT",{enabled:!capture});
  await refresh();
 });
 element("runs-refresh").onclick=handle(refresh);
 element("run-review").onclick=handle(review);
 element("run-export").onclick=handle(exportRun);
 element("run-discard").onclick=handle(async()=>{
  if(!window.confirm("Descartar o registro desta partida?")) return;
  await request("/runs/"+runSelect.value,"DELETE");
  generation++;
  report.replaceChildren();
  await refresh();
 });
 document.querySelector('[data-view="learning"]').addEventListener("click",handle(refresh));
})();
