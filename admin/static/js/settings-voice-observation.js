function voiceObservationSection(voiceRows, stats, section) {
  if(!voiceRows.length) return '';
    const counts=stats?.feedback || {};
    const summary=centerText('当前进程 · 设置或替换','Process · set or changed')+' '+(counts.set||0)
      +' · '+centerText('撤回','cleared')+' '+(counts.cleared||0)+' · '+centerText('调整排序','reranked')+' '+(counts.reranked||0);
      // Counts cover this process only, across conversations.
    const coverage=centerText('用户给角色气泡留下心情 · 已记录偏好','User reactions · recorded preferences')
      +' '+(counts.recorded||0)+' / '+(counts.set||0)+' · '+centerText('弱参考','Weak')+' '+(counts.weak||0)
      +' · '+centerText('读取失败','Read failures')+' '+(counts.read_failed||0)
      +' · '+centerText('处理失败','Processing failures')+' '+(counts.failed||0);
    const detail=stats ? '<details><summary>'+escapeHtml(summary)+'</summary><p>'+escapeHtml(coverage)+'</p>'+
      (stats.voice||[]).map(row=>'<p>'+escapeHtml(row.protocol+' · '+row.question+' ('+row.options+') · '+
        JSON.stringify(row.counts)+' · P50 '+row.p50_ms+' ms · P95 '+row.p95_ms+' ms')+'</p>').join('')+'</details>' : '';
    return section(centerText('日常对话与心情','Conversation and reactions'),
      voiceRows.map(([name,item])=>centerFlagRow(name,item)+
        (item.enabled && item.effective_state==='disabled' ? '<p>'+centerText('未生效，请检查总开关、判断路由及语气资料开关','Inactive. Check master, judge route and example settings.')+'</p>' : '')).join('')+detail);
}
