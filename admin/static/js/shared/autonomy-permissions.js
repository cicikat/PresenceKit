const AutonomyPermissions = (() => {
  function action(tag, name, args, label) {
    const el = document.createElement(tag);
    el.type = tag === 'button' ? 'button' : 'checkbox';
    if (label) {
      el.className = 'btn btn-ghost btn-sm';
      el.textContent = label;
    }
    el.dataset.action = name;
    el.dataset.actionArgs = JSON.stringify(args);
    return el;
  }

  function capabilityRow(tr, row, charId) {
    const grant = row.grant || {};
    const id = row.capability_id;
    tr.insertCell().textContent = id;
    tr.insertCell().textContent = row.system_available ? '是' : '否';
    const cell = tr.insertCell();
    cell.textContent = grant.allowed ? (row.mutable_by_agent && grant.mutable_by_agent ? '可修改' : '仅用户可改') : '未授权';
    const constraints = document.createElement('small');
    constraints.textContent = JSON.stringify(grant.constraints || {});
    cell.append(document.createElement('br'), constraints);
    tr.insertCell().textContent = String(row.agent_selected_state ?? '默认');
    tr.insertCell().textContent = row.locked ? '已锁定' : '开放';
    const controls = tr.insertCell();
    controls.className = 'actions';
    const button = (key, label) => controls.append(action('button', 'selfManagementChange',
      [key, id, !!row.mutable_by_agent, charId], label));
    button('grant', '授权');
    button('revoke', '撤销授权');
    if (row.user_lockable !== false) button(row.locked ? 'unlock' : 'lock', row.locked ? '解锁' : '锁定');
    button('restore', '恢复');
    button('undo', '撤销上一步');
  }

  function toolRow(tr, row) {
    const denial = {globally_disabled:'工具总开关已关', self_capability_disabled:'能力授权被撤销', schema_unavailable:'本角色/模式未暴露'};
    tr.insertCell().textContent = row.name;
    const toggle = action('input', 'autonomyToolToggle', [row.name]);
    toggle.checked = !!row.autonomy_allowlist;
    toggle.setAttribute('aria-label', row.name);
    tr.insertCell().append(toggle);
    tr.insertCell().textContent = row.effect === 'write' ? '会写入' : '只读';
    tr.insertCell().textContent = row.allowed ? '生效中' :
      (row.autonomy_allowlist ? denial[row.denial_reason] || row.denial_reason || '暂不可用' : '未开启');
  }

  function render(host, rows, charId) {
    const permissions = host.id === 'self-management-capabilities';
    if (!permissions && !rows.length) {
      const empty = document.createElement('div');
      empty.className = 'empty';
      empty.textContent = '没有可开启的内置工具';
      host.replaceChildren(empty);
      return;
    }
    const table = document.createElement('table');
    const header = table.createTHead().insertRow();
    const titles = permissions ? ['能力','可用','用户授权','代理状态','锁定','操作'] : ['工具','主动时段可用','类型','状态'];
    for (const title of titles) {
      const th = document.createElement('th');
      th.textContent = title;
      header.append(th);
    }
    const body = table.createTBody();
    const renderRow = permissions ? capabilityRow : toolRow;
    rows.forEach(row => renderRow(body.insertRow(), row, charId));
    host.replaceChildren(table);
    bindPageActions(host);
  }

  return {render};
})();
