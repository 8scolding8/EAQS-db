/**
 * 「全部股票」「我贴的一串」「全部指数、基金……」的取数代码。跑出来的就是左边那张表：同样的行、列、数。不碰页面，浏览器和 node 都能用。
 *
 * 每张表取回来先把日期列、代码列改成「日期」「代码」：规范层、贴源层列名不一样，改成一样的才好拼。
 * 名称和类别从哪张名单来，写在 config/site/groups.csv，跟着 _site/index.json 的 roles.groups 带来（roles.js 的 R.groups），这里不写死。
 */
import * as snip from './snippets.js'
import { when } from './figures.js'
import { R } from './roles.js'

const q = v => JSON.stringify(v)
const list = a => `[${a.map(q).join(', ')}]`
const dict = o => `{${Object.entries(o).map(([k, v]) => `${q(k)}: ${q(v)}`).join(', ')}}`
/** 很长的对照表：四个一行。 */
const table = o => { const e = Object.entries(o).map(([k, v]) => `${q(k)}: ${q(v)}`), rows = []
  for (let i = 0; i < e.length; i += 4) rows.push(`    ${e.slice(i, i + 4).join(', ')},`)
  return `{\n${rows.join('\n')}\n}` }
const report = meta => meta.shape.kind === 'report'
const said = (meta, d) => when({ t: { kind: meta.shape.kind } }, d)
/** 「表.代码列.列」→ [表, 代码列, 列]；「.列」是自己表里的。表名里可能有点，从后面数。 */
export const split = s => { const p = s.split('.'); return p.length === 2 && !p[0] ? ['', '', p[1]] : [p.slice(0, -2).join('.'), p.at(-2), p.at(-1)] }

/** 一行写不下就一个参数一行。 */
function call(head, args, tail = ')') {
  const one = `${head}(${args.join(', ')}${tail}`
  return one.length <= 120 ? one : `${head}(\n    ${args.join(',\n    ')},\n${tail}`
}

/** 表头：市盈率（近12个月）（倍）。at 有值时写明是哪一期：净资产收益率（%，2026 年三季报）。 */
export function columnName({ meta, item }, scope, at = '') {
  // 指数、期货的「上证指数」「螺纹钢主力」是其中一个的名字，全部放在一起时写「收盘点位」「收盘价」，单位也看这一列自己的
  const whole = scope === 'group' && item.all?.measure && /(^|_)close$|^mid_rate$|MIDRATE$/i.test(item.field)
  const unit = whole ? meta.fields.find(f => f.field === item.field)?.unit : item.unit
  const note = [unit && unit !== '—' && !/^随/.test(unit) ? unit : '', at].filter(Boolean).join('，')
  return (whole ? item.all.measure : item.name) + (note ? `（${note}）` : '')
}

/** 从 start 到 end 大约有几期：财报数季末，别的数周一到周五（节假日没扣）；只数库里有的那一段。 */
function periods(meta, start, end) {
  if (start === end) return 1
  const files = meta.files.filter(f => f.rows && f.last)
  const a = [start, files.map(f => f.first).sort()[0]].filter(Boolean).sort().at(-1)
  const b = [end, files.map(f => f.last).sort().at(-1)].filter(Boolean).sort()[0]
  if (!a || !b || a > b) return 0
  const at = s => Date.UTC(+s.slice(0, 4), +s.slice(4, 6) - 1, +s.slice(6))
  let n = 0
  for (let t = at(a); t <= at(b); t += 864e5) {
    const d = new Date(t)
    if (report(meta) ? /-(03-31|06-30|09-30|12-31)$/.test(d.toISOString().slice(0, 10)) : d.getUTCDay() % 6) n++
  }
  return n
}

/** 看一遍要什么，把决定都做在这里。 */
function plan(spec) {
  const { scope, columns, wide = false, industry = null } = spec
  const lead = columns[0].meta, codes = scope === 'stocks' ? null : spec.codes ?? null
  const files = lead.files.filter(f => f.rows && f.last)
  const start = spec.start || files.map(f => f.first).sort()[0], end = spec.end || files.map(f => f.last).sort().at(-1)
  const one = start === end, groups = R.groups?.[lead.id] ?? {}
  if (scope === 'list' && !codes?.length) throw new Error('还没有代码')
  if (wide && columns.length > 1) throw new Error('日期往下、股票往右时只能放一个数')
  if (columns.some(c => !c.meta.shape.code)) throw new Error('这张表不是一行一个代码')

  // 同一张表的数一次取
  const tables = []
  for (const c of columns) {
    let t = tables.find(x => x.meta.id === c.meta.id)
    // 日子不一样的（每天的数配财报；试算的表停得早）单独取它自己那一天，只按代码拼
    if (!t) tables.push(t = { meta: c.meta, newest: c.item.newest ?? [], cols: [], away: report(c.meta) !== report(lead) || (one && !!c.day && c.day !== start), at: c.day })
    if (!t.cols.some(x => x.item.field === c.item.field)) t.cols.push(c)
  }
  if (tables.some(t => t.away) && !one) throw new Error('每天的数和财报的数放在一起，只能取一天')
  const taken = new Set(['日期', '代码', '名称'])
  for (const t of tables) {
    t.day = t.away ? t.at ?? t.cols[0].item.all?.day : null
    if (t.away && !t.day) throw new Error(`${t.cols[0].item.name} 不知道最近是哪一期`)
    t.as = {}
    for (const c of t.cols) { let n = columnName(c, scope, t.away ? said(t.meta, t.day) : ''); if (taken.has(n)) n = `${n}（${t.meta.id}）`; taken.add(n); t.as[c.item.field] = n }
  }
  // 类别筛过：知道是哪一类就按类别挑，不知道才把代码一个个写出来
  const tag = scope === 'group' && spec.tag !== undefined && spec.tag !== null && groups.tag ? spec.tag : null
  const picked = tag === null ? codes : null
  const days = periods(lead, start, end), per = spec.shown ?? (tag !== null && codes ? codes.length : industry ? null : picked ? picked.length : spec.perDay)
  return { scope, wide, industry, start, end, one, codes: picked, tag, tables, lead, groups, rows: wide ? days : per === null || per === undefined ? null : per * days, heads: tables.flatMap(t => Object.values(t.as)) }
}

/** 从哪天到哪天，要哪几个代码。 */
function opening(p) {
  const out = []
  if (p.codes) {
    const rows = []
    for (let i = 0; i < p.codes.length; i += 8) rows.push(p.codes.slice(i, i + 8).join(' '))
    // 代码是人贴进来的：有别的符号就一个个加引号写，不放进三引号里
    out.push(p.codes.length <= 5 || p.codes.some(c => !/^[\w.-]+$/.test(c)) ? `codes = ${list(p.codes)}` : `codes = """\n${rows.join('\n')}\n""".split()`)
  }
  out.push(p.one ? (report(p.lead) ? `start = end = ${q(p.start)}  # 换一期改这里：0331 一季报，0630 中报，0930 三季报，1231 年报` : `start = end = ${q(p.start)}  # 换一天改这里；要一段日子就把两个分开写`) : `start, end = ${q(p.start)}, ${q(p.end)}  # 改日期改这里`, '')
  return out
}

/** 取一张表，列名改成页面上的叫法；同一期有好几版的（贴源层的财报）接着挑最后公告的那一版。 */
function fetching(p, t, name, own = {}) {
  const { date, code } = t.meta.shape, fields = [...new Set([date, code, ...Object.keys(own), ...Object.keys(t.as), ...t.newest])]
  const at = t.away ? [`start=${q(t.day)}`, `end=${q(t.day)}`] : ['start=start', 'end=end'], out = []
  if (t.away) out.push(`# ${t.cols.map(c => c.item.name).join('、')} 取 ${said(t.meta, t.day)} 的，按代码拼（换一期，下面的列名也要改）`)
  out.push(call(`${name} = db.get`, [q(t.meta.id), ...(p.codes ? ['codes=codes'] : []), ...at, `fields=${list(fields)}`]))
  if (t.newest.length) out.push('# 同一家公司同一期会有好几版，只留最后公告的',
    `${name} = ${name}.sort_values(${list(t.newest)}, na_position="first", kind="stable").drop_duplicates(${list([date, code])}, keep="last").drop(columns=${list(t.newest)})`)
  if (t.away) out.push(`${name} = ${name}.drop(columns=${q(date)})`)
  out.push(call(`${name} = ${name}.rename`, [`columns=${dict({ ...(t.away ? {} : { [date]: '日期' }), [code]: '代码', ...own, ...t.as })}`]))
  return out
}

/** 名称、申万一级行业，只留在市的。返回 [那几行, 多出来的列]。 */
function stocks(p) {
  if (p.wide && !p.industry) return p.scope === 'list' ? [[], []] : [['', '# 只留现在还在市的 A 股', 'df = df[df["代码"].isin(db.stocks()["代码"])]'], []]
  const all = p.scope !== 'list', out = ['', all ? '# 配上名称和申万一级行业，只留现在还在市的 A 股' : '# 配上名称和申万一级行业', `df = df.merge(db.stocks(), on="代码"${all ? '' : ', how="left"'})`]
  if (p.industry) out.push(`df = df[df["申万一级行业"] == ${q(p.industry)}]`)
  return [out, ['名称', '申万一级行业']]
}

/** 指数、基金、期货……的名称和类别。返回 [那几行, 多出来的列, 要在自己表里多取的列]。 */
function group(p) {
  const g = p.groups, out = [], heads = [], own = {}, code = p.lead.shape.code
  const [nt, nc, nf] = g.names ? split(g.names) : [], [tt, tc, tf] = g.tag ? split(g.tag) : [], words = p.lead.fields.find(f => f.field === code)?.values
  if (nf || words) heads.push('名称')
  if (tf) heads.push(g.label)
  if (p.wide && p.tag === null) return [[], [], {}]
  if (nf && !nt) own[nf] = '名称'
  if (tf && !tt) own[tf] = g.label
  if (words) out.push('', '# 配上名称', `df["名称"] = df["代码"].map(${table(words)})`)
  const from = new Map()
  if (nt) from.set(nt, { [nc]: '代码', [nf]: '名称' })
  if (tt) from.set(tt, { ...(from.get(tt) ?? { [tc]: '代码' }), [tf]: g.label })
  for (const [name, as] of from) {
    const [c] = Object.keys(as)
    const now = R.now?.[name]   // 同一个代码有新旧两行的，留还在用的
    out.push('', `# 配上${Object.values(as).filter(x => x !== '代码').join('和')}`, call('who = db.get', [q(name), `fields=${list([...Object.keys(as), ...(now ? [now] : [])])}`]),
      `who = who${now ? `.sort_values(${q(now)}, kind="stable")` : ''}.drop_duplicates(${q(c)}, keep="last")${now ? `.drop(columns=${q(now)})` : ''}.rename(columns=${dict(as)})`, 'df = df.merge(who, on="代码", how="left")')
  }
  if (g.words) out.push(call(`df[${q(g.label)}] = df[${q(g.label)}].astype(str).map`, [dict(g.words)], `).fillna(df[${q(g.label)}])`))
  if (p.tag !== null) out.push(p.tag === '' ? `df = df[df[${q(g.label)}].isna()]` : `df = df[df[${q(g.label)}] == ${q(p.tag)}]`)
  return [out, heads, own]
}

function python(p) {
  const [who, extra, own = {}] = p.scope === 'group' ? group(p) : stocks(p)
  const body = [...opening(p), ...fetching(p, p.tables[0], 'df', own)]
  for (const t of p.tables.slice(1)) body.push('', ...fetching(p, t, 'more'), `df = df.merge(more, on=${t.away ? q('代码') : list(['日期', '代码'])}, how="left")`)
  body.push(...who, '')
  if (p.wide) body.push(`# 日期往下，代码往右，格子里是${p.heads[0]}`, `df = df.pivot(index="日期", columns="代码", values=${q(p.heads[0])})`)
  else body.push(call('df = df.sort_values', [list(['日期', '代码']), 'ignore_index=True'], `)[${list(['日期', '代码', ...extra, ...p.heads])}]`))
  body.push('print(df)')
  return [snip.head(), 'import eaqs_norm as db', '', ...body, ''].join('\n')
}

/**
 * @param {{scope: 'stocks'|'list'|'group', codes?: string[]|null, industry?: string|null, start: string, end: string,
 *   columns: {meta: object, item: object, day?: string}[], perDay: number, wide?: boolean, tag?: string|null, shown?: number}} spec
 *   第一个数是主角：有哪几行看它，别的数按代码和日期拼上去，拼不上的留空。
 *   day：这一列看的是哪一天，和 start 不一样时单独取。
 *   tag：group 筛过类别时，页面上那个类别的写法（「一级行业」「股票型」，没有类别的是 ''）；给了就按类别挑，不把代码写出来。
 *   shown：左边表上一天剩几行，筛了行业时给；不给的话 rows 是 null，不猜。
 * @returns {{python: string, rows: number|null}}
 */
export function manyCode(spec) {
  const p = plan(spec)
  return { python: python(p), rows: p.rows }
}
