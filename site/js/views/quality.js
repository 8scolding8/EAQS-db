// 更新与质量：最近一次更新成功了没有，哪些表有问题（内容来自已验收的状态页：状态、校验结果、运行记录）。
import { el, icon, levelPill, LEVELS, num, utc, secs, day, tip } from '../ui.js'

function name(index, api) {
  return index.tables.find(t => t.id === api)?.name ?? api
}

export function renderQuality(main, index) {
  const s = index.summary, u = s.last_update ?? {}, p = s.purity ?? {}
  const fails = (u.fails ?? []).map(x => (typeof x === 'string' ? x : x?.api)).filter(Boolean)
  const problems = index.tables.filter(t => t.check === 'FAIL' || t.check === 'WARN')
    .sort((a, b) => (a.check === b.check ? 0 : a.check === 'FAIL' ? -1 : 1))
  const foreign = p.tushare_foreign_rows ?? 0
  const quad = el('div', { class: 'quad', role: 'group', 'aria-label': '校验结果' },
    ['OK', 'WARN', 'FAIL', '未下载'].map(level => {
      const l = LEVELS[level]
      return el('a', { class: `q-cell ${l.cls}${level === 'FAIL' && s.levels[level] > 0 ? ' is-hot' : ''}`, href: `#/?level=${encodeURIComponent(level)}` },
        el('span', { class: 'q-k' }, icon(l.icon), l.label), el('span', { class: 'q-v' }, num(s.levels[level] ?? 0)))
    }))
  const runs = [...(index.runs ?? [])].reverse()
  main.replaceChildren(
    el('header', { class: 'vh' },
      el('h1', { tabindex: '-1' }, '更新与质量'),
      el('p', { class: 'vq' }, '最近一次更新成功了没有，哪些表有问题？'),
      el('div', { class: 'facts' }, el('span', {}, '数据截至 ', el('b', { class: 'num' }, day(s.data_end))),
        el('span', {}, '最近校验 ', el('b', { class: 'num' }, utc(s.last_check?.utc))))),
    el('section', { class: 'blk', 'aria-labelledby': 'q-up' },
      el('h2', { id: 'q-up' }, '最近一次更新'),
      el('div', { class: `statusbar ${u.ok === false ? 'bad' : ''}` },
        el('span', { class: `pill ${u.ok === false ? 'fail' : 'ok'}` }, icon(u.ok === false ? 'fail' : 'ok'), u.ok === false ? '失败' : u.ok ? '成功' : '—'),
        el('div', { class: 'md-ln' },
          el('span', {}, utc(u.utc), ' · 截止日 ', el('b', { class: 'num' }, day(u.end))),
          el('span', {}, `调用 ${num(u.calls)} 次 · 耗时 ${secs(u.secs)} · 修订 ${num(u.revised_cells)} 格 · 失败 ${num(fails.length)} 张`))),
      fails.length ? el('ul', { class: 'plain fails' }, fails.map(api => el('li', {}, levelPill('FAIL'), ' ',
        el('a', { href: `#/t/${encodeURIComponent(api)}` }, name(index, api)), el('span', { class: 'muted' }, ` ${api}`)))) : null),
    el('section', { class: 'blk', 'aria-labelledby': 'q-chk' },
      el('h2', { id: 'q-chk' }, '校验结果'),
      quad,
      el('div', { class: `purity ${foreign ? 'hot' : ''}` },
        el('span', {}, 'tushare 数据集混入其他来源的行数 ', ...tip('来源纯度：tushare 目录下出现任何来源标记不是 tushare 的行，校验判失败，停止对外发布这张表（「tushare 为准，可替换，不可混用」）。', '来源纯度是什么')),
        el('b', { class: 'num' }, num(foreign)),
        (p.unregistered ?? []).length ? el('span', { class: 'why' }, `未登记来源：${p.unregistered.join('、')}`) : null),
      problems.length
        ? el('div', { class: 'tw' }, el('table', { class: 'grid' },
          el('caption', { class: 'sr' }, '有问题的表'),
          el('thead', {}, el('tr', {}, el('th', { scope: 'col' }, '数据集'), el('th', { scope: 'col' }, '结果'), el('th', { scope: 'col' }, '原因'))),
          el('tbody', {}, problems.map(t => el('tr', { class: t.check === 'FAIL' ? 'is-fail' : '' },
            el('td', { class: 'c-name' }, el('a', { href: `#/t/${encodeURIComponent(t.id)}`, class: 'tname' }, t.name), el('span', { class: 'tid' }, t.id)),
            el('td', {}, levelPill(t.check, t.freq)),
            el('td', { class: 'reason' }, t.why ? el('span', { class: 'clamp', title: t.why }, t.why) : '—'))))))
        : el('p', { class: 'muted' }, '没有提醒或失败的表。')),
    el('section', { class: 'blk', 'aria-labelledby': 'q-runs' },
      el('h2', { id: 'q-runs' }, `更新记录（近 ${runs.length} 次）`),
      el('div', { class: 'tw' }, el('table', { class: 'grid' },
        el('thead', {}, el('tr', {}, ['时间', '结果', '截止日', '调用', '耗时', '修订'].map((h, i) =>
          el('th', { scope: 'col', class: i >= 3 ? 'num' : '' }, h)))),
        el('tbody', {}, runs.map(r => el('tr', {},
          el('td', { class: 'num' }, utc(r.utc)),
          el('td', {}, el('span', { class: `pill ${r.ok === false ? 'fail' : 'ok'}` }, icon(r.ok === false ? 'fail' : 'ok'), r.ok === false ? '失败' : '成功')),
          el('td', { class: 'num' }, day(r.end)),
          el('td', { class: 'num' }, num(r.calls)),
          el('td', { class: 'num' }, secs(r.secs)),
          el('td', { class: 'num' }, num(r.revisions)))))))))
}
