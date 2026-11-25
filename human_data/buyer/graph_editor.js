(function(){
"use strict";
const $=id=>document.getElementById(id), canvas=$("graph"),ctx=canvas.getContext("2d");
const world={w:1660,h:1800},C={mint:"#56d5b2",red:"#fa7890",gold:"#edbd69"};
const s={data:null,nodes:[],by:new Map(),selected:null,kind:"Todos",search:"",ante:1,money:20,zoom:1,px:0,py:0,drag:null,camera:null,images:new Map(),dirty:false,build:[],preview:null,previewTimer:null,previewSerial:0,profileName:"padrão",profileRevision:1};
const slug=n=>n.replace(/[’']/g,"").replace(/\s+/g,"_");
const kindLabel=k=>({Joker:"Coringa",tarot:"Tarô",planet:"Planeta",spectral:"Espectral",Voucher:"Voucher",Booster:"Pacote"}[k]||k);
const tagLabel={tag_economy:"Economy Tag",tag_skip:"Skip Tag",tag_handy:"Handy Tag",tag_garbage:"Garbage Tag",tag_investment:"Investment Tag",tag_orbital:"Orbital Tag",tag_juggle:"Juggle Tag",tag_charm:"Charm Tag",tag_meteor:"Meteor Tag",tag_buffoon:"Buffoon Tag",tag_ethereal:"Ethereal Tag",tag_standard:"Standard Tag",tag_foil:"Foil Tag",tag_holo:"Holographic Tag",tag_polychrome:"Polychrome Tag",tag_negative:"Negative Tag",tag_coupon:"Coupon Tag",tag_d_six:"D6 Tag",tag_rare:"Rare Tag",tag_uncommon:"Uncommon Tag",tag_top_up:"Top-up Tag",tag_boss:"Boss Tag",tag_double:"Double Tag"};
const pair=(a,b)=>[a,b].sort().join("\u0000"),fmt=n=>Number(n).toFixed(2);
function imagePath(n){if(n.kind==="Joker")return "/human_data/jokers/img/"+n.name+".png";if(n.kind==="Booster")return "";if(n.kind==="Voucher")return "/human_data/vouchers/img/"+n.name.replace(/\s+/g,"_")+".png";let f=n.kind==="tarot"?"tarot_img":n.kind==="planet"?"planet_img":"spectral_img";return "/human_data/consumables/"+f+"/"+slug(n.name)+".png";}
function img(n){let k=n.kind+":"+n.name;if(!s.images.has(k)){let im=new Image();im.src=imagePath(n);im.onload=()=>draw();im.onerror=()=>{im.bad=true;draw();};s.images.set(k,im);}return s.images.get(k);}
function valueRules(){let d=s.data.graph_edits;d.global_value=d.global_value||{base:0,per_ante:0};d.item_values=d.item_values||{};return d;}
function atAnte(f){return f.base+f.per_ante*(s.ante-1);}
function basePreview(){let d=valueRules(),g=atAnte(d.global_value),own=s.selected?atAnte(d.item_values[s.selected]||{base:0,per_ante:0}):0;$("global-value-preview").textContent=fmt(g);$("item-value-preview").textContent=fmt(g+own);}
function loadBaseInputs(){let d=valueRules();$("global-base").value=d.global_value.base;$("global-per-ante").value=d.global_value.per_ante;basePreview();}
function editBase(scope,key,id){let input=$(id);if(!input.checkValidity()||scope==="item"&&!s.selected)return;let d=valueRules(),f=scope==="global"?d.global_value:(d.item_values[s.selected]||(d.item_values[s.selected]={base:0,per_ante:0}));f[key]=Number(input.value);basePreview();dirty();}
function edits(){let m=new Map();for(let e of s.data.graph_edits.edges||[])m.set(pair(e.source,e.target),e);return m;}
function staticEdgesFor(name){let raw=s.data.graph.edges[name]||{},list=Object.entries(raw).map(x=>({source:name,target:x[0],reasons:[...x[1]]})),idx=edits(),seen=new Set(list.map(e=>pair(e.source,e.target)));for(let e of s.data.graph_edits.edges||[]){if(e.source===name||e.target===name){let old=list.find(x=>pair(x.source,x.target)===pair(e.source,e.target));if(old){old.edited=true;old.rule=e;if(e.reason)old.reasons.push(e.reason);}else if(!seen.has(pair(e.source,e.target)))list.push({source:name,target:e.source===name?e.target:e.source,reasons:[e.reason||"ligação editada"],edited:true,rule:e});}}
return list.map(e=>{e.rule=e.rule||idx.get(pair(e.source,e.target));e.target=e.source===name?e.target:e.source;e.source=name;let f=e.rule&&e.rule.formula;let value=f?Math.max(0,Math.min(5,Math.abs(f.base)+f.per_ante*(s.ante-1)+f.per_100_money*s.money/100)):0;e.strength=e.rule&&e.rule.polarity==="repel"?-value:!e.rule?value:e.rule.polarity==="repel"?-value:value;return e;}).sort((a,b)=>Math.abs(b.strength)-Math.abs(a.strength)||a.target.localeCompare(b.target));}
function visible(){return s.nodes.filter(n=>(s.kind==="Todos"||n.kind===s.kind)&&(!s.search||n.name.toLocaleLowerCase("pt-BR").includes(s.search)));}
function place(){let groups={};s.nodes.forEach(n=>(groups[n.kind]||(groups[n.kind]=[])).push(n));let lanes=[["Joker",90,20,81],["tarot",825,12,84],["planet",1000,12,90],["spectral",1110,16,88],["Voucher",1285,17,91],["Booster",1535,15,100]];lanes.forEach(([k,y,cols,step])=>(groups[k]||[]).sort((a,b)=>a.name.localeCompare(b.name)).forEach((n,i)=>{n.x=38+(i%cols)*step;n.y=y+Math.floor(i/cols)*72;}));}
function init(){let g=s.data.graph;s.nodes=Object.entries(g.items).map(x=>Object.assign({name:x[0]},x[1]));(s.data.vouchers.vouchers||[]).forEach(v=>{if(!s.nodes.some(n=>n.name===v.name))s.nodes.push({name:v.name,kind:"Voucher",features:[v.category],description:v.effect});});s.nodes.sort((a,b)=>a.kind.localeCompare(b.kind)||a.name.localeCompare(b.name));s.by=new Map(s.nodes.map(n=>[n.name,n]));place();$("item-count").textContent=s.nodes.length+" itens";$("edge-count").textContent=(Object.values(g.edges).reduce((x,r)=>x+Object.keys(r).length,0)/2|0)+" relações";$("graph-id").textContent="graph "+g.graph_id.slice(0,12);filters();tags();loadBaseInputs();let store=s.data.profile_store;s.profileName=store.active_profile;let profile=store.profiles[s.profileName];s.profileRevision=profile.revision;s.data.policies=structuredClone(profile.policies);renderProfiles();renderPolicyControls();$("policy-json").value=JSON.stringify(s.data.policies,null,2);draw();skip();refreshBuild();}
function renderProfiles() {
 const store=s.data.profile_store, select=$("profile-select");
 select.replaceChildren();
 for(const name of Object.keys(store.profiles).sort()) select.add(new Option(name,name));
 select.value=s.profileName;
 $("profile-revision").textContent="Revisão "+s.profileRevision+" · ativo: "+store.active_profile;
 const history=$("profile-history");
 history.replaceChildren();
 for(const revision of store.profiles[s.profileName]?.history || []) history.add(new Option(String(revision), String(revision)));
 $("profile-restore").disabled=!history.options.length;
}
function selectProfile(name) {
 const profile=s.data.profile_store.profiles[name];
 s.profileName=name;
 s.profileRevision=profile.revision;
 for(const key of ["policies","skips","graph_edits"]) s.data[key]=structuredClone(profile[key]);
 $("policy-json").value=JSON.stringify(s.data.policies,null,2);
 $("policy-json").setCustomValidity("");
 renderPolicyControls();
 renderProfiles();
 tags();
 loadBaseInputs();
 if(s.selected) node(s.selected);
 draw();
 skip();
 refreshBuild();
}
function profileSections() {
 return {policies:s.data.policies, skips:s.data.skips, graph_edits:s.data.graph_edits};
}
async function editorRequest(path, body) {
 const response=await fetch(path,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
 const value=await response.json();
 if(!response.ok) throw Error(value.error || "Falha ao processar.");
 return value;
}
const policyControls=[["safety","minimum_clear_probability","Chance mínima de vitória",0,1,.01],["safety","maximum_clearance_loss","Perda máxima de chance",0,1,.01],["safety","maximum_score_loss","Perda máxima de pontuação",0,1,.01],["growth","weight","Peso do crescimento",0,100,.1],["growth","horizon_blinds","Horizonte de blinds",1,24,1],["valuation","synergy_weight","Peso das conexões",0,100,.1],["valuation","reinvestment_weight","Peso do reinvestimento",0,100,.1],["skips","minimum_net_utility","Utilidade mínima para pular",0,100,.1],["skips","shop_opportunity_weight","Peso da loja perdida",0,100,.1],["skips","growth_loss_weight","Peso do crescimento perdido",0,100,.1],["packs","minimum_net_utility","Utilidade mínima do pack",0,100,.1]];
function renderPolicyControls(){let root=$("policy-controls");root.replaceChildren();for(let [section,key,title,min,max,step] of policyControls){if(section==="valuation")s.data.policies.valuation=s.data.policies.valuation||{synergy_weight:1,reinvestment_weight:1};let label=document.createElement("label");label.textContent=title;let input=document.createElement("input");input.type="number";input.min=min;input.max=max;input.step=step;input.value=s.data.policies[section][key];input.onchange=()=>{if(!input.checkValidity())return;s.data.policies[section][key]=Number(input.value);$("policy-json").value=JSON.stringify(s.data.policies,null,2);dirty();};label.append(input);root.append(label);}for(let [section,key,title] of [["safety","require_absolute_floor","Exigir piso absoluto de vitória"],["vouchers","reserve","Reservar caixa para vouchers"],["vouchers","defer_when_safe","Adiar voucher quando seguro"]]){let label=document.createElement("label");label.className="policy-check";let input=document.createElement("input");input.type="checkbox";input.checked=s.data.policies[section][key];input.onchange=()=>{s.data.policies[section][key]=input.checked;$("policy-json").value=JSON.stringify(s.data.policies,null,2);dirty();};label.append(input,document.createTextNode(title));root.append(label);}let basis=document.createElement("label");basis.textContent="Base de chance de vitória";let select=document.createElement("select");for(let [value,title] of [["confidence","Limite de confiança"],["model","Modelo estimado"]]){let option=document.createElement("option");option.value=value;option.textContent=title;select.append(option);}select.value=s.data.policies.safety.probability_basis||"confidence";select.onchange=()=>{s.data.policies.safety.probability_basis=select.value;$("policy-json").value=JSON.stringify(s.data.policies,null,2);dirty();};basis.append(select);root.append(basis);let items=$("rule-item");items.replaceChildren();for(let node of s.nodes){let option=document.createElement("option");option.value=node.name;option.textContent=node.name;items.append(option);}let fields=$("rule-field");fields.replaceChildren();for(let field of ["money","price","cash_after","ante","hands","discards","joker_count","joker_free","target","graph_strength","growth_strength","shops_left"]){let option=document.createElement("option");option.value=field;option.textContent=({money:"Dinheiro atual",price:"Preço",cash_after:"Dinheiro após compra",ante:"Ante",hands:"Mãos",discards:"Descartes",joker_count:"Coringas",joker_free:"Espaços livres",target:"Meta da blind",graph_strength:"Conexões",growth_strength:"Crescimento",shops_left:"Lojas até o Boss"})[field];fields.append(option);}renderRules();renderAdvanced();}
function renderRules(){let root=$("rule-list");root.replaceChildren();for(let [index,rule] of s.data.policies.rules.entries()){let row=document.createElement("div");row.className="rule-entry";let description=document.createElement("span");let condition=rule.conditions[0];description.textContent=rule.item+" · "+(rule.decision==="buy"?"favorecer":"rejeitar")+" · "+(condition?.field||"sempre")+" "+(condition?.op||"")+" "+(condition?.value??"")+" · prioridade "+rule.priority;let remove=document.createElement("button");remove.type="button";remove.textContent="Remover";remove.onclick=()=>{s.data.policies.rules.splice(index,1);$("policy-json").value=JSON.stringify(s.data.policies,null,2);renderRules();dirty();};row.append(description,remove);root.append(row);}}
function filters(){let root=$("kind-filters");root.replaceChildren();["Todos","Joker","tarot","planet","spectral","Voucher","Booster"].forEach(k=>{let l=document.createElement("label");l.className="filter-row";let i=document.createElement("input");i.type="radio";i.name="kind";i.checked=s.kind===k;i.onchange=()=>{s.kind=k;draw();};let n=document.createElement("span");n.textContent=k==="Todos"?"Todos os itens":kindLabel(k);let c=document.createElement("span");c.className="filter-count";c.textContent=k==="Todos"?s.nodes.length:s.nodes.filter(x=>x.kind===k).length;l.append(i,n,c);root.append(l);});}
function camera(){let r=canvas.getBoundingClientRect(),d=window.devicePixelRatio||1;canvas.width=Math.round(r.width*d);canvas.height=Math.round(r.height*d);let z=Math.min(canvas.width/world.w,canvas.height/world.h)*s.zoom;return{d,z,x:(canvas.width-world.w*z)/2+s.px*d,y:(canvas.height-world.h*z)/2+s.py*d};}
function rounded(c,x,y,w,h,r){c.beginPath();c.roundRect(x,y,w,h,r);}
function draw(){if(!s.data)return;let k=camera();s.camera=k;ctx.setTransform(1,0,0,1,0,0);ctx.clearRect(0,0,canvas.width,canvas.height);ctx.setTransform(k.z,0,0,k.z,k.x,k.y);ctx.fillStyle="#111720";ctx.fillRect(0,0,world.w,world.h);
[["CORINGAS",44,820],["TARÔS",807,160],["PLANETAS",975,103],["ESPECTRAIS",1080,165],["VOUCHERS",1250,245],["PACOTES",1505,270]].forEach(a=>{ctx.fillStyle="#121923";ctx.fillRect(15,a[1],world.w-30,a[2]);ctx.strokeStyle="#283243";ctx.beginPath();ctx.moveTo(18,a[1]+25);ctx.lineTo(world.w-18,a[1]+25);ctx.stroke();ctx.fillStyle="#7f8b9d";ctx.font="700 9px system-ui";ctx.fillText(a[0],26,a[1]+17);});
let list=visible(),set=new Set(list.map(n=>n.name));let drawn=[];for(let name of s.build.length?s.build:[s.selected]){if(name&&set.has(name))drawn.push(...edgesFor(name));}
drawn.sort((a,b)=>Math.abs(b.strength)-Math.abs(a.strength)).slice(0,100).forEach(e=>{let a=s.by.get(e.source),b=s.by.get(e.target);if(!a||!b||!set.has(e.target)||Math.abs(e.strength)<.000001)return;ctx.save();ctx.globalAlpha=.55;ctx.strokeStyle=e.strength<0?C.red:C.mint;ctx.lineWidth=Math.min(5,.7+Math.abs(e.strength)*1.5);ctx.setLineDash(e.edited?[5,3]:e.strength<0?[2,3]:[]);ctx.beginPath();ctx.moveTo(a.x+30,a.y+28);ctx.lineTo(b.x+30,b.y+28);ctx.stroke();ctx.restore();});
list.forEach(n=>{ctx.save();rounded(ctx,n.x,n.y,61,63,7);ctx.fillStyle=n.name===s.selected?"#273b3a":"#1b2430";ctx.fill();ctx.strokeStyle=s.build.includes(n.name)?C.gold:n.name===s.selected?C.mint:(s.data.graph_edits.edges||[]).some(e=>e.source===n.name||e.target===n.name)?C.gold:"#3a4658";ctx.lineWidth=n.name===s.selected?2:1;ctx.stroke();let im=img(n);if(im.complete&&im.naturalWidth&&!im.bad)ctx.drawImage(im,n.x+12,n.y+3,37,43);else{ctx.fillStyle="#93adba";ctx.font="bold 15px system-ui";ctx.textAlign="center";ctx.fillText(n.name.slice(0,1),n.x+30,n.y+31);}ctx.fillStyle="#c4cedd";ctx.font=(n.name===s.selected?"700 ":"500 ")+(9*Math.max(.7,Math.min(1.2,s.zoom)))+"px system-ui";ctx.textAlign="center";ctx.fillText(n.name.length>12?n.name.slice(0,11)+"…":n.name,n.x+30,n.y+56);ctx.restore();});}
function node(name){let n=s.by.get(name);if(!n)return;s.selected=name;$("empty-inspector").hidden=true;$("node-inspector").hidden=false;$("node-kind").textContent=kindLabel(n.kind).toUpperCase();$("node-name").textContent=n.name;let src=s.data.jokers.find(x=>x.name===name)||Object.values(s.data.consumables).flat().find(x=>x.name===name)||(s.data.vouchers.vouchers||[]).find(x=>x.name===name);$("node-desc").textContent=(src&&(src.description||src.effect))||n.description||("Efeito nativo "+(n.native_effect||"informativo")+" · "+(n.features||[]).join(" · "));let art=$("node-art"),im=img(n);art.replaceChildren();if(im.complete&&im.naturalWidth&&!im.bad){let pic=document.createElement("img");pic.src=im.src;pic.alt=n.name;art.append(pic);}else art.textContent=n.name.slice(0,1);
$("toggle-build").textContent=s.build.includes(name)?"Remover da build":"Adicionar à build";
$("native-coverage").textContent=n.native_unsupported?"Modelo nativo indisponível: "+n.native_unsupported:"As relações são potenciais; a avaliação nativa confirma a compra.";
$("item-priority").value=s.data.policies.item_priorities[name]||0;let bv=valueRules().item_values[name]||{base:0,per_ante:0};$("item-base").value=bv.base;$("item-per-ante").value=bv.per_ante;basePreview();let root=$("node-edges");root.replaceChildren();let list=edgesFor(name);list.slice(0,80).forEach(e=>{let r=document.createElement("div");r.className="edge-row "+(e.strength<0?"repel ":"")+(e.edited?"edited":"");let dot=document.createElement("i");dot.className="edge-dot";let b=document.createElement("button");b.textContent=e.target;b.onclick=()=>{node(e.target);refreshBuild();};let why=document.createElement("small");why.textContent=e.reasons.join(" · ")||"relação";why.title=e.details||why.textContent;let val=document.createElement("em");val.textContent=(e.strength>0?"+":"")+fmt(e.strength);r.append(dot,b,why,val);let edit=document.createElement("button");edit.className="text-button";edit.textContent="✎";edit.title="Editar relação";edit.onclick=()=>editEdge(e);r.append(edit);if(e.rule){let del=document.createElement("button");del.className="text-button";del.textContent="×";del.title="Remover edição";del.onclick=()=>{s.data.graph_edits.edges=s.data.graph_edits.edges.filter(x=>pair(x.source,x.target)!==pair(name,e.target));dirty();node(name);};r.append(del);}root.append(r);});
$("money-dependency").textContent=list.filter(e=>e.strength>0).length+" atraem · "+list.filter(e=>e.strength<0).length+" repelem";$("resource-note").textContent="Ante "+s.ante+" · $"+s.money+" · efeitos nativos e pontuação são avaliados pelo motor C";let growth=$("growth-box");growth.replaceChildren();let ev=Object.entries(n.events||{});if(n.native_growth)ev.push(["crescimento",n.native_growth]);if(ev.length){let title=document.createElement("div");title.className="filter-title";title.textContent="CRESCIMENTO POR EVENTO";growth.append(title);ev.forEach(x=>{let p=document.createElement("span");p.className="growth-pill";p.textContent=x[0]+": "+JSON.stringify(x[1]);growth.append(p);});}draw();}
function editEdge(edge){if(!s.selected)return;s.edge=edge||null;let t=$("edge-target");t.replaceChildren();s.nodes.filter(n=>n.name!==s.selected).sort((a,b)=>a.name.localeCompare(b.name)).forEach(n=>{let o=document.createElement("option");o.value=n.name;o.textContent=n.name+" · "+kindLabel(n.kind);t.append(o);});if(edge)t.value=edge.source===s.selected?edge.target:edge.source;let f=edge&&edge.rule&&edge.rule.formula;$("edge-polarity").value=(edge&&edge.rule&&edge.rule.polarity)||(edge&&edge.strength<0?"repel":"attract");$("edge-reason").value=(edge&&edge.rule&&edge.rule.reason)||(edge&&edge.reasons[0])||"";$("edge-base").value=f?Math.abs(f.base):Math.abs(edge?edge.strength:1);$("edge-ante").value=f?f.per_ante:0;$("edge-money").value=f?f.per_100_money:0;$("edge-conditions").value=JSON.stringify((edge&&edge.rule&&edge.rule.conditions)||[]);$("edge-editor").hidden=false;preview();}
function preview(){let v=Number($("edge-base").value)+Number($("edge-ante").value)*(s.ante-1)+Number($("edge-money").value)*s.money/100;v=Math.max(0,Math.min(5,v));if($("edge-polarity").value==="repel")v=-v;$("edge-preview").textContent=(v>0?"+":"")+fmt(v);}
function applyEdge(){let e={source:s.selected,target:$("edge-target").value,polarity:$("edge-polarity").value,reason:$("edge-reason").value.trim(),formula:{base:Number($("edge-base").value),per_ante:Number($("edge-ante").value),per_100_money:Number($("edge-money").value)}};if(!e.target)return;try{e.conditions=JSON.parse($("edge-conditions").value);if(!Array.isArray(e.conditions))throw Error();}catch(_){toast("Condições precisam ser uma lista JSON.",true);return;}s.data.graph_edits.edges=s.data.graph_edits.edges.filter(x=>pair(x.source,x.target)!==pair(e.source,e.target));s.data.graph_edits.edges.push(e);$("edge-editor").hidden=true;dirty();node(s.selected);}
function dirty(){s.dirty=true;$("save-all").textContent="Salvar e ativar ·";draw();skip();refreshBuild();}
function context(){s.ante=Number($("ante").value);s.money=Number($("money").value);$("ante-value").textContent=s.ante;$("money-value").textContent=s.money;$("context-caption").textContent="Ante "+s.ante+" · $"+s.money;basePreview();if(s.selected)node(s.selected);else draw();refreshBuild();if(!$("edge-editor").hidden)preview();}
function tags(){let sel=$("tag-select");sel.replaceChildren();Object.keys(s.data.skips.tags).forEach(k=>{let o=document.createElement("option");o.value=k;o.textContent=tagLabel[k]||k;sel.append(o);});tagEdit();}
const formulas={tag_economy:"recebido = min(dinheiro atual, teto)",tag_skip:"recebido = (skips + 1) × bônus",tag_handy:"recebido = mãos jogadas × dólares por mão",tag_garbage:"recebido = descartes não usados × dólares por descarte",tag_investment:"recebido = dólares × chance de vencer o boss",tag_orbital:"nível da mão visível += níveis",tag_juggle:"tamanho da mão seguinte += aumento",tag_negative:"próximo coringa elegível grátis + espaço negativo",tag_foil:"primeiro coringa sem edição recebe Foil grátis",tag_holo:"primeiro coringa sem edição recebe Holographic grátis",tag_polychrome:"primeiro coringa sem edição recebe Polychrome grátis",tag_coupon:"ofertas superiores elegíveis ficam grátis"};
function tagEdit(){let k=$("tag-select").value,d=s.data.skips.tags[k]||{},reward=(s.data.skips.shop_rewards||{})[k]||{},root=$("tag-editor");root.replaceChildren();Object.entries(d).forEach(x=>{let l=document.createElement("label");l.textContent=x[0].replaceAll("_"," ");let i=document.createElement("input");i.type="number";i.step="any";i.value=x[1];i.oninput=()=>{d[x[0]]=Number(i.value);dirty();};l.append(i);root.append(l);});if(reward.edition){let l=document.createElement("label");l.textContent="edição";let q=document.createElement("select");["foil","holo","polychrome","negative"].forEach(v=>{let o=document.createElement("option");o.value=v;o.textContent=v;q.append(o);});q.value=reward.edition;q.onchange=()=>{reward.edition=q.value;dirty();};l.append(q);root.append(l);}if(Object.hasOwn(reward,"all_free")){let l=document.createElement("label");l.className="filter-row";l.textContent="Ofertas superiores grátis";let c=document.createElement("input");c.type="checkbox";c.checked=reward.all_free;c.onchange=()=>{reward.all_free=c.checked;dirty();};l.append(c);root.append(l);} $("tag-formula").textContent=formulas[k]||"Prêmio da tag visível; itens futuros não revelados não entram no modelo.";}
function skip(){if(!s.data)return;let k=$("tag-select").value||"tag_investment",ante=Number($("skip-ante").value)||1,money=Number($("skip-money").value)||0,body=$("skip-flow");body.replaceChildren();let reward=k==="tag_investment"?"$"+s.data.skips.tags.tag_investment.dollars+" se vencer o boss":formulas[k]||"Recompensa visível";let card=(klass,icon,title,description)=>{let n=document.createElement("article");n.className="flow-node "+klass;let mark=document.createElement("div");mark.className="flow-icon";mark.textContent=icon;let h=document.createElement("h3");h.textContent=title;let p=document.createElement("p");p.textContent=description;n.append(mark,h,p);return n;};let arrow=(symbol)=>{let a=document.createElement("div");a.className="flow-arrow";a.textContent=symbol;return a;};let branches=document.createElement("div");branches.className="flow-branches";branches.append(card("skip","⇢","Pular blind",(tagLabel[k]||k)+": "+reward+". Abre mão do pagamento e da loja desta blind. Um Boss só pode ser pulado se o jogo oferecer essa opção."),card("play","▣","Jogar blind","P(vencer) × pagamento + bônus por mãos restantes + juros. Ao vencer, mantém acesso à loja antes da próxima blind."));body.append(card("current","◎","Estado observado","Ante "+ante+" · $"+money+" · usa apenas a tag e as blinds visíveis"),arrow("⇢"),branches,arrow("⇢"),card("endpoint","↗","Próximo ponto comum","O Buyer compara primeiro sobrevivência, depois utilidade esperada e riqueza. Skip não restaura a loja perdida; a próxima loja só vem após vencer."));}
function toast(t,err){let x=$("toast");x.textContent=t;x.style.borderColor=err?"#a34d61":"#3e7567";x.classList.add("show");setTimeout(()=>x.classList.remove("show"),3800);}
async function save() {
 if(!s.data || $("save-all").disabled) return;
 if([...document.querySelectorAll(".base-input, #policy-controls input, #policy-json")].some(input=>!input.checkValidity())) {
  toast("Corrija os valores destacados antes de salvar.",true);
  return;
 }
 const button=$("save-all"), name=s.profileName;
 const previous=s.data.profile_store.profiles[name];
 const history=[...(previous.history || []), ...(s.profileRevision ? [s.profileRevision] : [])];
 const sections=structuredClone(profileSections());
 button.disabled=true;
 button.textContent="Salvando…";
 try {
  const result=await editorRequest("/api/save",{...sections,profile:{name,expected_revision:s.profileRevision}});
  s.profileRevision=result.profile_revision;
  s.data.profile_store.profiles[name]={...sections,revision:result.profile_revision,history};
  s.data.profile_store.active_profile=name;
  s.dirty=JSON.stringify(sections)!==JSON.stringify(profileSections());
  renderProfiles();
  toast("Perfil "+name+" salvo na revisão "+result.profile_revision+".");
 } catch(error) {
  toast(error.message,true);
 } finally {
  button.disabled=false;
  button.textContent=s.dirty?"Salvar e ativar ·":"Salvar e ativar";
 }
}
function point(e){let r=canvas.getBoundingClientRect(),c=s.camera;return{x:(e.clientX-r.left)*c.d,y:(e.clientY-r.top)*c.d};}
function hit(p){let c=s.camera,x=(p.x-c.x)/c.z,y=(p.y-c.y)/c.z;return visible().find(n=>x>=n.x&&x<=n.x+61&&y>=n.y&&y<=n.y+63);}
canvas.addEventListener("pointerdown",e=>{canvas.setPointerCapture(e.pointerId);let p=point(e),n=hit(p);s.drag=n?{n,p,o:{x:n.x,y:n.y}}:{pan:true,p,o:{x:s.px,y:s.py}};});
canvas.addEventListener("pointermove",e=>{if(!s.drag)return;let p=point(e),dx=(p.x-s.drag.p.x)/s.camera.z,dy=(p.y-s.drag.p.y)/s.camera.z;if(s.drag.n){s.drag.n.x=s.drag.o.x+dx;s.drag.n.y=s.drag.o.y+dy;}else{s.px=s.drag.o.x+dx*s.camera.z/s.camera.d;s.py=s.drag.o.y+dy*s.camera.z/s.camera.d;}draw();});
canvas.addEventListener("pointerup",e=>{if(!s.drag)return;let d=s.drag,p=point(e);if(d.n&&Math.hypot(p.x-d.p.x,p.y-d.p.y)<5){if(e.shiftKey)toggleBuild(d.n.name);node(d.n.name);refreshBuild();}s.drag=null;});
canvas.addEventListener("wheel",e=>{e.preventDefault();s.zoom=Math.max(.55,Math.min(2.3,s.zoom*(e.deltaY<0?1.08:.92)));draw();},{passive:false});
$("search").oninput=e=>{s.search=e.target.value.toLocaleLowerCase("pt-BR");draw();};$("ante").oninput=context;$("money").oninput=context;$("skip-ante").oninput=skip;$("skip-money").oninput=skip;$("tag-select").onchange=()=>{tagEdit();skip();};$("add-edge").onclick=()=>editEdge(null);$("apply-edge").onclick=applyEdge;$("cancel-edge").onclick=()=>$("edge-editor").hidden=true;$("close-node").onclick=()=>{s.selected=null;$("node-inspector").hidden=true;$("empty-inspector").hidden=false;draw();};["edge-base","edge-ante","edge-money","edge-polarity"].forEach(id=>$(id).oninput=preview);$("fit").onclick=()=>{s.zoom=1;s.px=s.py=0;draw();};$("save-all").onclick=save;
document.addEventListener("keydown",e=>{if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==="s"){e.preventDefault();save();}});
document.querySelectorAll(".tab").forEach(b=>b.onclick=()=>{document.querySelectorAll(".tab").forEach(x=>x.classList.toggle("active",x===b));let on=b.dataset.view;$("items-view").hidden=on!=="items";$("skip-view").hidden=on!=="skip";$("policy-view").hidden=on!=="policy";$("learning-view").hidden=on!=="learning";if(on==="skip")skip();else if(on==="items")draw();});

function edgesFor(name){
 let base=staticEdgesFor(name),by=new Map(base.map(e=>[e.target,e]));
 if(s.preview)for(let row of s.preview.ranking)for(let edge of row.edges){
  let target=row.name===name?edge.with:edge.with===name?row.name:null;
  if(!target)continue;
  let prior=by.get(target)||{source:name,target,reasons:[]};
  prior.strength=edge.strength;prior.edited=!!edge.manual;
  prior.reasons=edge.terms.map(t=>t.channel+(t.order?(t.order_satisfied?" · ordem correta":" · requer reordenar"):""));prior.details=JSON.stringify(edge.terms,null,2);
  by.set(target,prior);
 }
 return [...by.values()].filter(e=>e.strength!==0||e.rule).sort((a,b)=>Math.abs(b.strength)-Math.abs(a.strength));
}
function toggleBuild(name){if(!s.by.has(name))return;let i=s.build.indexOf(name);if(i>=0)s.build.splice(i,1);else if(s.build.length<32)s.build.push(name);refreshBuild();draw();}
function renderBuild(){
 let root=$("build-selected");root.replaceChildren();
 s.build.forEach((name,i)=>{let b=document.createElement("button");b.className="build-chip";b.title="Valor-base nesta Ante: "+fmt(atAnte(valueRules().global_value)+atAnte(valueRules().item_values[name]||{base:0,per_ante:0}));b.textContent=(i+1)+". "+name+" ×";b.onclick=()=>toggleBuild(name);root.append(b);});
 if(!s.build.length)root.textContent="Adicione itens para somar as conexões da build.";
 if(!s.preview)return;
 let c=s.preview.context;$("build-context").textContent=c.rounds+" blinds restantes · P(ao menos uma face na mão) "+(c.p_face_in_hand*100).toFixed(1)+"%. "+c.reference_source;
 let ranking=$("build-ranking");ranking.replaceChildren();
 let linked=s.preview.selected.length>0;$("build-ranking-title").textContent=linked?"VALOR NA BUILD":"POTENCIAL NO CONTEXTO";
 s.preview.ranking.filter(r=>r.strength!==0).slice(0,16).forEach(r=>{
  let b=document.createElement("button");b.className="build-rank"+(r.intrinsic.affordable?"":" unaffordable");
  let title=document.createElement("span");title.textContent=r.name+(r.native_unsupported?" ⚠":"");
  let value=document.createElement("b");value.textContent=(r.strength>0?"+":"")+fmt(r.strength);b.append(title,value);
  b.title="Valor-base: "+fmt(r.intrinsic.base_value.value)+" · Crescimento: "+fmt(r.intrinsic.growth_strength)+" · "+(r.intrinsic.affordable?"Preço base: $"+r.intrinsic.cost:"Sem dinheiro no cenário")+(r.native_unsupported?" · "+r.native_unsupported:"");b.onclick=()=>{node(r.name);refreshBuild();};ranking.append(b);
 });
}
function refreshBuild(){
 if(!s.data)return;
 clearTimeout(s.previewTimer);renderBuild();
 let serial=++s.previewSerial;
 s.previewTimer=setTimeout(async()=>{
  try{let selected=s.build.length?s.build:(s.selected?[s.selected]:[]);
   let response=await fetch("/api/build",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({selected,ante:s.ante,money:s.money,final_ante:Math.max(s.ante,Number($("final-ante").value)),hands:Number($("build-hands").value),graph_edits:s.data.graph_edits,policies:s.data.policies})});
   let result=await response.json();if(!response.ok)throw Error(result.error||"Falha no contexto da build.");if(serial!==s.previewSerial)return;
   s.preview=result;renderBuild();if(s.selected)node(s.selected);else draw();
  }catch(e){if(serial===s.previewSerial)toast(e.message,true);}
 },100);
}
$("toggle-build").onclick=()=>{if(s.selected){toggleBuild(s.selected);node(s.selected);}};
$("clear-build").onclick=()=>{s.build=[];refreshBuild();draw();};
$("final-ante").oninput=refreshBuild;$("build-hands").oninput=refreshBuild;

$("aggressive-profile").onclick=()=>{
 if(!s.data||!$("policy-json").checkValidity())return;
 for(const [section,values] of Object.entries(s.data.risk_profiles.aggressive)){
  s.data.policies[section]={...s.data.policies[section],...values};
 }
 $("policy-json").value=JSON.stringify(s.data.policies,null,2);
 renderPolicyControls();
 $("policy-status").textContent="Perfil agressivo preenchido. Salve para aplicar ao Buyer.";
 dirty();
};
function policyShape(value) {
 const groups=["safety","growth","packs","skips","vouchers","item_priorities","hand_weights"];
 if(value?.schema_version!==1 || !Array.isArray(value.rules) ||
    groups.some(key=>!value[key] || typeof value[key]!=="object" || Array.isArray(value[key])) ||
    value.rules.some(rule=>!Array.isArray(rule?.conditions))) {
  throw Error("O perfil precisa conter as seções e condições de política.");
 }
 return value;
}
$("policy-json").oninput=()=>{
 const text=$("policy-json");
 try {
  s.data.policies=policyShape(JSON.parse(text.value));
  text.setCustomValidity("");
  $("policy-status").textContent="As regras serão validadas ao salvar.";
  renderPolicyControls();
  dirty();
 } catch(error) {
  text.setCustomValidity("Políticas inválidas");
  $("policy-status").textContent=error.message;
 }
};
$("profile-select").onchange=()=>{
 if(s.dirty || $("save-all").disabled || !$("policy-json").checkValidity()){
  renderProfiles();
  toast("Resolva as alterações pendentes antes de trocar de perfil.",true);
  return;
 }
 selectProfile($("profile-select").value);
};
$("profile-copy").onclick=()=>{
 const name=$("profile-name").value.trim();
 if(!s.data || $("save-all").disabled || !$("policy-json").checkValidity()) return;
 if(!name || Object.hasOwn(s.data.profile_store.profiles,name)){
  toast("Informe um nome novo para o perfil.",true);
  return;
 }
 s.data.profile_store.profiles[name]={...structuredClone(profileSections()),revision:0,history:[]};
 $("profile-name").value="";
 selectProfile(name);
 dirty();
};
$("profile-restore").onclick=async()=>{
 if(s.dirty || $("save-all").disabled) return toast("Salve as alterações antes de restaurar.",true);
 try {
  await editorRequest("/api/restore",{name:s.profileName,expected_revision:s.profileRevision,restore:Number($("profile-history").value)});
  location.reload();
 } catch(error) { toast(error.message,true); }
};
$("profile-export").onclick=()=>{
 if(!s.data) return;
 const url=URL.createObjectURL(new Blob([JSON.stringify(profileSections(),null,2)],{type:"application/json"}));
 const link=document.createElement("a");
 link.href=url;
 link.download=s.profileName+".json";
 link.click();
 setTimeout(()=>URL.revokeObjectURL(url),1000);
};
$("profile-import").onchange=async event=>{
 try {
  const imported=JSON.parse(await event.target.files[0].text());
  for(const key of ["policies","skips","graph_edits"]) {
   if(imported[key]?.schema_version!==1) throw Error("Arquivo de perfil inválido.");
  }
  policyShape(imported.policies);
  if(!imported.skips.tags || !Array.isArray(imported.graph_edits.edges)) throw Error("Tags ou conexões inválidas.");
  for(const key of ["policies","skips","graph_edits"]) s.data[key]=imported[key];
  $("policy-json").value=JSON.stringify(s.data.policies,null,2);
  $("policy-json").setCustomValidity("");
  renderPolicyControls();
  tags();
  loadBaseInputs();
  if(s.selected) node(s.selected);
  dirty();
 } catch(error) { toast(error.message,true); }
 finally {event.target.value="";}
};
$("preview-decision").onclick=async()=>{
 const status=$("preview-status"), result=$("preview-results");
 const file=$("preview-file").files[0];
 status.textContent="Calculando…";
 result.textContent="";
 try {
  const snapshot=file?JSON.parse(await file.text()):null;
  const value=await editorRequest("/api/preview",{...profileSections(),snapshot});
  status.textContent="Fase "+value.phase+" · "+(file?"arquivo importado":"estado atual da Bridge");
  result.textContent=JSON.stringify(value,null,2);
 } catch(error) { status.textContent=error.message; }
};
const conditionDraft=[];
function currentCondition() {
 const value=$("rule-value").valueAsNumber;
 return Number.isFinite(value)?{field:$("rule-field").value,op:$("rule-op").value,value}:null;
}
function renderConditions() {
 listEntries("condition-list",conditionDraft,condition=>[condition.field,condition.op,condition.value].join(" "),index=>{
  conditionDraft.splice(index,1);renderConditions();
 });
}
$("condition-add").onclick=()=>{
 const condition=currentCondition();
 if(!condition) return toast("Informe um valor para a condição.",true);
 conditionDraft.push(condition);
 renderConditions();
};
$("rule-add").onclick=()=>{
 const item=$("rule-item").value, priority=$("rule-priority").valueAsNumber;
 const simple=currentCondition();
 if(!item || !Number.isFinite(priority) || (!conditionDraft.length && !simple))
  return toast("Preencha uma regra válida.",true);
 const decision=$("rule-decision").value, formula=$("rule-formula").value;
 const group=conditionDraft.length?{[$("condition-mode").value]:[...conditionDraft]}:simple;
 const conditions=[$("condition-negate").checked?{not:group}:group];
 s.data.policies.rules.push({id:"editor-"+crypto.randomUUID(),item,conditions,
  decision,priority,definitive:decision==="reject",value:0,...(formula?{formula}:{})});
 conditionDraft.length=0;
 renderConditions();
 renderRules();
 changePolicy();
};
$("item-priority").oninput=()=>{if(!s.selected)return;s.data.policies.item_priorities[s.selected]=Number($("item-priority").value);$("policy-json").value=JSON.stringify(s.data.policies,null,2);dirty();};
[["global-base","global","base"],["global-per-ante","global","per_ante"],["item-base","item","base"],["item-per-ante","item","per_ante"]].forEach(([id,scope,key])=>$(id).oninput=()=>editBase(scope,key,id));
function changePolicy() {
 $("policy-json").value=JSON.stringify(s.data.policies,null,2);
 dirty();
}
function section(name) {
 return s.data.policies[name] ||= {};
}
function listEntries(id, rows, summary, onRemove) {
 const root=$(id);
 root.replaceChildren();
 for(const [index,row] of rows.entries()) {
  const entry=document.createElement("div");
  entry.className="rule-entry";
  const text=document.createElement("span");
  text.textContent=summary(row);
  const button=document.createElement("button");
  button.type="button";
  button.textContent="Remover";
  button.onclick=()=>onRemove(index);
  entry.append(text,button);
  root.append(entry);
 }
}
const formulaFacts={money:"Caixa",price:"Preço",cash_after:"Caixa após compra",ante:"Ante",hands:"Mãos",
 discards:"Descartes",hand_size:"Tamanho da mão",joker_count:"Coringas",joker_free:"Slots de coringa",
 target:"Meta",hermit_gain:"Ganho do Eremita",hermit_return:"Retorno do Eremita",
 graph_strength:"Força das conexões",growth_strength:"Crescimento",shops_left:"Lojas restantes",
 skip_probability:"Sobrevivência ao pular",play_probability:"Sobrevivência ao jogar",reward_cash:"Recompensa em dinheiro",
 lost_cash:"Pagamento perdido",reward_utility:"Utilidade da recompensa",shop_loss:"Valor da loja perdida",
 growth_loss:"Crescimento perdido",default_utility:"Utilidade padrão"};
function renderFormulaOperands() {
 const root=$("formula-operands"), names=Object.keys(section("formulas"));
 root.replaceChildren();
 const op=$("formula-op").value;
 const titles=op==="clamp"?["Valor","Mínimo","Máximo"]:op==="if"?["Condição","Se verdadeira","Se falsa"]:["Primeiro operando","Segundo operando"];
 const count=titles.length;
 for(let index=0;index<count;index++) {
  const label=document.createElement("label");
  label.textContent=titles[index];
  const select=document.createElement("select");
  select.add(new Option("Constante",""));
  for(const [field,name] of Object.entries(formulaFacts)) select.add(new Option(name,"f:"+field));
  for(const name of names) select.add(new Option(name,"r:"+name));
  const number=document.createElement("input");
  number.type="number";
  number.step="any";
  number.value="0";
  select.onchange=()=>{number.hidden=Boolean(select.value);};
  label.append(select,number);
  root.append(label);
 }
}
function renderAdvanced() {
 const policy=s.data.policies;
 const root=$("policy-controls");
 const numbers=[
  ["safety","minimum_cash","Caixa mínimo",null,-1000000,1000000],
  ["safety","minimum_clear_probability_per_ante","Piso por Ante",0,-1,1],
  ["safety","maximum_clearance_loss_per_ante","Perda máxima adicional por Ante",0,-1,1],
  ["safety","planet_level_gap","Diferença máxima de níveis de Planeta",3,0,10000,true],
  ["skips","maximum_clearance_loss","Perda máxima de sobrevivência ao pular",0,0,1],
  ["packs","essential_utility","Utilidade de pack essencial",.2,0,100],
  ["packs","minimum_pick_utility","Utilidade mínima da escolha revelada",null,0,100],
  ["vouchers","minimum_priority","Prioridade mínima do voucher",60,-10000,10000],
  ["shop","reroll_minimum_cash","Caixa mínimo após reroll",4,0,1000000],
  ["shop","reroll_spend_limit","Limite de gasto em rerolls",null,0,1000000],
  ["shop","hermit_reserve_fraction","Fração do caixa preservada pelo Eremita",.5,0,1],
  ...Object.entries(s.data.option_limits).map(([key,[min,max]])=>
   ["evaluation",key,({samples:"Amostras",formation_samples:"Amostras de formação",max_rounds:"Blinds simuladas",
   max_offers:"Ofertas avaliadas",max_pairs:"Pares avaliados",max_native_calls:"Chamadas nativas",
   max_reorders:"Reordenações avaliadas",max_rerolls_per_shop:"Rerolls por loja",offer_samples:"Amostras de ofertas",
   max_market_native_calls:"Chamadas de mercado",response_samples:"Amostras de resposta"})[key],null,min,max,true])
 ];
 for(const [group,key,title,fallback,min,max,integer] of numbers) {
  const label=document.createElement("label");
  label.textContent=title;
  const input=document.createElement("input");
  input.type="number";
  input.min=min;
  input.max=max;
  input.step=integer?"1":"any";
  input.value=policy[group]?.[key] ?? fallback ?? "";
  input.onchange=()=>{
   if(!input.checkValidity()) return;
   if(input.value!=="") section(group)[key]=input.valueAsNumber;
   else if(key==="minimum_cash") section(group)[key]=null;
   else delete section(group)[key];
   changePolicy();
  };
  label.append(input);
  root.append(label);
 }
 const toggles=[
  ["safety","hermit_positive_return","Exigir lucro no Eremita",true],
  ["skips","enabled","Permitir skip",true],["skips","rescue","Pular se a blind atual for inviável",true],
  ["skips","prefer_survival","Priorizar ganho imediato de sobrevivência ao pular",true],
  ["hand_play","allow_discard","Permitir descartar",true],["hand_play","fewest_cards","Preferir menos cartas no desempate",false],
  ["packs","open","Permitir comprar packs",true],["packs","choose","Permitir escolher itens de um pack",true],
  ["evaluation","verify_native","Verificar finalistas no C",false],["shop","reinvest_surplus","Valorar reinvestimento",true]];
 for(const [group,key,title,fallback] of toggles) {
  const label=document.createElement("label"), input=document.createElement("input");
  label.className="policy-check";
  input.type="checkbox";
  input.checked=policy[group]?.[key] ?? fallback;
  input.onchange=()=>{section(group)[key]=input.checked;changePolicy();};
  label.append(input,document.createTextNode(title));
  root.append(label);
 }
 const modelLabel=document.createElement("label"), model=document.createElement("select");
 modelLabel.textContent="Modelo de avaliação";
 for(const name of ["graph-v3","connections-v2","legacy"]) model.add(new Option(name,name));
 model.value=policy.evaluation?.model || "graph-v3";
 model.onchange=()=>{section("evaluation").model=model.value;changePolicy();};
 modelLabel.append(model);
 root.append(modelLabel);
 for(const [group,key,title] of [["inventory","preserve","Preservar coringas"],["inventory","replace","Considerar substituir coringas"],
  ["inventory","hold_consumables","Guardar consumíveis"],["safety","preferred_hands","Mãos preferidas"],
  ["ranking","survival","Desempates na zona de risco"],["ranking","net_graph","Prioridades na zona segura"]]) {
  const label=document.createElement("label"), input=document.createElement("input");
  label.textContent=title;
  input.value=(policy[group]?.[key] || []).join(", ");
  input.placeholder=group==="ranking"?"cash, wealth, score…":"Separe por vírgulas";
  if(group==="ranking") input.title="cash, wealth, score, clearance, net_cost, priority, growth, synergy";
  input.onchange=()=>{section(group)[key]=input.value.split(",").map(value=>value.trim()).filter(Boolean);changePolicy();};
  label.append(input);
  root.append(label);
 }
 for(const [id,values] of [["items-list",s.nodes.map(node=>node.name)],
  ["channels-list",[...new Set(Object.values(s.data.connection_rules?.items || {}).flatMap(item=>
   [...(item.provides || []),...(item.uses || [])].map(term=>term.channel)))]],
  ["skip-rule-tag",Object.keys(s.data.skips.tags)]]) {
  const select=$(id);
  const options=values.sort().map(value=>new Option(value,value));
  if(id==="skip-rule-tag") options.unshift(new Option("Qualquer",""));
  select.replaceChildren(...options);
 }
 renderAuthoredRules();
}
function renderAuthoredRules() {
 const formulas=section("formulas");
 const names=Object.keys(formulas);
 for(const id of ["skip-formula","rule-formula"]) {
  const select=$(id);
  select.replaceChildren(new Option("Padrão",""),...names.map(name=>new Option(name,name)));
 }
 $("skip-formula").value=s.data.policies.skips.utility_formula || "";
 renderFormulaOperands();
 listEntries("formula-list",Object.entries(formulas),([name,tree])=>name+" · "+JSON.stringify(tree),index=>{
  const name=names[index];
  if(s.data.policies.skips.utility_formula===name || s.data.policies.rules.some(rule=>rule.formula===name) ||
      Object.values(formulas).some(tree=>JSON.stringify(tree).includes(JSON.stringify({formula:name})))) {
   return toast("Remova as referências à fórmula antes de excluí-la.",true);
  }
  delete formulas[name];
  renderAuthoredRules();
  changePolicy();
 });
 const skips=s.data.policies.skips.rules || [];
 listEntries("skip-rule-list",skips,rule=>JSON.stringify(rule),index=>{
  skips.splice(index,1);renderAuthoredRules();changePolicy();
 });
 const channels=s.data.graph_edits.channel_adjustments || [];
 listEntries("channel-list",channels,rule=>rule.source+" → "+rule.target+" · "+rule.channel+" · "+rule.weight,index=>{
  channels.splice(index,1);renderAuthoredRules();changePolicy();
 });
}
function readBounds(prefix,target) {
 for(const [suffix,key] of [["min","min_ante"],["max","max_ante"]]) {
  const input=$(prefix+"-"+suffix);
  if(input.value!=="") target[key]=input.valueAsNumber;
 }
}
$("formula-op").onchange=renderFormulaOperands;
$("formula-add").onclick=()=>{
 const name=$("formula-name").value.trim();
 if(!name || ["__proto__","constructor","prototype"].includes(name)) return toast("Informe um nome de fórmula válido.",true);
 const args=Array.from($("formula-operands").children,label=>{
  const [select,number]=label.children;
  if(!select.value) return number.valueAsNumber;
  return {[select.value.startsWith("f:")?"field":"formula"]:select.value.slice(2)};
 });
 if(args.some(value=>typeof value==="number" && !Number.isFinite(value))) return toast("Preencha todos os operandos.",true);
 section("formulas")[name]={op:$("formula-op").value,args};
 renderAuthoredRules();
 changePolicy();
};
$("skip-formula").onchange=()=>{
 if($("skip-formula").value) section("skips").utility_formula=$("skip-formula").value;
 else delete section("skips").utility_formula;
 changePolicy();
};
$("skip-rule-add").onclick=()=>{
 const rule={bias:$("skip-rule-bias").valueAsNumber};
 for(const field of ["tag","blind","owned"]) {
  const value=$("skip-rule-"+field).value.trim();
  if(value) rule[field]=value;
 }
 if($("skip-rule-cash").value!=="") rule.min_cash=$("skip-rule-cash").valueAsNumber;
 if($("skip-rule-veto").checked) rule.allow=false;
 readBounds("skip-rule",rule);
 (section("skips").rules ||= []).push(rule);
 renderAuthoredRules();changePolicy();
};
$("channel-add").onclick=()=>{
 const rule={source:$("channel-source").value.trim() || "*",target:$("channel-target").value.trim() || "*",
  channel:$("channel-name").value.trim() || "*",weight:$("channel-weight").valueAsNumber};
 readBounds("channel",rule);
 (s.data.graph_edits.channel_adjustments ||= []).push(rule);
 renderAuthoredRules();changePolicy();
};

window.addEventListener("strategy-updated", async()=>{
 if(s.dirty) {toast("Há alterações pendentes. Recarregue antes de salvar outra revisão.",true);return;}
 try {
  const response=await fetch("/api/data");
  if(!response.ok) throw Error("Não foi possível atualizar o perfil.");
  s.data=await response.json();
  selectProfile(s.data.profile_store.active_profile);
 } catch(error) {toast(error.message,true);}
});
window.onresize=draw;
fetch("/api/data").then(r=>{if(!r.ok)throw Error("Não foi possível carregar os dados do Buyer.");return r.json();}).then(d=>{s.data=d;init();}).catch(e=>toast(e.message,true));
})();
