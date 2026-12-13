const AutonomyPermissions = (() => {
  const state = new WeakMap();
  const chunk = 10;
  const label = (zh, en) => designText(zh, en);

  function node(tag, css = '', text = '') {
    const el = document.createElement(tag);
    if (css) el.className = css;
    if (text !== '') el.textContent = text;
    return el;
  }

  function action(tag, name, args, text) {
    const el = node(tag, tag === 'button' ? 'btn btn-ghost' : '', text);
    el.type = tag === 'button' ? 'button' : 'checkbox';
    el.dataset.action = name;
    el.dataset.actionArgs = JSON.stringify(args);
    return el;
  }

  function group(row) {
    const id = row.capability_id;
    if (!id) return row.effect === 'write' ? label('可写入', 'Write access') : label('只读', 'Read only');
    if (id.startsWith('tool.use:')) return label('使用工具', 'Tool access');
    if (id.startsWith('setting.tool.')) return label('管理工具开关', 'Tool settings');
    if (id.startsWith('setting.tool_loop.')) return label('多步工具调用', 'Tool loop');
    if (id.startsWith('setting.scheduler.')) return label('例行任务', 'Scheduled tasks');
    if (id.startsWith('mcp.') || id.startsWith('setting.mcp.')) return 'MCP';
    if (id.includes('autonomy.')) return label('自主活动', 'Autonomy');
    return label('其他能力', 'Other permissions');
  }

  function format(value) {
    if (value == null) return label('默认', 'Default');
    if (typeof value === 'boolean') return value ? label('开', 'On') : label('关', 'Off');
    return typeof value === 'object' ? JSON.stringify(value) : String(value);
  }

  function toolState(row) {
    if (row.allowed) return label('已生效', 'Active');
    if (!row.autonomy_allowlist) return label('未开启', 'Off');
    const reasons = {
      globally_disabled: label('工具总开关已关', 'Tool disabled'),
      self_capability_disabled: label('角色权限受限', 'Character permission blocked'),
      schema_unavailable: label('当前模式不可用', 'Unavailable in this mode'),
      deployment_disabled: label('当前部署不可用', 'Unavailable in this deployment'),
      night_no_active_device: label('没有活跃设备', 'No active device'),
    };
    return reasons[row.denial_reason] || row.denial_reason || label('暂不可用', 'Unavailable');
  }

  function capabilityState(row) {
    const value = row.effective_value;
    const flags = [];
    if (row.system_available === false) flags.push(label('系统不可用', 'Unavailable'));
    else if (row.grant?.allowed === false) flags.push(label('已撤销授权', 'Revoked'));
    else if (!row.effective) flags.push(row.agent_selected_state === false
      ? label('角色已关闭', 'Disabled by character') : label('未获授权', 'Not granted'));
    else flags.push(row.grant?.allowed ? label('已授权', 'Granted') : label('默认可用', 'Available by default'));
    if (value != null && typeof value !== 'object') flags.push(label('生效值 ', 'Value ') + format(value));
    if (row.locked) flags.push(label('已锁定', 'Locked'));
    return flags.join(' · ');
  }

  function toolRow(row) {
    const item = node('label', 'au-tool');
    const toggle = action('input', 'autonomyToolToggle', [row.name]);
    toggle.checked = !!row.autonomy_allowlist;
    toggle.setAttribute('aria-label', row.name);
    item.append(node('strong', '', row.name), node('span', 'au-state', toolState(row)), toggle);
    return item;
  }

  function capabilityRow(row, ui) {
    const id = row.capability_id;
    const item = node('details', 'au-capability');
    const header = node('summary');
    header.append(node('strong', '', id), node('span', 'au-state', capabilityState(row)));
    item.append(header);
    const panel = node('div', 'au-editor');
    const grant = row.grant;
    const choices = node('div', 'au-actions');
    const button = (key, text) => choices.append(action('button', 'selfManagementChange',
      [key, id, !!row.mutable_by_agent, ui.charId], text));
    const fill = () => {
      if (item.childElementCount > 1) return;
      const canEdit = row.mutable_by_agent && grant?.mutable_by_agent && grant.allowed && !row.locked && !row.high_risk && row.system_available;
      const facts = [
        canEdit ? label('角色可改', 'Character can edit') : label('仅你可改', 'Only you can edit'),
        label('角色选择 ', 'Character choice ') + format(row.agent_selected_state),
      ];
      if (row.effective_value != null && typeof row.effective_value === 'object') {
        facts.push(label('生效值 ', 'Value ') + format(row.effective_value));
      }
      if (grant?.default) facts.push(label('默认授权', 'Default grant'));
      if (Object.keys(grant?.constraints || {}).length) facts.push(label('限制 ', 'Limits ') + format(grant.constraints));
      if (!grant?.allowed || (row.mutable_by_agent && !grant.mutable_by_agent)) {
        button('grant', row.mutable_by_agent ? label('允许角色修改', 'Allow character edits') : label('授权', 'Grant'));
      }
      if (grant?.allowed || (!grant && row.effective)) button('revoke', label('撤销授权', 'Revoke'));
      if (row.user_lockable !== false) {
        if (row.locked) button('unlock', label('解锁', 'Unlock'));
        else button('lock', label('锁定', 'Lock'));
      }
      button('restore', label('恢复我的设置', 'Restore my settings'));
      button('undo', label('撤销上一步', 'Undo last change'));
      panel.append(node('div', '', facts.join(' · ')), choices);
      item.append(panel);
      bindPageActions(panel);
    };
    item.addEventListener('toggle', () => {
      if (!item.isConnected) return;
      if (item.open) { ui.editing.add(id); fill(); }
      else ui.editing.delete(id);
    });
    if (ui.editing.has(id)) { item.open = true; fill(); }
    return item;
  }

  function render(host, rows, charId = '') {
    const permissions = host.id === 'self-management-capabilities';
    let ui = state.get(host);
    if (!ui || ui.charId !== charId) {
      ui = {charId, query: '', filter: '', expanded: new Set(), editing: new Set(), sizes: new Map()};
      state.set(host, ui);
    }
    const tools = node('div', 'au-find');
    const search = node('input');
    search.type = 'search';
    search.placeholder = permissions ? label('查找能力或工具', 'Find a permission or tool') : label('查找工具', 'Find a tool');
    search.setAttribute('aria-label', search.placeholder);
    search.value = ui.query;
    const select = node('select');
    select.setAttribute('aria-label', permissions ? label('授权状态', 'Permission state') : label('工具状态', 'Tool state'));
    const filters = [
      ['', label('全部状态', 'All states'), () => true],
      ['active', label('可用', 'Available'), row => permissions ? row.effective : row.allowed],
      ['blocked', label('受限', 'Blocked'), row => permissions ? !row.effective : row.autonomy_allowlist && !row.allowed],
    ];
    if (permissions) {
      filters.push(['locked', label('已锁定', 'Locked'), row => row.locked],
        ['granted', label('已授权', 'Granted'), row => row.grant?.allowed]);
    } else filters.push(['off', label('未开启', 'Off'), row => !row.autonomy_allowlist]);
    for (const [key, text] of filters) select.add(new Option(text, key));
    select.value = ui.filter;
    const count = node('span', 'au-count');
    count.setAttribute('role', 'status');
    tools.append(search, select, count);
    const groups = node('div', 'au-groups');
    const index = rows.map(row => {
      const title = group(row);
      const id = row.capability_id || row.name;
      const name = id.replace(/^tool\.use:|^setting\.tool\./, '').replace(/\.enabled$/, '');
      const words = [title, id, t('tools.description.' + name, '')].join(' ').toLowerCase();
      return {row, title, words};
    });
    function show() {
      const query = ui.query.trim().toLowerCase();
      const filtered = Boolean(query || ui.filter);
      const match = filters[select.selectedIndex][2];
      const byGroup = new Map();
      let hits = 0;
      for (const {row, title, words} of index) {
        if (!match(row) || !words.includes(query)) continue;
        if (!byGroup.has(title)) byGroup.set(title, []);
        byGroup.get(title).push(row);
        hits++;
      }
      count.textContent = hits + ' / ' + rows.length;
      groups.replaceChildren();
      if (!hits) groups.append(node('div', 'empty', label('没有匹配项', 'No matches')));
      for (const [title, items] of byGroup) {
        const detail = node('details', 'au-group');
        const summary = node('summary');
        const active = items.filter(row => permissions ? row.effective : row.allowed).length;
        summary.append(node('strong', '', title), node('span', 'au-state', label('可用 ', 'Available ') + active + ' / ' + items.length));
        detail.append(summary);
        const list = node('div', 'au-items');
        const more = node('button', 'btn btn-ghost', label('显示更多', 'Show more'));
        more.type = 'button';
        let shown = 0;
        function append(limit) {
          const batch = node('div', 'au-batch');
          const end = Math.min(limit, items.length);
          while (shown < end) {
            const row = items[shown++];
            batch.append(permissions ? capabilityRow(row, ui) : toolRow(row));
          }
          list.append(batch);
          if (!permissions) bindPageActions(batch);
          more.hidden = shown === items.length;
        }
        more.addEventListener('click', () => {
          if (!filtered) ui.sizes.set(title, shown + chunk);
          append(shown + chunk);
          list.lastElementChild.querySelector('summary, input')?.focus();
        });
        function expand() {
          if (shown) return;
          detail.append(list, more);
          append(filtered ? chunk : ui.sizes.get(title) || chunk);
        }
        detail.addEventListener('toggle', () => {
          if (!detail.isConnected) return;
          if (detail.open) expand();
          if (!filtered) {
            if (detail.open) ui.expanded.add(title);
            else ui.expanded.delete(title);
          }
        });
        groups.append(detail);
        if (filtered || ui.expanded.has(title)) { detail.open = true; expand(); }
      }
    }
    search.addEventListener('input', () => { ui.query = search.value; show(); });
    select.addEventListener('change', () => { ui.filter = select.value; show(); });
    const who = charId || label('当前角色', 'Current character');
    const scope = node('div', 'au-scope', who + label(' · 修改后立即保存', ' · Saves immediately'));
    host.replaceChildren(scope, tools, groups);
    show();
  }

  return {render};
})();
