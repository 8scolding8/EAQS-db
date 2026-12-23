/**
 * 「全部股票」「我贴的一串」「全部指数、基金……」的取数代码和提示词。跑出来的就是左边那张表：同样的行、列、数。
 * tests/site/test_many_code.py 把生成的代码原样跑一遍，和 _site/market/ 逐值对。不碰页面，浏览器和 node 都能用。
 *
 * 为什么有两种取法：get_data 一次最多 20,000 行，超过了一行也不给、也不报错；export 存成文件，一次最多 500 万行。
 * 一天（一期）用 get_data；好几天的，先估行数再选，写出来的代码自己会换，改长日期也不会拿到空表。
 */
import * as snip from './snippets.js'
import { when } from './figures.js'

const GET_MAX = 20000, EXPORT_MAX = 5e6
const HEAD = '# 在 EAQS-db 文件夹里运行，用 eaqs setup 准备好的 Python'
const EXPORTS = 'runtime/exports/'

/** 不是个股的表：名称、类别从哪来。和 config/site/groups.csv 一致（测试里对）。写成「表.代码列.列」，只写「.列」就是自己表里的。 */
export const GROUPS = {
  index_daily: { names: 'index_basic.ts_code.name', tag: 'index_basic.ts_code.category', label: '类别' },
  index_dailybasic: { names: 'index_basic.ts_code.name', tag: 'index_basic.ts_code.category', label: '类别' },
  index_global: {},
  sw_daily: { names: '.name', tag: 'index_classify.index_code.level', label: '级别' },
  moneyflow_ind_dc: { names: '.name', tag: '.content_type', label: '类别' },
  fund_daily: { names: 'fund_basic.ts_code.name', tag: 'fund_basic.ts_code.fund_type', label: '类型' },
  etf_share_size: { names: '.etf_name', tag: 'fund_basic.ts_code.fund_type', label: '类型' },
  fund_nav: { names: 'fund_basic.ts_code.name', tag: 'fund_basic.ts_code.fund_type', label: '类型' },
  repo_daily: { names: '.repo_maturity' },
  fx_midrate: {},
  fx_daily: { names: 'fx_obasic.ts_code.name', tag: 'fx_obasic.ts_code.classify', label: '类别' },
  sge_daily: { names: 'sge_basic.ts_code.ts_name' },
  fut_daily: { names: 'fut_basic.ts_code.name', tag: 'fut_basic.ts_code.exchange', label: '交易所' },
  fut_index_daily: { names: 'index_basic.ts_code.name' },
}
/** 库里存成代码的类别 → 页面上的写法。和 config/site/values.csv 一致（测试里对）。 */
export const TAGS = {
  index_classify: { L1: '一级行业', L2: '二级行业', L3: '三级行业' },
  fx_obasic: { FX: '外汇', INDEX: '指数', COMMODITY: '商品', CRYPTO: '加密货币', BUND: '国债', FX_BASKET: '一篮子货币' },
  fut_basic: { CFFEX: '中金所', SHFE: '上期所', CZCE: '郑商所', DCE: '大商所', INE: '上期能源', GFEX: '广期所' },
}
const BIG = new Set(['fund_basic'])   // 名单自己就超过 20,000 行的

const q = v => JSON.stringify(v)
const list = a => `[${a.map(q).join(', ')}]`
const dict = o => `{${Object.entries(o).map(([k, v]) => `${q(k)}: ${q(v)}`).join(', ')}}`
/** 很长的对照表：四个一行。 */
const table = o => { const e = Object.entries(o).map(([k, v]) => `${q(k)}: ${q(v)}`), rows = []
  for (let i = 0; i < e.length; i += 4) rows.push(`    ${e.slice(i, i + 4).join(', ')},`)
  return `{\n${rows.join('\n')}\n}` }
const num = n => Math.round(n).toLocaleString('en-US')
const report = meta => meta.shape.kind === 'report'
const said = (meta, d) => when({ t: { kind: meta.shape.kind } }, d)

/** 一行写不下就一个参数一行。 */
function call(head, args, tail = ')') {
  const one = `${head}(${args.join(', ')}${tail}`
  return one.length <= 120 ? one : `${head}(\n    ${args.join(',\n    ')},\n${tail}`
}

/** 表头：市盈率（近12个月）（倍）。at 有值时写明是哪一期：净资产收益率（%，2026 年三季报）。 */
export function columnName({ meta, item }, scope, at = '') {
  // 指数、期货的「上证指数」「螺纹钢主力」是其中一个的名字，全部放在一起时写「收盘点位」「收盘价」，单位也看这一列自己的
  const whole = scope === 'group' && item.all?.measure && /(^|_)close$|^mid_rate$/.test(item.field)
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

/** 看一遍要什么，把决定都做在这里；写代码和写提示词用同一份。 */
function plan(spec) {
  const { scope, columns, wide = false, industry = null } = spec
  const lead = columns[0].meta, codes = scope === 'stocks' ? null : spec.codes ?? null
  const files = lead.files.filter(f => f.rows && f.last)
  const start = spec.start || files.map(f => f.first).sort()[0], end = spec.end || files.map(f => f.last).sort().at(-1)
  const one = start === end
  if (scope === 'list' && !codes?.length) throw new Error('还没有代码')
  if (scope === 'group' && !GROUPS[lead.id]) throw new Error(`${lead.id} 没有「全部」`)
  if (wide && columns.length > 1) throw new Error('日期往下、股票往右时只能放一个数')
  if (columns.some(c => c.meta.shape.code !== 'ts_code')) throw new Error('这张表不是一行一个代码')

  // 同一张表的数一次取；每张表带上挑最后公告那一版要用的列、换源期间的来源标记
  const tables = []
  for (const c of columns) {
    let t = tables.find(x => x.meta.id === c.meta.id)
    // 日子不一样的（每天的数配财报；融资余额晚一天公布）单独取它自己那一天，只按代码拼
    if (!t) tables.push(t = { meta: c.meta, newest: c.item.newest ?? [], items: [], away: report(c.meta) !== report(lead) || (one && !!c.day && c.day !== start), at: c.day })
    if (!t.items.some(i => i.field === c.item.field)) t.items.push(c.item)
  }
  if (tables.some(t => t.away) && !one) throw new Error('每天的数和财报的数放在一起，只能取一天')
  const switched = [], taken = new Set()
  for (const t of tables) {
    t.day = t.away ? t.at ?? t.items[0].all?.day : null
    if (t.away && !t.day) throw new Error(`${t.items[0].name} 不知道最近是哪一期`)
    t.date = t.meta.shape.date
    const r = snip.request(t.meta, { start, end, codes: [], columns: [] })
    t.src = Boolean(r.switch) && !wide
    if (r.switch) switched.push({ id: t.meta.id, notice: r.switch.notice })
    // 两张表里有同名的列，后一张的改个名字
    t.as = Object.fromEntries(t.items.map(i => [i.field, taken.has(i.field) ? `${i.field}_${t.meta.id}` : i.field]))
    Object.values(t.as).forEach(f => taken.add(f))
    if (t.src) t.as._src = tables.filter(x => x.meta.failover?.from).length > 1 ? `_src_${t.meta.id}` : '_src'
  }

  // 类别筛过：知道是哪一类就按类别挑，不知道才把代码一个个写出来
  const tag = scope === 'group' && spec.tag !== undefined && spec.tag !== null && GROUPS[lead.id].tag ? spec.tag : null
  const picked = tag === null ? codes : null
  const days = periods(lead, start, end)
  const per = picked ? picked.length : Math.max(spec.perDay ?? 0, ...columns.map(c => c.item.all?.rows ?? 0))
  // 库里的行比表上的多：两融表里有 ETF（多 15%），财报同一期有好几版（全部公司平均不到 2 版，单独一家见过 6 版）
  const raw = per * days * (tables.some(t => t.newest.length) ? (picked ? 6 : 2) : 1.15)
  const how = raw > GET_MAX ? 'export' : 'get_data'
  const each = spec.shown ?? (tag !== null && codes ? codes.length : industry ? null : picked ? picked.length : spec.perDay)
  return { scope, wide, industry, start, end, one, codes: picked, tag, tables, lead, switched, days, how, raw,
    cut: raw > EXPORT_MAX * 0.9 ? (raw / days * (report(lead) ? 4 : 262) > EXPORT_MAX * 0.9 ? 'M' : 'Y') : null,
    rows: wide ? days : each === null || each === undefined ? null : each * days,
    heads: columns.map(c => {
      const t = tables.find(x => x.meta.id === c.meta.id)
      return [t.as[c.item.field], columnName(c, scope, t.away ? said(t.meta, t.day) : '')]
    }) }
}

/** 从哪天到哪天，加上取数用的那几行：一天直接 get_data；好几天的写成一个 take，超过上限自己换成导出。 */
function opening(p) {
  const many = p.codes ? ', codes=codes' : ''
  const read = `pd.read_parquet("${EXPORTS}" + info["filename"])`
  const out = []
  if (p.codes) {
    const rows = []
    for (let i = 0; i < p.codes.length; i += 8) rows.push(p.codes.slice(i, i + 8).join(' '))
    // 代码是人贴进来的：有别的符号就一个个加引号写，不放进三引号里
    out.push(p.codes.length <= 5 || p.codes.some(c => !/^[\w.-]+$/.test(c)) ? `codes = ${list(p.codes)}` : `codes = """\n${rows.join('\n')}\n""".split()`)
  }
  if (p.one && p.how === 'get_data') {
    out.push(report(p.lead) ? `period = ${q(p.start)}  # 换一期改这里：0331 一季报，0630 中报，0930 三季报，1231 年报` : `day = ${q(p.start)}  # 换一天改这里`)
    out.push('ask = dict(limit=20000, as_dataframe=True)  # 不写 limit 最多给 2,000 行，超过就是空表')
    return out
  }
  out.push(`start, end = ${q(p.start)}, ${q(p.end)}  # 改日期改这里`)
  out.push('ask = dict(limit=20000, as_dataframe=True)  # 不写 limit 最多给 2,000 行，超过就是空表', '')
  if (p.cut) out.push('def take(table, fields):',
    `    # 一次最多导出 500 万行，日期长，${p.cut === 'Y' ? '一年' : '一个月'}存一个文件再接起来`, '    parts = []',
    `    for p in pd.period_range(start, end, freq="${p.cut}"):`,
    '        a, b = max(start, f"{p.start_time:%Y%m%d}"), min(end, f"{p.end_time:%Y%m%d}")',
    `        info = eaqs_api.export(table, start=a, end=b, fields=fields${many})`,
    '        if info["rows"]:', `            parts.append(${read})`,
    '    return pd.concat(parts, ignore_index=True)', '')
  else if (p.how === 'export') out.push('def take(table, fields):',
    '    # 超过一次 20,000 行的上限，先存成文件再读回来',
    `    info = eaqs_api.export(table, start=start, end=end, fields=fields${many})`, `    return ${read}`, '')
  else out.push('def take(table, fields):', `    want = dict(table=table, start=start, end=end, fields=fields${many})`,
    '    df = eaqs_api.get_data(**want, **ask)',
    '    if df.attrs["truncated"]:  # 日期改长了，超过 20,000 行：先存成文件再读回来',
    '        info = eaqs_api.export(**want)', `        df = ${read}`, '    return df', '')
  return out
}

/** 取一张表；财报的表接着挑最后公告的那一版。 */
function fetching(p, t, name, own = []) {
  const key = t.away ? ['ts_code'] : [t.date, 'ts_code']
  const fields = [...new Set([...key, ...own, ...t.items.map(i => i.field), ...(t.src ? ['_src'] : []), ...t.newest])]
  const out = []
  if (t.away) out.push(`# ${t.items.map(i => i.name).join('、')}${report(t.meta) ? '是财报里的数' : '是每天的数'}，取 ${said(t.meta, t.day)}，按代码拼（换一期，下面的列名也要改）`)
  const plain = t.away || (p.one && p.how === 'get_data')
  const at = t.away ? q(t.day) : report(t.meta) ? 'period' : 'day'
  out.push(plain
    ? call(`${name} = eaqs_api.get_data`, [q(t.meta.id), ...(p.codes ? ['codes=codes'] : []), `start=${at}`, `end=${at}`, `fields=${list(fields)}`, '**ask'])
    : call(`${name} = take`, [q(t.meta.id), list(fields)]))
  if (t.newest.length) out.push('# 同一家公司同一期会有好几版，只留最后公告的',
    `${name} = ${name}.sort_values(${list(t.newest)}, na_position="first", kind="stable")`,
    `${name} = ${name}.drop_duplicates(${list(key)}, keep="last")`)
  const other = Object.fromEntries(Object.entries(t.as).filter(([a, b]) => a !== b))
  if (Object.keys(other).length) out.push(`${name} = ${name}.rename(columns=${dict(other)})`)
  return out
}

/** 名称、申万一级行业，只留在市的。返回 [那几行, 多出来的列]。 */
function stocks(p) {
  if (p.wide && !p.industry) return p.scope === 'list' ? [[], []] : [['', '# 只留现在还在市的 A 股',
    'who = eaqs_api.get_data("stock_basic", fields=["ts_code", "list_status"], **ask)',
    'df = df[df["ts_code"].isin(who.loc[who["list_status"] == "L", "ts_code"])]'], []]
  const all = p.scope !== 'list'
  const out = ['', all ? '# 配上名称和申万一级行业，只留现在还在市的 A 股（ETF、B 股、已退市的在这里去掉）' : '# 配上名称和申万一级行业',
    `who = eaqs_api.get_data("stock_basic", fields=${list(['ts_code', 'name', ...(all ? ['list_status'] : [])])}, **ask)`,
    'sw = eaqs_api.get_data("index_member_all", fields=["ts_code", "l1_name", "is_new"], **ask)',
    `who = who${all ? '[who["list_status"] == "L"]' : ''}.merge(sw[sw["is_new"] == "Y"], on="ts_code", how="left")`,
    `df = df.merge(who, on="ts_code"${all ? '' : ', how="left"'})`]
  if (p.industry) out.push(`df = df[df["l1_name"] == ${q(p.industry)}]`)
  return [out, [['name', '名称'], ['l1_name', '申万一级行业']]]
}

/** 指数、基金、期货……的名称和类别。返回 [那几行, 多出来的列, 要在自己表里多取的列]。 */
function group(p) {
  const g = GROUPS[p.lead.id], out = [], heads = [], own = []
  const [nt, nc, nf] = g.names ? split(g.names) : [], [tt, tc, tf] = g.tag ? split(g.tag) : []
  const words = p.lead.fields.find(f => f.field === 'ts_code')?.values
  if (nf || words) heads.push([nf ?? 'name', '名称'])
  if (tf) heads.push([tf, g.label])
  if (nf && !nt) own.push(nf)
  if (tf && !tt) own.push(tf)
  if (p.wide && p.tag === null) return [[], [], []]
  if (words) out.push('', '# 配上名称', `df["name"] = df["ts_code"].map(${table(words)})`)
  const from = new Map()
  if (nt) from.set(nt, [nc, nf])
  if (tt) from.set(tt, [...new Set([...(from.get(tt) ?? [tc]), tf])])
  for (const [table, cols] of from) {
    out.push('', `# 配上${[table === nt ? '名称' : '', table === tt ? g.label : ''].filter(Boolean).join('和')}`)
    if (BIG.has(table)) out.push(`info = eaqs_api.export(${q(table)}, fields=${list(cols)})  # 名单有三万多行，也先存成文件`,
      `who = pd.read_parquet("${EXPORTS}" + info["filename"])`)
    else out.push(`who = eaqs_api.get_data(${q(table)}, fields=${list(cols)}, **ask)`)
    if (cols[0] !== 'ts_code') out.push(`who = who.rename(columns={${q(cols[0])}: "ts_code"}).drop_duplicates("ts_code", keep="last")`)
    out.push('df = df.merge(who, on="ts_code", how="left")')
  }
  if (tt && TAGS[tt]) out.push(call(`df[${q(tf)}] = df[${q(tf)}].replace`, [dict(TAGS[tt])]))
  if (p.tag !== null) out.push(p.tag === '' ? `df = df[df[${q(tf)}].isna()]` : `df = df[df[${q(tf)}] == ${q(p.tag)}]`)
  return [out, heads, own]
}
const split = s => { const i = s.split('.'); return i.length === 2 ? ['', '', i[1]] : i }

function python(p) {
  const [who, extra, own] = p.scope === 'group' ? group(p) : [...stocks(p), []]
  const body = [...opening(p), ...fetching(p, p.tables[0], 'df', own)]
  for (const t of p.tables.slice(1)) {
    const key = t.away ? ['ts_code'] : [t.date, 'ts_code']
    if (!t.away && t.date !== p.tables[0].date) throw new Error('两张表的日期列不一样')
    const keep = t.newest.length ? `more[${list([...key, ...Object.values(t.as)])}]` : 'more'
    body.push('', ...fetching(p, t, 'more'), `df = df.merge(${keep}, on=${key.length > 1 ? list(key) : q(key[0])}, how="left")`)
  }
  body.push(...who, '')
  const date = p.tables[0].date
  if (p.wide) {
    body.push(`# 日期往下，代码往右，格子里是${p.heads[0][1]}`,
      `df = df.pivot(index=${q(date)}, columns="ts_code", values=${q(p.heads[0][0])}).rename_axis(index="日期", columns="代码")`)
  } else {
    const heads = [[date, '日期'], ['ts_code', '代码'], ...extra, ...p.heads,
      ...p.tables.filter(t => t.src).map(t => [t.as._src, t.as._src])]
    body.push('names = {', ...heads.map(([a, b]) => `    ${q(a)}: ${q(b)},`), '}',
      `df = df.sort_values(${list([date, 'ts_code'])}, ignore_index=True)[list(names)].rename(columns=names)`)
  }
  body.push('print(df)')
  const text = body.join('\n')
  const notes = p.switched.map(s => `# ${s.id}：${s.notice}${p.wide ? '' : '；每行的 _src 是来源标记'}`)
  return [HEAD, ...notes, ...(/\bpd\./.test(text) ? ['import pandas as pd'] : []), 'import eaqs_api', '', text, ''].join('\n')
}

function prompt(p) {
  const small = p.scope !== 'stocks' && !p.wide && p.rows !== null && p.rows <= 200
  const whole = p.scope === 'stocks' ? '全部股票，不要写代码' : p.codes ? `代码 ${p.codes.join('、')}` : `全部，不要写代码`
  const span = p.one ? said(p.lead, p.start) : `${said(p.lead, p.start)} 至 ${said(p.lead, p.end)}`
  const about = p.rows === null ? '' : `${p.one ? '应该是' : '大约'} ${num(p.rows)} 行`
  const g = p.scope === 'group' ? GROUPS[p.lead.id] : null
  const own = g ? [g.names, g.tag].filter(s => s?.startsWith('.')).map(s => s.slice(1)) : []
  const of = s => { const [t, , f] = split(s); return `${t} 的 ${f}` }
  const lines = [`请用 eaqs-db 数据库（MCP）取数${small ? '' : '，存成文件'}。`]
  for (const t of p.tables) {
    const r = snip.request(t.meta, { start: p.start, end: p.end, codes: [], columns: [t.date, 'ts_code', ...(t.meta === p.lead ? own : []), ...t.items.map(i => i.field), ...t.newest] })
    lines.push(`表：${r.id}（${r.name}，来源 ${r.source}）`, `  字段：${r.columns.join(', ')}`,
      `  日期：${r.dateMeaning} ${t.away ? said(t.meta, t.day) : span}`)
    if (r.switch) lines.push(`  注意：${r.switch.notice}。取到的每行有来源标记 _src，回答时写明哪些天来自备用源。`)
  }
  lines.push(`范围：${whole}`)
  lines.push(small ? '要求：先用 describe_table 确认字段和单位，再用 get_data 取数（limit 写 20000），列成表格。'
    : `要求：先用 describe_table 确认字段和单位，再用 export 导出成 csv${p.cut ? `，${p.cut === 'Y' ? '一年' : '一个月'}导一个文件（一次最多 500 万行）` : ''}。不要用 get_data，超过上限它一行也不给。`)
  const then = []
  if (p.tables.some(t => t.newest.length)) then.push(`同一家公司同一期有好几版，按 ${[...new Set(p.tables.flatMap(t => t.newest))].join('、')} 排，只留最后公告的一版（没填的算最早）`)
  if (p.scope === 'stocks') then.push('只留 stock_basic 里 list_status 是 L 的（现在还在市的 A 股）')
  if (p.industry) then.push(`只留申万一级行业是「${p.industry}」的（index_member_all 里 is_new 是 Y 的 l1_name）`)
  const raw = g?.tag && Object.entries(TAGS[split(g.tag)[0]] ?? {}).find(([, v]) => v === p.tag)?.[0]
  if (p.tag !== null) then.push(`只留${g.label}是「${p.tag || '没有填'}」的（${g.tag.startsWith('.') ? `本表的 ${g.tag.slice(1)}` : of(g.tag)}${raw ? `，库里写成 ${raw}` : ''}）`)
  const names = p.wide ? [] : g ? [g.names && !g.names.startsWith('.') && `名称（${of(g.names)}）`, g.tag && !g.tag.startsWith('.') && `${g.label}（${of(g.tag)}）`].filter(Boolean)
    : ['名称（stock_basic 的 name）', '申万一级行业（index_member_all 里 is_new 是 Y 的 l1_name）']
  if (names.length) then.push(`按代码配上${names.join('、')}`)
  if (p.tables.length > 1) then.push(`以 ${p.lead.id} 的行为准，按${p.tables.some(t => t.away) ? '代码' : '代码和日期'}拼成一张表`)
  if (p.wide) then.push('排成日期往下、代码往右')
  if (then.length) lines.push(`整理：${then.join('；')}。`)
  if (!small) lines.push(`告诉我文件名和行数${about ? `（${then.length ? '整理完' : ''}${about}）` : ''}。${then.length ? '不能整理文件的话直接说，把导出的文件名和行数告诉我。' : ''}不要把每一行都列在回答里。`)
  lines.push('没有数的留空，不要写 0。写明数据来源和数据截止日。')
  return lines.join('\n') + '\n'
}

/**
 * @param {{scope: 'stocks'|'list'|'group', codes?: string[]|null, industry?: string|null, start: string, end: string,
 *   columns: {meta: object, item: object, day?: string}[], perDay: number, wide?: boolean, tag?: string|null, shown?: number}} spec
 *   第一个数是主角：有哪几行看它，别的数按代码和日期拼上去，拼不上的留空。
 *   day：这一列看的是哪一天，和 start 不一样时单独取。
 *   tag：group 筛过类别时，页面上那个类别的写法（「一级行业」「股票型」，没有类别的是 ''）；给了就按类别挑，不把代码写出来。
 *   shown：左边表上一天剩几行，筛了行业时给；不给的话 rows 是 null，不猜。
 * @returns {{python: string, prompt: string, how: 'get_data'|'export', rows: number|null}}
 */
export function manyCode(spec) {
  const p = plan(spec)
  return { python: python(p), prompt: prompt(p), how: p.how, rows: p.rows }
}
