// The stage form owns editable text. Keep graph metadata on its corresponding row.
const dreamStudio = (() => {
  const el = id => document.getElementById('ds-' + id);
  const read = () => _readDreamScenarioDocument();
  const json = value => JSON.stringify(value, null, 2);
  const rows = () => [...el('stages').querySelectorAll('[data-scenario-stage]')];
  let original, selected, generation = 0;
  function reset(doc = {}) {
    original = structuredClone(doc);
    studio.source = doc;
    selected = 0;
    generation++;
  }
  function example() {
    const stage = (id, name, dramatic_task, entry_pressure, exit_signs, destinations) => ({
      id, name, dramatic_task, entry_pressure, exit_signs,
      edges: destinations.map((to,i) => ({to, on_hit:'E' + (i+1)}))
    });
    return {
      id:'rain_manor', title:'雨夜庄园', graph_version:1, director:true,
      variables:[{id:'letter', label:'携带来信', type:'bool', initial:true, visibility:'public', writers:[]}],
      npcs:[{id:'keeper', name:'守门人', description:'提着一盏快要熄灭的灯。'}],
      assets:[{id:'seal', label:'带鸢尾印记的信封'}],
      private_truths:[{id:'sender', truth:'寄信人是失踪的钟表匠。'}],
      stages:[
        {...stage('hall','雨中来信','决定是否相信守门人','雨点打湿了信封。',['跟随守门人','独自调查'],['trust','alone']),
          variable_ids:['letter'], npc_ids:['keeper'], asset_ids:['seal']},
        stage('trust','灯下长廊','跟上灯光','门锁转动了。',['走进书房'],['study']),
        stage('alone','独自调查','比对印章','楼梯上传来脚步声。',['找到日记'],['study']),
        stage('study','午夜书房','读完来信','挂钟即将敲响。',['拆开信封'],[])
      ],
      collection:{carry:[], endings:[
        {id:'secret', kind:'hidden', requires:['alone'], title:'第十三响', text:'日记的最后一页藏着一把发条钥匙。', art:'moon'},
        {id:'home', kind:'normal', title:'雨停时', text:'窗外的马车已经到了。', art:'dawn'}
      ]}
    };
  }
  function diff(a,b,path='') {
    if (a === b) return [];
    if (a && b && typeof a === 'object' && typeof b === 'object' && Array.isArray(a) === Array.isArray(b)) {
      return [...new Set([...Object.keys(a), ...Object.keys(b)])].flatMap(k => diff(a[k],b[k],path ? path+'.'+k : k));
    }
    return [path+'\n− '+(json(a) ?? '无')+'\n＋ '+(json(b) ?? '无')];
  }
  function review(doc) {
    const changes = diff(original,doc);
    return !changes.length || confirm('确认覆盖已保存的剧本？\n\n'+changes.join('\n'));
  }
  const create = namespace => (tag, attrs={}, ...children) => {
    const node = namespace ? document.createElementNS(namespace, tag) : document.createElement(tag);
    for (const [name,value] of Object.entries(attrs)) node.setAttribute(name, value);
    node.append(...children);
    return node;
  };
  const element = create(null);
  const svg = create('http://www.w3.org/2000/svg');
  const button = (id,title) => element('button',{type:'button',class:'btn btn-ghost btn-sm',id:'ds-'+id},title);
  function render() {
    const root = el('studio');
    const token = ++generation;
    const doc = read();
    selected = Math.min(selected,doc.stages.length-1);
    const graph = doc.graph_version === 1;
    const toolbar = element('div', {class:'admin-toolbar'},element('strong', {}, '剧情编排'));
    if (!graph) toolbar.append(button('enable','转为剧情图'));
    if (!_dreamScenarioEditingId) toolbar.append(button('example','载入雨夜庄园'));
    toolbar.append(button('text','编辑全文 · JSON'),button('check','检查剧本'));
    root.replaceChildren(toolbar,element('div',{id:'ds-status',role:'status'}),
      element('div',{id:'ds-graph'}),element('div',{id:'ds-preview'}));
    if (el('example')) el('example').onclick = () => {
      if ((read().title || read().id || read().stages.some(s => s.dramatic_task)) && !confirm('用样例替换当前草稿？')) return;
      _applyDreamScenarioDocument(example());
    };
    if (!graph) el('enable').onclick = () => {
      const value = read();
      value.graph_version = 1;
      value.stages.forEach((s,i,list) => {s.edges = list[i+1] ? [{on_hit:'E1',to:list[i+1].id}] : [];});
      _applyDreamScenarioDocument(value);
    };
    const status = message => {el('status').textContent = message;};
    function report(error) {
      if (token !== generation) return;
      status(error.message);
      const index = read().stages.findIndex(s => error.message.includes('节点 '+s.id+' ') || error.message.includes('节点 '+s.id+'、'));
      if (index >= 0 && graph) {
        select(index);
        el('board').querySelector('[aria-pressed=true]').scrollIntoView({block:'nearest'});
      }
    }
    const validate = body => api('POST','/dream/scenarios/validate',body);
    function panel(text, accept, editable=false) {
      const output = editable ? element('textarea',{'aria-label':'剧本 JSON',rows:18}) : element('pre');
      el('preview').replaceChildren(output, ...(accept ? [button('accept','应用到草稿')] : []),
        button('discard','关闭，不应用'));
      if (editable) output.value = text;
      else output.textContent = text;
      el('discard').onclick = () => el('preview').replaceChildren();
      if (accept) el('accept').onclick = async () => {
        try { await accept(output); } catch(error) {report(error);}
      };
    }
    el('text').onclick = () => {
      const snapshot = json(read());
      panel(snapshot, async field => {
        const value = JSON.parse(field.value);
        if (_dreamScenarioEditingId && value.id !== _dreamScenarioEditingId) throw Error('编辑时不可变更剧本 ID');
        const result = await validate({document:value});
        if (!field.isConnected || token !== generation) return;
        if (snapshot !== json(read())) throw Error('表单已修改，请重新比对全文');
        _applyDreamScenarioDocument(result.document);
      },true);
    };
    async function run(kind) {
      const value = structuredClone(read()), index = selected, stage = value.stages[index];
      const preview = kind ? {kind, stage_id:stage.id} : undefined;
      status(kind === 'draft' ? '正在生成建议…' : '正在检查…');
      try {
        const result = await validate({document:value,preview});
        if (token !== generation) return;
        if (json(value) !== json(read()) || selected !== index) throw Error('剧本或选中节点已变更，请重试');
        status('校验通过 · '+value.stages.length+' 幕');
        if (kind === 'rehearse') panel(result.preview.prompt+'\n\n当前出口 · '+(result.preview.exits.join(' / ') || '无'));
        if (kind === 'draft') {
          const next = {...stage, ...result.preview};
          panel(diff(stage,next).join('\n') || '内容相同', () => {
            if (json(value) !== json(read())) throw Error('草稿已修改，请重新生成');
            value.stages[index] = next;
            _applyDreamScenarioDocument(value);
          });
        }
      } catch(error) { report(error); }
    }
    el('check').onclick = () => run();
    if (!graph) return;
    const links = svg('g');
    const arrow = svg('marker', {id:'ds-arrow',markerWidth:7,markerHeight:7,refX:6,refY:3,orient:'auto'},
      svg('polygon', {points:'0 0,6 3,0 6',fill:'currentColor'}));
    const board = element('div', {id:'ds-board'},
      svg('svg', {'aria-hidden':'true'},svg('defs', {}, arrow),links));
    el('graph').replaceChildren(
      element('p', {}, '拖动节点排版，点击编辑出口。空出口表示终幕。完成信号按文本顺序编号 E1、E2…'),
      element('div',{id:'ds-scroll'},board),element('div',{id:'ds-inspect'}));
    const points = doc.stages.map((s,i) => {
      const fallback = {x:20+(i%4)*180,y:24+Math.floor(i/4)*100};
      const p = s.layout;
      return p && [p.x,p.y].every(v=>Number.isInteger(v) && v>=0 && v<=5000) ? {...p} : fallback;
    });
    function draw() {
      board.style.width = Math.max(760,...points.map(p=>p.x+180))+'px';
      board.style.height = Math.max(235,...points.map(p=>p.y+90))+'px';
      const nodes = read().stages;
      const paths = [];
      nodes.forEach((stage,i) => stage.edges?.forEach(edge => {
        const a = points[i], b = points[nodes.findIndex(s=>s.id===edge.to)];
        if (!b) return;
        const x = a.x+70, y = a.y+45, end = b.x+70;
        paths.push(svg('path', {d:'M '+x+' '+y+' C '+x+' '+(y+60)+' '+end+' '+(b.y-60)+' '+end+' '+b.y,
          'marker-end':'url(#ds-arrow)'}));
      }));
      links.replaceChildren(...paths);
    }
    const buttons = points.map((p,i) => {
      const node = document.createElement('button');
      node.type = 'button';
      const s = doc.stages[i];
      node.dataset.node = s.id;
      node.textContent = (s.name || '未命名')+' · '+s.id;
      board.append(node);
      const position = () => {node.style.left = p.x+'px'; node.style.top = p.y+'px';};
      position();
      const row = rows()[i];
      const idInput = row.querySelector('[data-stage-id]');
      const nameInput = row.querySelector('[data-stage-name]');
      idInput.onchange = nameInput.onchange = () => {
        node.dataset.node = idInput.value.trim();
        node.textContent = (nameInput.value.trim() || '未命名')+' · '+node.dataset.node;
        select(i);
        draw();
      };
      node.onclick = () => select(i);
      node.onpointerdown = e => {
        if (e.button !== 0) return;
        node.setPointerCapture(e.pointerId);
        const dx = e.clientX-p.x, dy = e.clientY-p.y;
        const bound = x => Math.round(Math.max(0, Math.min(5000,x)));
        node.onpointermove = event => {
          p.x = bound(event.clientX-dx);
          p.y = bound(event.clientY-dy);
          rows()[i]._stageSource.layout = {...p};
          position();
          draw();
        };
        node.onlostpointercapture = () => {node.onpointermove = null;};
      };
      return node;
    });
    function select(i) {
      selected = i;
      buttons.forEach((b,k) => b.setAttribute('aria-pressed',String(k===i)));
      el('preview').replaceChildren();
      const form = el('inspect'), current = rows()[i]._stageSource;
      form.replaceChildren(element('div', {class:'admin-toolbar'},
        element('strong', {}, read().stages[i].id), button('goto','编辑幕文'),
        button('add-edge','＋ 出口'),button('rehearse','单幕试演'),button('draft','AI 草稿预览')));
      el('goto').onclick = () => rows()[i].querySelector('[data-stage-name]').focus();
      el('rehearse').onclick = () => run('rehearse');
      el('draft').onclick = () => run('draft');
      el('add-edge').onclick = () => {
        current.edges.push({on_hit:'E1',to:read().stages[i+1]?.id || ''});
        select(i);
        draw();
      };
      current.edges.forEach((edge,k) => {
        const line = document.createElement('div');
        line.className = 'admin-toolbar';
        for (const [field,label] of [['on_hit','信号'],['to','目标 ID'],['requires','前置节点，逗号分隔'],['priority','优先级'],['until','轮数上限']]) {
          const input = document.createElement('input');
          input.setAttribute('aria-label',label);
          input.placeholder = label;
          input.value = edge[field] ?? '';
          input.oninput = () => {
            const v = input.value.trim();
            if (!v) delete edge[field];
            else if (field==='requires') edge[field] = v.split(/[,，]/).map(x=>x.trim());
            else edge[field] = ['priority','until'].includes(field) ? Number(v) : v;
            draw();
          };
          line.append(input);
        }
        const remove = document.createElement('button');
        remove.type = 'button';
        remove.textContent = '删除出口';
        remove.className = 'btn btn-sm btn-ghost';
        remove.onclick = () => {current.edges.splice(k,1);select(i);draw();};
        line.append(remove);
        form.append(line);
      });
      for (const [key,ref,label] of [['variables','variable_ids','变量'],['npcs','npc_ids','NPC'],['assets','asset_ids','素材']]) {
        const group = document.createElement('fieldset');
        group.append(element('legend', {}, label+' · 本幕引用'));
        (studio.source[key] || []).forEach(item => {
          const tag = document.createElement('label');
          const check = document.createElement('input');
          check.type = 'checkbox';
          check.checked = current[ref]?.includes(item.id) || false;
          check.onchange = () => {
            current[ref] = check.checked ? [...(current[ref] || []),item.id] : current[ref].filter(x=>x!==item.id);
          };
          tag.append(check,item.name || item.label,' · ',item.id);
          group.append(tag);
        });
        const edit = document.createElement('button');
        edit.type = 'button';
        edit.className = 'btn btn-ghost btn-sm';
        edit.textContent = '编辑'+label+'库';
        edit.onclick = () => {
          const sample = example()[key];
          panel(json(studio.source[key] || sample), async field => {
            const value = read();
            value[key] = JSON.parse(field.value);
            const snapshot = json(read());
            const result = await validate({document:value});
            if (!field.isConnected || token !== generation) return;
            if (snapshot !== json(read())) throw Error('表单已修改，请重试');
            _applyDreamScenarioDocument(result.document);
          },true);
        };
        group.append(edit);
        form.append(group);
      }
    }
    draw();
    select(selected);
  }
  const studio = {source:{},reset,render,review};
  return studio;
})();
