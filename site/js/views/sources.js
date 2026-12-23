// 数据来源：哪些数据不是 tushare 的，为什么；出了故障有谁能顶上。
// 规则：tushare 为准，可替换，不可混用（计划第三节）。
import { el, icon, rolePill, num, day, skeleton, tip } from '../ui.js'
import { tableHref } from '../state.js'

/** 「腾讯财经 TX-1（daily） / 腾讯财经 TX-2（…）」→ [[机构, 编号, 接口], …] */
export function backups(text) {
  return (text ?? '').split(' / ').map(s => /^(\S+)\s+([^（(]+)[（(]?(.*?)[）)]?$/.exec(s.trim())).filter(Boolean).map(m => [m[1], m[2].trim(), m[3]])
}

/** 这家对这张表能顶哪一部分：「margin（上交所部分）」→「上交所部分」；没写范围（或只写「当日一行」）就是整张，返回空。 */
export function partOf(api, id) {
  for (const m of (api ?? '').matchAll(/([\w.]+)(?:（([^）]*)）)?/g)) if (m[1] === id) return m[2] && !m[2].includes('当日') ? m[2] : ''
  return ''
}

/** 一家机构可能有两个备用源对着同一张表（如腾讯的两个接口）：范围合起来说一次。 */
const parts = hit => [...new Set(hit.map(h => h.part || '整张'))].join('、')

export async function renderSources(main, state, alive = () => true) {
  const { db, index } = state, s = index.summary
  const others = index.tables.filter(t => t.source_id !== 'tushare'), own = index.tables.length - others.length
  const spare = index.tables.filter(t => t.backup).map(t => ({ t, list: backups(t.backup) }))
  const standby = s.standby ?? []   // 登记了备用库的备用源（不在数据目录里）
  const makers = new Map()
  for (const { t, list } of spare) for (const [org, code, api] of list) {
    const at = makers.get(org) ?? makers.set(org, new Map()).get(org)
    at.set(t.id, [...(at.get(t.id) ?? []), { code, api, part: partOf(api, t.id) }])
  }
  const orgs = [...makers].sort((a, b) => b[1].size - a[1].size)
  const files = el('div', { class: 'dossiers' }, others.map(() => skeleton(6)))
  main.replaceChildren(
    el('h1', { class: 'ttl', tabindex: '-1' }, others.length ? `${num(own)} 张表来自 tushare，${num(others.length)} 张不是` : `${num(own)} 张表都来自 tushare`),
    el('p', { class: 'say-1' }, `tushare 有的一律用 tushare，两家的数不混在一张表里。${(s.failover ?? []).length ? `现在有 ${num(s.failover.length)} 张表临时换了来源。` : '现在没有哪张表临时换了来源。'}`),
    el('section', { class: 'blk near', 'aria-labelledby': 'src-alt' }, el('h2', { id: 'src-alt' }, others.length ? '不是 tushare 的' : '没有例外'), others.length ? files : null),
    el('details', { class: 'disc rules' }, el('summary', {}, '来源规则：tushare 为准，可替换，不可混用（7 条）'),
      el('ol', {},
        el('li', {}, '一个数据集只有一个在用来源，登记在来源登记表（sources/registry.toml）。'),
        el('li', {}, 'tushare 能取的数据，在用来源只能是 tushare；登记别的来源，自检、测试、每次更新开头都会报错停下。'),
        el('li', {}, '替代源必须写齐：tushare 为什么不行、实测日期和返回原文、谁定的、下次复核日期。'),
        el('li', {}, '三类目录分开存：tushare 目录里只有 tushare 的行。'),
        el('li', {}, '取数函数、MCP、看板默认只读在用来源；校验里有「来源纯度」一条，混入一行就判失败。'),
        el('li', {}, '取数失败不等于换源：重试、晚些再取、第二天补、标「延迟」并通知人，不会自己拿备用源的数填上。'),
        el('li', {}, '换源只有一个入口（eaqs failover open），必须写明批准人；恢复后出逐值对账表。'))),
    el('section', { class: 'blk', 'aria-labelledby': 'src-fo' }, el('h2', { id: 'src-fo' }, '临时换过来源的记录'),
      (s.failover ?? []).length ? el('ul', { class: 'plain' }, s.failover.map(n => el('li', {}, icon('warn'), ' ', n))) : el('p', { class: 'muted' }, '没有换过：来自 tushare 的表一直都在用 tushare。')),
    el('section', { class: 'blk', 'aria-labelledby': 'src-bk' },
      el('h2', { id: 'src-bk' }, 'tushare 出故障时，谁能顶上', el('small', {}, `${num(spare.length)} 张表找到了候选，${num(orgs.length)} 家机构`), ...tip('备用源平时不出现在对外读数里，只在 tushare 出故障、且有人批准时临时顶上。要先登记、入库，换源时才能顶。', '备用源是什么')),
      el('p', { class: 'muted' }, standby.length ? `${num(standby.length)} 个已经建了备用库。` : '都还只是候选：没有登记、没有入库，现在换不了。'),
      spare.length ? el('div', {}, el('p', { class: 'muted legend' }, el('i', {}), '能顶整张表　', el('i', { class: 'part' }), '只能顶其中一部分（某个市场、某类品种），指上去看是哪部分'),
        el('div', { class: 'tw' }, el('table', { class: 'grid spare' }, el('caption', { class: 'sr' }, '哪家机构有哪张表的数据'),
        el('thead', {}, el('tr', {}, el('th', { scope: 'col' }, '数据表'), orgs.map(([o, at]) => el('th', { scope: 'col', class: 'o' }, el('span', {}, o), el('b', {}, num(at.size)))))),
        el('tbody', {}, spare.map(({ t }) => el('tr', {}, el('th', { scope: 'row' }, el('a', { href: tableHref(t.id), class: 'tname' }, t.name), el('span', { class: 'tid' }, ` ${t.id}`)),
          orgs.map(([o, at]) => {
            const hit = at.get(t.id), say = hit?.map(h => `${h.code}${h.api ? ` ${h.api}` : ''}`).join('、')
            return el('td', { class: 'o', title: hit ? `${o}　${parts(hit)}` : null }, hit ? [el('i', { class: hit.every(h => h.part) ? 'part' : null, 'aria-hidden': 'true' }), el('span', { class: 'sr' }, `${hit.every(h => h.part) ? '一部分：' : ''}${say}`)] : null)
          })))))),
        // 手机上放不下 16 列：一张表一行，机构名直接写成文字
        el('ul', { class: 'spare-m plain' }, spare.map(({ t, list }) => el('li', {}, el('a', { href: tableHref(t.id), class: 'tname' }, t.name),
          el('span', { class: 'muted' }, ` ${[...new Set(list.map(x => x[0]))].map(org => { const hit = makers.get(org).get(t.id); return `${org}${hit.every(h => h.part) ? `（${parts(hit)}）` : ''}` }).join('、')}`))))) : el('p', { class: 'muted' }, '没有。')),
    standby.length ? el('section', { class: 'blk', 'aria-labelledby': 'src-sb' }, el('h2', { id: 'src-sb' }, `备用库（${num(standby.length)}）`),
      el('div', { class: 'tw' }, el('table', { class: 'grid' },
        el('thead', {}, el('tr', {}, ['备用源', '顶的 tushare 表', '状态', '备用库里现有'].map(h => el('th', { scope: 'col' }, h)))),
        el('tbody', {}, standby.map(b => el('tr', {},
          el('td', { class: 'c-name' }, el('span', { class: 'tname' }, b.name ?? b.id), el('span', { class: 'tid' }, ` ${b.id}`)),
          el('td', {}, el('a', { href: tableHref(b.backs) }, b.backs)),
          el('td', {}, b.state === '换源中' ? el('span', { class: 'pill warn' }, icon('warn'), '换源中') : el('span', { class: 'muted' }, '待命')),
          el('td', {}, b.first ? `${day(b.first)} 至 ${day(b.last)}，${num(b.rows)} 行` : '没有数据'))))))) : '')
  const details = await Promise.all(others.map(t => db.table(t.id).catch(() => null)))
  if (!alive()) return
  files.replaceChildren(...others.map((t, i) => {
    const c = details[i]?.catalog ?? {}
    const due = c.review_on && c.review_on.replace(/-/g, '') < (s.data_end ?? '')
    const line = (k, ...v) => el('div', {}, el('dt', {}, k), el('dd', {}, ...v))
    return el('article', { class: 'dossier' },
      el('h3', {}, el('a', { href: tableHref(t.id), class: 'tname' }, t.name), rolePill(t), el('small', {}, t.source ?? '', t.freq === '停更' ? '，已经停更' : '', c.release?.includes('不自动更新') ? '，要人工更新' : '')),
      el('dl', { class: 'facts' },
        c.why_not_tushare ? line('为什么不是 tushare', c.why_not_tushare) : null,
        line('库里有', t.first ? `${day(t.first)} 至 ${day(t.last)}，${num(t.rows)} 行` : '没有数据'),
        c.review_on ? line('还会再看', `${day(c.review_on.replace(/-/g, ''))} 前再查一次 tushare 能不能取了`, due ? [' ', el('span', { class: 'tag-q' }, '已到期')] : null) : null),
      // 登记表里的原话是写给维护数据库的人的，收起来
      c.source_evidence || c.decided_by ? el('details', { class: 'disc' }, el('summary', {}, '登记时的记录（给维护数据库的人看）'), el('p', { class: 'muted' }, [c.source_evidence, c.decided_by].filter(Boolean).join('。'))) : null)
  }))
}
