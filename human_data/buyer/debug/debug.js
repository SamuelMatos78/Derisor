'use strict';
const $=id=>document.getElementById(id),number=new Intl.NumberFormat('pt-BR',{maximumFractionDigits:3}),pct=new Intl.NumberFormat('pt-BR',{style:'percent',maximumFractionDigits:2});
const fmt=n=>typeof n==='number'&&Number.isFinite(n)?number.format(n):'—';
const stages={skip:'Comparando jogar / pular a blind',pack_choice:'Avaliando escolhas reveladas do pack',normalizing:'Validando estado público',baseline:'Calculando referência sem compra',evaluating:'Avaliando oferta',pair:'Comparando combinação de itens',joint_observed_row:'Avaliando compras conjuntas nos slots visíveis',pack:'Avaliando conteúdo possível do pack',reroll:'Calculando benefício e custo do reroll',ranked:'Comparando planos finais',candidate:'Plano calculado',connections:'Calculando conexões da build',market_layout:'Testando cenário da loja',statistics:'Calculando respostas C',priority_cache:'Organizando a prioridade em cache'};
let state=null,selected=null,lastVersion=-1;
function node(tag,text,cls){const e=document.createElement(tag);if(text!==undefined)e.textContent=text;if(cls)e.className=cls;return e;}
function image(name){const img=document.createElement('img');img.src='/images/'+encodeURIComponent(name+'.png');img.alt=name;img.onerror=()=>{img.hidden=true;};return img;}
function title(plan){const name=plan.items?.length?plan.items.map(x=>x.name||x.id).join(' + '):'Economizar';const sold=(plan.sell_ids||[]).map(id=>state?.context?.jokers?.find(j=>j.id===id)?.name||id);return name+(sold.length?' · vender '+sold.join(', '):'');}
function metric(parent,label,value){const d=node('div',undefined,'metric');d.append(node('span',label),node('span',value));parent.append(d);}
function compareReason(plans){if(!plans.length)return 'Nenhum plano de compra disponível.';const winner=plans[0],other=plans[1];if(!other)return 'Único plano elegível disponível.';if((winner.native_eligible!==false)!==(other.native_eligible!==false))return 'A elegibilidade nativa decide antes das dimensões numéricas.';if(winner.dominated!==other.dominated)return 'O plano seguinte é dominado na comparação de Pareto.';if(winner.rank&&other.rank){const i=winner.rank.findIndex((v,k)=>v!==other.rank[k]);if(i>=0)return 'Primeiro desempate contra “'+title(other)+'”: '+state.selection_order[i]+'.';}return 'A ordem é a emitida pelo Buyer. O registro disponível não contém todas as dimensões para explicar o desempate.';}
function contextualPlan(box,plan){
 const boss=plan.announced_boss_guard||plan.prediction?.announced_boss_guard;
 if(boss){box.append(node('h3','Boss já anunciado: '+boss.boss));metric(box,'Política de um único tipo',boss.fixed_type||'Sem tipo viável');metric(box,'Conclusão no modelo IID',pct.format(boss.model_clear_probability));metric(box,'Pontos por distribuição de mãos',fmt(boss.mean_native_points_per_deal));box.append(node('small',boss.scope||'','muted'));}
 if(plan.liquidation){box.append(node('h3','Recuperar dinheiro do pack pago'));metric(box,'Pegar e vender',plan.liquidation.name+' → $ '+fmt(plan.liquidation.sell_value));box.append(node('small','Aguardar aquisição, conferir preço e vender pela API; nenhum efeito desconhecido entra na pontuação.','muted'));}
 if(plan.purchase_order){box.append(node('h3','Abrir o Tarot antes das outras compras'));metric(box,'Compras observadas planejadas',(plan.planned_followup||[]).map(x=>x.name).join(' + '));metric(box,'Vantagem esperada da opção de caixa','$ '+fmt(plan.purchase_order.cash_option_advantage));box.append(node('small','Só o pack é executado agora. O lucro é probabilístico; a loja será reavaliada após o resultado.','muted'));}
}
function inspect(){const box=$('inspection');box.replaceChildren();const plans=state?.candidates||[],plan=plans.find(x=>x.plan_id===selected);if(!plan){box.append(node('p','Selecione um candidato para inspecionar.','muted'));return;}const hero=node('div',undefined,'hero');if(plan.items?.[0])hero.append(image(plan.items[0].name));hero.append(node('strong',title(plan)));box.append(hero);contextualPlan(box,plan);const p=plan.prediction||{};box.append(node('h3','Comparação efetivamente calculada'));metric(box,'Custo líquido','$ '+fmt(plan.net_cost));metric(box,'Intervalo de conclusão',p.clear_probability_interval?.map(x=>pct.format(x)).join(' — ')||'—');metric(box,'Utilidade no horizonte',fmt(p.discounted_clearance_utility));metric(box,'Pontos por mão',fmt(p.mean_score_per_played_hand));metric(box,'Mãos previstas usadas',fmt(p.expected_hands_used_next_blind));metric(box,'Pontos acumulados / rodada',fmt(p.mean_round_score));metric(box,'Diferença de pontos acumulados',fmt(plan.delta_score));metric(box,'Renda de mãos restantes','$ '+fmt(p.expected_unused_hand_income));metric(box,'Riqueza final com revenda','$ '+fmt(p.terminal_liquidation_wealth));metric(box,'Caixa final','$ '+fmt(p.terminal_cash));metric(box,'Pareto',plan.dominated?'Dominado':'Não dominado / em avaliação');
box.append(node('h3','Prioridade lexicográfica efetiva'));for(let i=0;i<(plan.rank||[]).length;i++)metric(box,state.selection_order[i],typeof plan.rank[i]==='number'?fmt(plan.rank[i]):String(plan.rank[i]));if(plan.evaluation_cache){metric(box,'Consulta da projeção',plan.evaluation_cache.status||'—');box.append(node('small',plan.evaluation_cache.key||'','hash'));}growth(box,p);graphDetails(box,plan);if(plan.random_effect){const r=plan.random_effect;metric(box,'Ganho aleatório no grafo',fmt(r.gain));if(r.success_probability!==undefined)metric(box,'Chance do efeito',pct.format(r.success_probability));metric(box,'Recursos / oportunidade',fmt(r.resource));box.append(node('small',r.scope||'','muted'));}box.append(node('h3','Conexões na build observada'));if(plan.sell_ids?.length)box.append(node('p','O potencial abaixo descreve a oferta antes das vendas; os valores nativos acima já consideram os coringas vendidos.','muted'));let found=false;for(const item of plan.items||[]){const row=state.graph?.ranking?.find(r=>r.name===item.name);if(!row)continue;found=true;metric(box,item.name+' · potencial inicial',fmt(row.strength));for(const own of row.intrinsic?.terms||[]){const e=node('div',undefined,'edge');e.append(node('b',own.event+' · '+fmt(own.strength)),node('small',own.formula||'Crescimento condicional'),node('small',own.condition||''));box.append(e);}for(const edge of row.edges||[]){for(const t of edge.terms||[]){const e=node('div',undefined,'edge'+(t.strength<0?' negative':''));e.append(node('b',edge.with+' · '+t.channel+' · '+fmt(t.strength)),node('small',t.formula||''));if(t.events!==undefined)e.append(node('small','Eventos: '+fmt(t.events)+' · unidade: '+(t.unit||'—')));if(t.gain!==undefined)e.append(node('small','Ganho condicional: '+fmt(t.gain)+' '+(t.unit||'')));e.append(node('small',t.condition||''));box.append(e);}}}if(!found)box.append(node('p','O registro não contém o detalhamento das conexões deste plano. Ative --buyer-debug para capturar a avaliação em andamento.','muted'));box.append(node('p','Potencial de conexão organiza avaliações; os critérios acima decidem a compra.','muted'));}

const stageInfo={
 waiting:{label:'AGUARDANDO',title:'Esperando o próximo cálculo',copy:'O estado da partida e os planos vão aparecer aqui conforme o Buyer os publica.',step:0},
 normalizing:{label:'LENDO O ESTADO',title:'Conferindo o cenário observado',copy:'Valida os dados públicos e prepara a referência da build atual.',step:0},
 baseline:{label:'MEDINDO A BUILD',title:'Calculando a referência sem compra',copy:'Mede a força e os recursos atuais para comparar cada mudança com a mesma base.',step:0},
 statistics:{label:'MEDIÇÃO NATIVA',title:'Atualizando as estatísticas do motor C',copy:'Registra chamadas, reutilizações e supressões observadas durante as avaliações.',step:2},
 policy:{label:'ORDEM DE BUSCA',title:'Preparando a prioridade de avaliação',copy:'A prioridade agenda quais itens merecem análise primeiro; ela não substitui o critério final de compra.',step:1},
 priority_cache:{label:'FILA DO GRAFO',title:'Organizando itens pela prioridade em cache',copy:'O grafo estima relevância e sinergias para ordenar as avaliações de forma econômica.',step:1},
 connections:{label:'LENDO SINERGIAS',title:'Mapeando conexões com a build',copy:'Calcula progressão e parceiros futuros condicionais a partir do estado observado.',step:1},
 evaluating:{label:'AVALIANDO OFERTA',title:'Medindo uma compra observada',copy:'Compara custo, elegibilidade, resposta nativa e efeitos conhecidos deste item.',step:2},
 pair:{label:'TESTANDO COMBINAÇÃO',title:'Verificando a combinação de itens',copy:'Mede se a combinação melhora a build e se permanece elegível dentro dos recursos observados.',step:2},
 joint_observed_row:{label:'COMBINAÇÃO DA LOJA',title:'Comparando compras nos slots visíveis',copy:'Avalia conjuntos de itens da loja usando a carteira e os espaços disponíveis.',step:2},
 pack:{label:'PREVENDO PACK',title:'Estimando o valor do pack',copy:'Resume as possibilidades do pack pelo grafo; cenários hipotéticos não viram buscas de estados sucessores.',step:2},
 market_layout:{label:'CENÁRIO DE MERCADO',title:'Comparando uma composição possível',copy:'Esta composição é uma estimativa de mercado pelo grafo, usada para avaliar oportunidade e reroll.',step:2},
 pack_choice:{label:'PACK ABERTO',title:'Comparando as cartas reveladas',copy:'O pack já está pago. Compara os itens que apareceram e a utilidade de cada escolha.',step:2},
 skip:{label:'DECISÃO DE BLIND',title:'Comparando jogar com pular',copy:'Pesa a recompensa do Skip contra a blind seguinte e a loja que seria deixada para trás.',step:2},
 reroll:{label:'REROLL',title:'Calculando custo e oportunidade',copy:'Compara o preço do reroll com a chance de encontrar opções melhores nos slots renovados.',step:2},
 candidate:{label:'PLANO CALCULADO',title:'Um candidato foi medido',copy:'O plano entrou na comparação; o Buyer ainda pode avaliar outros antes de decidir.',step:2},
 ranked:{label:'SELEÇÃO FINAL',title:'Ordenando os planos elegíveis',copy:'Aplica a prioridade lexicográfica publicada e seleciona o plano recomendado.',step:3},
 excluded:{label:'FORA DA COMPARAÇÃO',title:'Registrando uma exclusão',copy:'Um item não entrou nos planos por uma regra de elegibilidade ou cobertura explícita.',step:2}
};
function publicName(item){return typeof item==='string'?item:(item?.name||item?.id||'Item observado');}
function publicItem(item){if(typeof item==='string')return {name:item};if(!item)return {name:'Item observado'};return item;}
function visualCard(raw,kind='incoming'){
 const item=publicItem(raw),name=publicName(item),card=node('div',undefined,'mind-card '+kind+(item.debuffed?' debuffed':'')),label=node('span',item.kind||item.set||'','card-kind'),art=node('div',undefined,'item-art'),fallback=node('span',(name||'?').trim().slice(0,1).toUpperCase(),'fallback'),img=image(name);
 if(label.textContent)card.append(label);art.append(fallback,img);img.onload=()=>fallback.hidden=true;img.onerror=()=>{img.hidden=true;fallback.hidden=false;};card.append(art,node('span',name,'item-name'));card.title=name+(item.kind?' · '+item.kind:'');return card;
}
function renderRail(id,items,kind,emptyTitle,emptyCopy){
 const rail=$(id);rail.replaceChildren();if(items.length){for(const item of items.slice(0,8))rail.append(visualCard(item,kind));return;}
 const empty=node('div',undefined,'empty-lane');empty.append(node('b','·'),node('span',emptyTitle+(emptyCopy?' · '+emptyCopy:'')));rail.append(empty);
}
function currentItems(data){
 const p=data.progress||{},report=data.report||{};
 if(p.stage==='candidate'&&p.plan?.items)return p.plan.items.length?p.plan.items:(p.plan.action==='save'?[{name:'Economizar',kind:'Plano'}]:[]);
 if(p.items?.length)return p.items.map(name=>({name}));
 if(p.offer)return [p.offer];
 if(p.plan?.items?.length)return p.plan.items;
 const recommended=(report.buylist||[]).find(x=>x.plan_id===report.recommended)||(report.buylist||[])[0];
 if(recommended?.items?.length)return recommended.items;
 if(recommended?.action==='save')return [{name:'Economizar',kind:'Plano'}];
 if(p.stage==='skip'&&data.context?.blind?.name)return [{name:data.context.blind.name,kind:'Blind'}];
 if(data.report_kind==='pack_decision'&&report.action){const action=report.action,match=(data.context?.pack_cards||[]).find(x=>x.id===action.id);return match?[match]:[];}
 if(data.report_kind==='skip_decision'&&report.action?.blind)return [{name:report.action.blind+' Blind',kind:report.action.type==='skip_blind'?'PULAR':'JOGAR'}];
 if(data.report_kind==='held_consumable_decision'&&report.action){const match=(data.context?.consumables||[]).find(x=>x.id===report.action.id);return match?[match]:[];}
 return [];
}
function renderFlow(active,finished){
 const labels=['Estado observado','Grafo e prioridade','Avaliação de opções','Ordem lexicográfica'];const flow=$('thinking-flow');flow.replaceChildren();
 labels.forEach((label,index)=>{const done=finished||index<active,isActive=!finished&&index===active,step=node('div',undefined,'flow-step'+(done?' done':'')+(isActive?' active':''));step.append(node('span',done?'✓':String(index+1),'flow-dot'),node('b',label));flow.append(step);});
}
function renderThinking(data){
 const p=data.progress||{},report=data.report||{},stage=p.stage||'waiting',meta=stageInfo[stage]||stageInfo.waiting,stats=data.statistics||report.evaluation_statistics||{};
 const isDecision=Boolean(data.report&&data.status==='Decisão calculada'),active=isDecision?3:meta.step;
 $('thinking-title').textContent=isDecision?'Decisão pronta':meta.title;$('thinking-stage').textContent=isDecision?'DECISÃO CALCULADA':meta.label;
 let copy=isDecision?(report.reason||report.reroll?.reason||'O Buyer terminou a avaliação e publicou a ação recomendada.'):meta.copy;
 if(stage==='evaluating'&&p.offer?.name)copy+=' Oferta atual: '+p.offer.name+'.';
 if(stage==='pair'&&p.items?.length)copy+=' Par em análise: '+p.items.join(' + ')+'.';
 if(stage==='market_layout'&&p.forecast)copy+=' '+p.forecast+(p.graph_only?' · estimativa apenas pelo grafo.':'')+'.';
 if(stage==='candidate'&&p.plan)copy+=' Plano: '+title(p.plan)+'.';
 $('thinking-copy').textContent=copy;
 const plans=data.candidates||[];$('thinking-count').textContent=isDecision?(report.buylist?.length||plans.length)+' planos comparados':plans.length+' planos calculados';
 renderFlow(active,isDecision);
 const owned=[...(data.context?.jokers||[]).map(x=>({...x,kind:'Joker'})),...(data.context?.consumables||[]).map(x=>({...x,kind:x.kind||'Consumível'}))];
 renderRail('build-cards',owned,'owned','A build está vazia','sem itens observados');$('build-count').textContent=(data.context?.jokers?.length||0)+' coringas · '+(data.context?.consumables?.length||0)+' consumíveis';
 let items=currentItems(data),kind='incoming',label='PLANO EM ANÁLISE',note='hipótese atual',bridge='avaliando';
 if(stage==='market_layout'){kind='market';label='LOJA HIPOTÉTICA';note=(p.layout_index||0)+' de '+(p.layout_count||0)+' cenários';bridge='oportunidade';}
 else if(stage==='priority_cache'){label='FILA PRIORITÁRIA';note='itens em cache';bridge='grafo → fila';if(!items.length)items=(data.priority_cache?.entries||[]).slice(0,3).map(x=>({name:x.name,kind:'Fila'}));}
 else if(stage==='connections'){label='PARCEIROS DO GRAFO';note='sinergias estimadas';bridge='build ↔ futuro';if(!items.length)items=(data.graph?.ranking||[]).slice(0,3).map(x=>({name:x.name,kind:'Grafo'}));}
 else if(isDecision){label='RECOMENDAÇÃO';note=report.recommended_action||report.action?.type||'plano selecionado';bridge='escolha';kind='incoming';}
 else if(stage==='pack_choice'){label='ITENS REVELADOS';note='pack já pago';bridge='escolhendo';if(!items.length)items=data.context?.pack_cards||[];}
 else if(stage==='skip'){label='BLIND / RECOMPENSA';note='jogar ou pular';bridge='troca';}
 else if(stage==='candidate'){label='PLANO CALCULADO';note='ainda em comparação';bridge='medido';}
 $('plan-lane-title').textContent=label;$('plan-lane-note').textContent=note;$('bridge-label').textContent=bridge;
 const soldId=p.sell||p.plan?.sell_ids?.[0]||(isDecision?((report.buylist||[]).find(x=>x.plan_id===report.recommended)||{}).sell_ids?.[0]:null);
 if(items.length&&soldId){const sold=(data.context?.jokers||[]).find(x=>x.id===soldId);if(sold)items=[...items,{...sold,kind:'VENDER'}];}
 renderRail('plan-cards',items,kind,stage==='baseline'?'Nenhuma compra':'Aguardando plano',stage==='baseline'?'medindo a referência':'os itens aparecem durante a avaliação');
 if(soldId)$('bridge-icon').textContent='⇄';else if(stage==='skip')$('bridge-icon').textContent='↘';else $('bridge-icon').textContent='→';
 const lp=$('layout-progress'),hasLayout=stage==='market_layout'&&p.layout_count>0;lp.hidden=!hasLayout;if(hasLayout){const index=Math.max(0,Math.min(p.layout_index||0,p.layout_count));$('layout-copy').textContent=(p.graph_only?'Estimativa pelo grafo':'Avaliação de cenário')+(p.forecast?' · '+p.forecast:'');$('layout-count').textContent=index+' / '+p.layout_count;$('layout-fill').style.width=(100*index/p.layout_count)+'%';}
 const suppressed=Object.values(stats.suppressed||{}).reduce((sum,value)=>sum+(typeof value==='number'?value:0),0),priority=data.selection_order?.[0]||report.selection_order?.[0]||'—',cacheHits=stats.projection_hits||0,graphCount=data.graph?.ranking?.length||data.graph?.connections?.length||0;
 const mechanisms=[['G','GRAFO',stage==='connections'?graphCount+' sinais no mapa de conexões':(data.graph?'conexões condicionais calculadas':'prioriza sinergias e progressão')],['↕','PRIORIDADE',priority],['∿','SUPRESSÃO / CACHE',fmt(suppressed)+' supressões · '+fmt(cacheHits)+' projeções reutilizadas']];
 const box=$('mechanisms');box.replaceChildren();for(const [icon,name,detail] of mechanisms){const row=node('div',undefined,'mechanism');row.append(node('span',icon,'mechanism-icon'));const text=node('div');text.append(node('b',name),node('small',detail));row.append(text);box.append(row);}
}

function render(data){state=data;$('light').className='online';$('connection').textContent='Monitor conectado';$('mode').textContent=data.mode==='record'?'REGISTRO · somente leitura':'AO VIVO';$('ante').textContent=data.context.ante??'—';$('money').textContent=data.context.money===undefined?'—':'$ '+fmt(data.context.money);$('phase').textContent=[data.context.blind?.name||data.context.blind?.on_deck,data.context.phase].filter(Boolean).join(' / ')||'—';$('resources').textContent=(data.context.hands_left??'—')+' / '+(data.context.discards_left??'—');$('status').textContent=data.status;const p=data.progress||{};$('checking').textContent=(stages[p.stage]||'Aguardando eventos do Buyer')+(p.offer?' · '+p.offer.name:'')+(p.items?' · '+p.items.join(' + '):'')+(p.sell?' · vender '+(data.context.jokers?.find(j=>j.id===p.sell)?.name||p.sell):'')+(p.forecast?' · '+p.forecast+' · cenário '+p.layout_index+'/'+p.layout_count:'')+(p.native_calls!==undefined?' · '+fmt(p.native_calls)+' chamadas nativas':'');$('updated').textContent=data.updated_at?'Atualizado '+new Date(data.updated_at).toLocaleTimeString('pt-BR'):'—';const plans=data.candidates||[],report=data.report;$('count').textContent=plans.length+' planos avaliados';$('order-note').textContent=report?.buylist?.length?'Ordem final do Buyer':'Ordem de avaliação';$('empty').hidden=plans.length>0;const body=$('plans');body.replaceChildren();if(!plans.some(p=>p.plan_id===selected))selected=plans[0]?.plan_id;
for(const plan of plans){const tr=node('tr');tr.classList.toggle('selected',plan.plan_id===selected);tr.classList.toggle('best',plan.plan_id===report?.recommended);const cell=node('td'),name=node('div',undefined,'item-name');if(plan.items?.[0])name.append(image(plan.items[0].name));const label=node('span',title(plan));label.append(node('small',plan.dominated?'Dominado':plan.plan_id===report?.recommended?'Recomendado':plan.plan_id));name.append(label);cell.append(name);tr.append(cell);const v=plan.prediction||{};for(const value of ['$ '+fmt(plan.net_cost),v.clear_probability_interval?pct.format(v.clear_probability_interval[0]):'—',fmt(plan.graph_value?.total??v.discounted_clearance_utility),fmt(v.mean_score_per_played_hand),'$ '+fmt(v.terminal_cash)])tr.append(node('td',value));tr.onclick=()=>{selected=plan.plan_id;render(state);};body.append(tr);}
$('verdict').hidden=!report;if(report){$('choice').textContent=report.recommended_action==='reroll_shop'?'Rerrolar a loja':report.action?JSON.stringify(report.action):title(plans.find(p=>p.plan_id===report.recommended)||plans[0]||{});$('why').textContent=report.reason||(report.recommended_action==='reroll_shop'?report.reroll?.reason:compareReason(plans))||'Consulte os valores abaixo.';}
const reroll=$('reroll');reroll.replaceChildren();if(report?.reroll){const r=report.reroll;metric(reroll,'Recomendação',r.recommended?'Rerrolar':'Manter plano observado');metric(reroll,'Custo observado','$ '+fmt(r.cost));reroll.append(node('p',r.reason||r.status||''));const details=node('details');details.append(node('summary','Ver cálculo disponível'),node('pre',JSON.stringify(r,null,2)));reroll.append(details);if(r.classified_item_cache?.length){const d=node('details');d.append(node('summary','Itens testados em cache para o reroll'));for(const item of r.classified_item_cache){d.append(node('b',item.name+' · $ '+fmt(item.cost)),node('p',(item.favorable===undefined?(item.supported?'Estimativa do grafo':'Sem modelo executável'):(item.favorable?'Favorável':'Não supera a referência'))+' · prioridade '+(item.priority||[item.graph_gain]).map(fmt).join(' / ')));}reroll.append(d);}}else if(report?.alternatives){reroll.append(node('pre',JSON.stringify(report.alternatives,null,2)));}else if(report?.prediction){metric(reroll,'Pontos / rodada previstos',fmt(report.prediction.mean_round_score));metric(reroll,'Utilidade no horizonte',fmt(report.prediction.discounted_clearance_utility));metric(reroll,'Caixa final','$ '+fmt(report.prediction.terminal_cash));}else reroll.append(node('p','Aguardando avaliação de reroll / skip.'));
const excluded=$('excluded');excluded.replaceChildren();for(const x of report?.excluded||[]){excluded.append(node('b',x.name||x.id),node('p',(x.reasons||[x.reason]).filter(Boolean).join(' · ')));}if(!(report?.excluded||[]).length)excluded.append(node('p','Nenhuma exclusão registrada.'));if(report?.limitations?.length){const d=node('details');d.append(node('summary','Limites do modelo'),node('pre',report.limitations.join('\n')));excluded.append(d);}$('raw').textContent=JSON.stringify({progress:data.progress,statistics:data.statistics,priority_cache:data.priority_cache,graph:data.graph,report:data.report,events:data.events},null,2);renderThinking(data);diagnostics();inspect();tick();}
function tick(){if(!state)return;const seconds=state.seconds??(state.started_at?(Date.now()/1000-state.started_at):null);$('elapsed').textContent=seconds===null?'—':fmt(Math.max(0,seconds))+' s';}
async function poll(){try{const response=await fetch('/api/state',{cache:'no-store'});if(!response.ok)throw Error('HTTP '+response.status);const data=await response.json();if(data.version!==lastVersion){lastVersion=data.version;render(data);}else{$('light').className='online';$('connection').textContent='Monitor conectado';}}catch(error){$('light').className='';$('connection').textContent='Monitor desconectado · '+error.message;}setTimeout(poll,600);}
setInterval(tick,1000);poll();

function growth(box,p){
 const g=p.tarot_projection;if(!g)return;box.append(node('h3','Crescimento com Tarôs'));
 if(g.status!=='conditional'){box.append(node('p',g.reason||g.status));return;}
 metric(box,'Política no horizonte',g.selected==='funded_opportunities'?'Encontros financiados':'Sem compras futuras');
 metric(box,'Utilidade com contador congelado',fmt(g.frozen?.discounted_clearance_utility));
 metric(box,'Utilidade com encontros e custos',fmt(g.funded?.discounted_clearance_utility));
 metric(box,'Gasto futuro esperado','$ '+fmt(g.expected_spending));
 const table=node('table'),head=node('tr');for(const x of ['Rodada','Meta','Chegar até aqui','Contador médio','Nenhum Tarot novo'])head.append(node('th',x));table.append(head);
 for(const r of g.rounds||[]){const tr=node('tr');for(const v of [r.round+1,fmt(r.target),pct.format(r.reach_probability),fmt(r.mean_tarot_usage),pct.format(r.probability_no_additional_tarot)])tr.append(node('td',v));table.append(tr);}box.append(table);
 const d=node('details');d.append(node('summary','Distribuição dos contadores, custos e condições'),node('pre',JSON.stringify(g,null,2)));box.append(d);
}
function diagnostics(){
 const work=$('work'),queue=$('priority');work.replaceChildren();queue.replaceChildren();const st=state.statistics||state.report?.evaluation_statistics;
 if(st){metric(work,'Chamadas C / orçamento',fmt(st.native_calls)+' / '+fmt(st.native_limit));metric(work,'Projeções reaproveitadas',fmt(st.projection_hits));
 const r=st.request||{};if(r.jokers)work.append(node('p',(state.report?'Última build testada: ':'Build em teste: ')+r.jokers.join(' + ')));
 metric(work,'Meta / mãos / descartes',[r.target,r.hands,r.discards].map(fmt).join(' / '));metric(work,'Carteira / contador Tarot','$ '+fmt(r.money)+' / '+fmt(r.tarot_usage));
 if(r.horizon_target!==undefined)metric(work,'Meta do horizonte / contador em teste',fmt(r.horizon_target)+' / '+fmt(r.model_tarot_counter));
 metric(work,'Consulta da projeção',r.status||'—');if(r.key)work.append(node('small',r.key,'hash'));
 if(r.sampled_hand){const d=node('details');d.append(node('summary','Última mão sintética avaliada no C'),node('pre',JSON.stringify(r.sampled_hand,null,2)));work.append(d);}
 for(const [key,value] of Object.entries(st.cache_entries||{}))metric(work,'Cache · '+key,fmt(value));
 const names={owned_native_ablation_queries:'Coringas atuais medidos no C',owned_native_ablation_cache_hits:'Reusos da medição dos coringas atuais',hypothetical_native_forecasts_avoided:'Itens hipotéticos avaliados só no grafo',bounded_round_aggregations:'Distribuições resolvidas por limites',unreachable_horizon_rounds:'Rodadas inalcançáveis eliminadas',unreachable_tarot_horizon_rounds:'Rodadas Tarot inalcançáveis eliminadas',native_actions_reused_by_surface:'Seleções cobertas por resposta equivalente',native_response_surface_hits:'Reusos da curva de resposta',counter_snapshots_built:'Estados C de contadores construídos',counter_snapshots_reused:'Estados C reutilizados para outros contadores',cached_counter_responses:'Distribuições de contadores reutilizadas'};
 for(const [key,value] of Object.entries(st.suppressed||{}))if(value)metric(work,names[key]||key,fmt(value));
 }else work.append(node('p','Registro sem estatísticas do avaliador.'));
 const cache=state.priority_cache||state.report?.priority_cache;
 if(cache){metric(queue,'Acertos / cálculos de prioridade',fmt(cache.hits)+' / '+fmt(cache.misses));metric(queue,'Combinações em cache',fmt(cache.pair_entries));
 for(const r of [...(cache.entries||[])].sort((a,b)=>(b.schedule_priority?.[0]||0)-(a.schedule_priority?.[0]||0))){const item=node('div',undefined,'edge');item.append(node('b',r.name+' · '+(r.schedule_priority||[]).map(fmt).join(' / ')),node('small','Ante '+r.ante+' · $ '+fmt(r.money)),node('small',r.cache_key,'hash'));queue.append(item);}
 queue.append(node('p','O potencial ordena avaliações. A prioridade nativa dos planos decide compras; equivalências e limites justificam a supressão.','muted'));
 }else queue.append(node('p','Registro antigo sem cache de prioridade.'));
}

function graphDetails(box,plan){
 const g=plan.graph_value;if(!g)return;
 box.append(node('h3','Grafo que decide a compra'));
 metric(box,'Resposta atual medida no C · log',fmt(g.native_log_response));
 metric(box,'Variação de crescimento / opções futuras',fmt(g.continuation_delta));
 metric(box,'Oportunidade estimada do mercado',fmt(g.market_gain));
 metric(box,'Valor total para seleção',fmt(g.total));
 metric(box,'Orçamento futuro condicional','$ '+fmt(g.conditional_funding));
 if(g.repair_mode)box.append(node('p','Modo de recuperação: a build atual não conclui a blind no modelo; melhorar a resposta imediata tem prioridade.'));
 box.append(node('h3','Parceiros futuros ponderados por raridade'));
 for(const p of (g.future_partners||[]).slice(0,12)){const row=node('div',undefined,'edge');row.append(node('b',p.name+' · '+(p.rarity||'consumível')),node('small','P/slot '+pct.format(p.probability_per_slot)+' · P/encontro '+pct.format(p.probability_before_end)),node('small','Valor condicional '+fmt(p.value)+' · preço $ '+fmt(p.price)),node('small',(p.channels||[]).join(' · ')));box.append(row);}
 const details=node('details');details.append(node('summary','Fórmulas, crescimento e opções completas'),node('pre',JSON.stringify(g,null,2)));box.append(details);
 box.append(node('p','Atração é uma estimativa estrutural. O parceiro não é considerado comprado; o motor verifica as ações quando os itens são observados.','muted'));
}
