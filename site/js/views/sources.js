// 来源一览：哪些数据不是 tushare 的，为什么；备用源的待命状态；换源记录。
// 规则：tushare 为准，可替换，不可混用（计划第三节）。
import { el, icon, levelPill, rolePill, num, day, skeleton, tip } from '../ui.js'

const ROLES = [['主源', 'tushare', 'tushare 有的一律用它'], ['替代源', '替代源', 'tushare 取不到才用'],
  ['用户上传', '用户上传', '用户给的文件'], ['备用源', '备用源', '待命，平时不用']]

export async function renderSources(main, db, index) {
  const s = index.summary
  const others = index.tables.filter(t => t.source_id !== 'tushare')
  const backups = index.tables.filter(t => t.backup)
  const standby = s.standby ?? []   // 登记了备用库的备用源（不在数据目录里）
  const count = role => (role === '备用源' ? standby.length : s.roles?.[role] ?? 0)
  const cards = el('div', { class: 'cards' }, others.map(() => skeleton(4, 'card')))
  main.replaceChildren(
    el('header', { class: 'vh' },
      el('h1', { tabindex: '-1' }, '来源一览'),
      el('p', { class: 'vq' }, '哪些数据不是 tushare 的，为什么？')),
    el('div', { class: 'quad roles', role: 'group', 'aria-label': '来源角色' }, ROLES.map(([role, label, hint]) =>
      el('div', { class: 'q-cell' }, el('span', { class: 'q-k' }, label), el('span', { class: 'q-v' }, num(count(role))),
        el('span', { class: 'q-h' }, hint)))),
    el('details', { class: 'disc rules' }, el('summary', {}, '来源规则 7 条 · tushare 为准 · 可替换 · 不可混用'),
      el('ol', {},
        el('li', {}, '一个数据集只有一个在用来源，登记在来源登记表（sources/registry.toml）。'),
        el('li', {}, 'tushare 能取的数据，在用来源只能是 tushare；登记别的来源，自检、测试、每次更新开头都会报错停下。'),
        el('li', {}, '替代源必须写齐：tushare 为什么不行、实测日期和返回原文、谁定的、下次复核日期。'),
        el('li', {}, '三类目录分开存：tushare 目录里只有 tushare 的行。'),
        el('li', {}, '取数函数、MCP、看板默认只读在用来源；校验里有「来源纯度」一条，混入一行就判失败。'),
        el('li', {}, '取数失败不等于换源：重试、晚些再取、第二天补、标「延迟」并通知人，不会自己拿备用源的数填上。'),
        el('li', {}, '换源只有一个入口（eaqs failover open），必须写明批准人；恢复后出逐值对账表。'))),
    el('section', { class: 'blk', 'aria-labelledby': 'src-alt' },
      el('h2', { id: 'src-alt' }, `不是 tushare 的数据集（${others.length}）`),
      others.length ? cards : el('p', { class: 'muted' }, '没有。全部数据集都来自 tushare。')),
    el('section', { class: 'blk', 'aria-labelledby': 'src-fo' },
      el('h2', { id: 'src-fo' }, '换源记录'),
      (s.failover ?? []).length ? el('ul', { class: 'plain' }, s.failover.map(n => el('li', {}, icon('warn'), ' ', n)))
        : el('p', { class: 'muted' }, '没有换源记录：全部 tushare 数据集都在用 tushare。')),
    el('section', { class: 'blk', 'aria-labelledby': 'src-sb' },
      el('h2', { id: 'src-sb' }, `备用源（${standby.length}）`),
      standby.length ? el('div', { class: 'tw' }, el('table', { class: 'grid' },
        el('thead', {}, el('tr', {}, ['备用源', '顶的 tushare 表', '状态', '备用库里现有'].map(h => el('th', { scope: 'col' }, h)))),
        el('tbody', {}, standby.map(b => el('tr', {},
          el('td', { class: 'c-name' }, el('span', { class: 'tname' }, b.name ?? b.id), el('span', { class: 'tid' }, b.id)),
          el('td', {}, el('a', { href: `#/t/${encodeURIComponent(b.backs)}` }, b.backs)),
          el('td', {}, b.state === '换源中' ? el('span', { class: 'pill warn' }, icon('warn'), '换源中') : el('span', { class: 'muted' }, '待命')),
          el('td', { class: 'num' }, b.first ? `${day(b.first)} 至 ${day(b.last)} · ${num(b.rows)} 行` : '没有数据'))))))
        : el('p', { class: 'muted' }, '没有建备用库。备用源要先登记、入库，换源时才能顶上。')),
    el('section', { class: 'blk', 'aria-labelledby': 'src-bk' },
      el('div', { class: 'hrow' }, el('h2', { id: 'src-bk' }, `登记了备用源的数据集（${backups.length}）`),
        ...tip('备用源平时不出现在对外读数里，只在 tushare 出故障、且有人批准时临时顶上。', '备用源是什么')),
      backups.length ? el('details', { class: 'disc' }, el('summary', {}, `展开 ${backups.length} 张`),
        el('div', { class: 'tw' }, el('table', { class: 'grid' },
          el('thead', {}, el('tr', {}, el('th', { scope: 'col' }, '数据集'), el('th', { scope: 'col' }, '备用源（待命）'))),
          el('tbody', {}, backups.map(t => el('tr', {},
            el('td', { class: 'c-name' }, el('a', { href: `#/t/${encodeURIComponent(t.id)}`, class: 'tname' }, t.name), el('span', { class: 'tid' }, t.id)),
            el('td', {}, t.backup)))))))
        : el('p', { class: 'muted' }, '没有。')))
  const details = await Promise.all(others.map(t => db.table(t.id).catch(() => null)))
  cards.replaceChildren(...others.map((t, i) => {
    const c = details[i]?.catalog ?? {}
    const due = c.review_on && c.review_on.replace(/-/g, '') < (s.data_end ?? '')
    return el('article', { class: 'card' },
      el('h3', {}, el('a', { href: `#/t/${encodeURIComponent(t.id)}` }, t.name)),
      el('div', { class: 'facts' }, el('code', { class: 'tid' }, t.id), rolePill(t), levelPill(t.check, t.freq),
        el('span', {}, t.source ?? '')),
      el('dl', { class: 'kv' },
        c.why_not_tushare ? el('div', {}, el('dt', {}, '为什么不是 tushare'), el('dd', {}, c.why_not_tushare)) : null,
        c.source_evidence ? el('div', {}, el('dt', {}, '实测'), el('dd', {}, c.source_evidence)) : null,
        c.decided_by ? el('div', {}, el('dt', {}, '谁定的'), el('dd', {}, c.decided_by)) : null,
        c.review_on ? el('div', {}, el('dt', {}, '下次复核'), el('dd', {}, day(c.review_on.replace(/-/g, '')),
          due ? el('span', { class: 'tag-q' }, '已到期') : null)) : null,
        el('div', {}, el('dt', {}, '库里现有'), el('dd', { class: 'num' }, t.first ? `${day(t.first)} 至 ${day(t.last)} · ${num(t.rows)} 行` : '没有数据'))))
  }))
}
