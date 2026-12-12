// Both shells review the exact same server-side plan. No grants on close or Escape.
async function reviewPermissionChanges(plan) {
  if (!plan?.receipt || !plan.role || !plan.global || !Array.isArray(plan.routing)) throw new Error('变更预览不可用');
  const text = (zh, en) => document.documentElement.lang === 'en' ? en : zh;
  const dialog = document.createElement('dialog');
  dialog.className = 'modal pk-permission-preview';
  dialog.setAttribute('aria-labelledby', 'permission-preview-title');
  function add(parent, tag, value, cls) {
    const el = document.createElement(tag);
    if (value) el.textContent = value;
    if (cls) el.className = cls;
    parent.append(el);
    return el;
  }
  add(dialog, 'h3', text('确认本次变更', 'Review changes')).id = 'permission-preview-title';
  const body = add(dialog, 'div', '', 'pk-preview-body');
  function list(title, values, expanded = false) {
    if (!values?.length) return;
    const group = add(body, 'details');
    group.open = expanded;
    add(group, 'summary', title + ' · ' + values.length);
    add(group, 'div', values.join('、'));
  }
  const gates = {
    'tool_loop.enabled': '工具循环', 'tool_preflight.enabled': '工具前置检查', 'action_trace.enabled': '行为记录',
    'studio_spaces.enabled': '创作空间', 'self_management.enabled': '自我管理',
    'fs_access.enabled': '文件访问', 'fs_access.backend_read': '读取后端文件',
  };
  const scope = plan.global;
  if (scope.paths) {
    add(body, 'h4', text('全局 · 所有角色', 'Global · all characters'));
    list(text('开启开关', 'Enable settings'), scope.gates.map(k => text(gates[k] || k, k)), true);
    list(text('重新启用', 'Re-enable'), scope.enabled, true);
    list(text('显式启用', 'Explicitly enable'), scope.explicit);
    for (const [key, path] of Object.entries(scope.paths)) {
      const name = key === 'path_a' ? 'Path A · ' : 'Path C · ';
      list(name + text('移除禁用限制', 'Remove exclusions'), path.removed_exclusions, true);
      list(name + text('增加类别', 'Add categories'), path.categories, true);
      list(name + text('加入允许列表', 'Add to allowlist'), path.added);
    }
  }
  if (plan.routing.length) {
    add(body, 'h4', text('全局 · 辅助模型路由', 'Global · helper routes'));
    for (const row of plan.routing) add(body, 'div', row.task + ': ' + (row.before || '—') + ' → ' + (row.after || '—'));
  }
  add(body, 'h4', text('角色自主权限 · ', 'Autonomy · ') + (plan.role.character || text('未选择', 'No selection')));
  let role;
  if (plan.role.tools.length) {
    add(body, 'div', text('所属账号：', 'Owner: ') + plan.role.owner);
    const label = add(body, 'label', '', 'pk-row-center-wrap-md');
    role = add(label, 'input');
    role.type = 'checkbox';
    add(label, 'span', text('同时授权以下工具', 'Also enable these tools'));
    list(text('可授权工具', 'Eligible tools'), plan.role.tools);
  } else add(body, 'div', text('保持现状', 'Unchanged'));
  const footer = add(dialog, 'div', '', 'modal-footer');
  const cancel = add(footer, 'button', text('取消', 'Cancel'), 'btn btn-ghost');
  const ok = add(footer, 'button', text('确认变更', 'Confirm changes'), 'btn btn-primary');
  cancel.autofocus = true;
  cancel.addEventListener('click', () => dialog.close());
  ok.addEventListener('click', () => dialog.close('apply'));
  const answer = new Promise(resolve => dialog.addEventListener('close', () => {
    dialog.remove();
    resolve(dialog.returnValue === 'apply' ? {receipt: plan.receipt, include_role: !!role?.checked} : null);
  }, {once: true}));
  document.body.append(dialog);
  dialog.showModal();
  return answer;
}
