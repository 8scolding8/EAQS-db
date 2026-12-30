// 找数：按人的问法搜（「市盈率」「银行股的市净率」「沪深300市盈率」「两融余额是多少」「10年国债」，也认「茅台市盈率」），不要求知道表名。
// 没说是谁的，给的是全部股票；写了名字的才给那一只。
// 不碰页面（node 里也能用）。数据来自 _site/finder.json（常用指标）、words.json（在市股票）和 index.json（全部表和字段）。

import { TIME } from './asked.js'

/** 问话里的客气话和虚词：整句搜不到时去掉再搜一次（先按原样搜，免得「最新价」「历史名称」这类真名字被拆掉）。 */
const NOISE = new RegExp(`${TIME}|请问|帮我|告诉我|给我|我想|我要|想要|想看|想知道|看看|看一下|查一下|查询|查|最[近新]一期|最近|最新|现在|当天|当前|一共|有?(?:哪些|哪几[只个家]|哪[只个家]|多少[只个家]?|几[只个家])|怎么样|怎么|如何|是什么|在哪里|在哪|哪里|有没有|走势|曲线|历史|历年|每天|每日|几天|数据|下载|导出|是|的|了|呢|吗`, 'g')
/**
 * 日期的各种写法理成一种：「2020 年」「12 月 10 日」中间空了格，2026/12/10、2026.12.10，照页面上抄来的 12-10。
 * 利率里的「3月」说的是期限，不是三月份：Shibor 3月 → Shibor 3个月；带了年、日、「份」的（去年12月国债收益率）才是日子。
 * 只有 1、2、3、4、6、9 月是常见的期限，10月、11月说的就是月份；拆借利率还有 12 个月的。LPR 只有 1 年、5 年，净资产收益率、毛利率不是利率。
 */
const RATE = /[shl]ibor|拆借|国债|美债|国开债|存单|逆回购|(?<![毛净])利率|(?<!资产)收益率/i, IBOR = /[shl]ibor|拆借/i
const plainDate = q => {
  q = q.replace(/(?<!\d)(20\d\d|\d{1,2})\s+(?=[年月日号](?!报))/g, '$1').replace(/(?<=\d年)\s+(?=\d{1,2}月)|(?<=\d月)\s+(?=\d{1,2}[日号])/g, '')
    .replace(/(?<!\d)(20\d\d)([/.])(\d{1,2})\2(\d{1,2})(?!\d)/g, '$1-$3-$4').replace(/(?<![\d\-.年])(0[1-9]|1[0-2])-([0-3]\d)(?=[^\d\-.年月天日个只倍%]|$)/g, '$1月$2日')
  return RATE.test(q) && !/期货|期权/.test(q) ? q.replace(/(?<![\d年近])(\d{1,2})月期?(?!\d{1,2}[日号]|份|合约)/g, (all, n) => (/^0?[123469]$/.test(n) || +n === 12 && IBOR.test(q) ? `${+n}个月` : all)) : q
}
/** 去掉了哪几个说时间的字。带在结果里，页面照着给那一期，或者写明没有（asked.js）。 */
const timed = q => { const t = q.match(new RegExp(TIME, 'g')); return t ? { time: t } : {} }
/** 要的是全部股票，不是哪一只：「所有股票的市盈率」「全市场换手率」「市盈率最低的股票」「市净率排名」。最高价、最低价是数的名字，不算。 */
const WIDE = /(?:全部|所有|全体|每一?只|各只|各个)(?:的)?(?:a股|股票|个股|上市公司|公司)|(?:全部|所有|全体|每一?个|各个)(?:的)?(?=行业|指数|概念|板块|基金|etf|期货|品种|合约)|全市场|全a股?|(?:个股)?排(?:名|行榜?|序)|从[高大]到[低小]|从[低小]到[高大]|最[高低大小](?!价)(?:的)?(?:股票|个股|公司|那?几只|\d+只)?|前\d+[名只]|(?:比较|偏|较|很)[高低]|[高低]的(?:股票|个股|公司)?/g
/** 要的是低的那一头（1）、高的那一头（-1），还是没说（0）。 */
const toward = s => (/最[低小]|从[低小]到|(?:比较|偏|较|很)低|低的/.test(s) ? 1 : /最[高大]|从[高大]到|(?:比较|偏|较|很)高|高的/.test(s) ? -1 : 0)
/** 一个行业的股票：「银行股」「银行的股票」「医药公司」。后面跟着别的字、合起来是另一个词的（银行股息率、汽车股价）不算；前面没说「所有、哪家」又不带「股」字的（银行 市净率）说的是行业整体。 */
const KIND = '(?:a股|股票|个股|上市公司|公司|股(?![息价东本权份指比民数]))', EVERY = '(?:所有|全部|全体|各家|各个|每一?[家只个]|哪一?[家只个]|哪几[家只个]|哪些|整个)'
/** 嘴上的叫法 → 申万一级行业的名字。白酒、证券、半导体这些更细的不写在这里：按股票名单里它们归在哪个申万行业现算。 */
const TRADE = { 地产: '房地产', 医药: '医药生物', 军工: '国防军工', 有色: '有色金属', 家电: '家用电器', 化工: '基础化工', 机械: '机械设备', 建材: '建筑材料', 农业: '农林牧渔', 食品: '食品饮料', 石化: '石油石化', 券商: '证券', 芯片: '半导体', 中药: '中成药', 酒: '白酒' }
/** 嘴上的说法 → 库里的叫法：「哪个行业涨得最多」说的是涨跌幅从高到低。 */
const SAID = [[/涨(?:得|幅)?最(?:多|大|高|狠|好|猛)的?/g, ' 涨跌幅 从高到低 '], [/跌(?:得|幅)?最(?:多|大|狠|惨)的?/g, ' 涨跌幅 从低到高 '], [/(?:股价)?最贵的?/g, ' 收盘价 从高到低 '],
  [/大盘(?=[涨跌]了?(?:多少|几个点|没|吗))/g, '上证指数'], [/[涨跌]了?(?:多少|几个点|没有?|吗)/g, ' 涨跌幅 ']]
/** 句末的标点、括号不算字：「市盈率。」就是「市盈率」，「市盈率（近12个月）」照页面上抄来的也要找得到。 */
const trim = q => q.replace(/[（()）]/g, '').replace(/[?？!！。．.，,、;；:：\s]+$/, '')

/** 首页 16 类的先后：每天都看的在前。清单里新加的类排在最后。 */
const ORDER = ['价格和成交', '估值和市值', '业绩和财务', '指数和行业', '融资融券', '利率和债券', '资金流向', '股东和分红', '涨停和龙虎榜', 'ETF和基金', '海外市场', '汇率和黄金', '宏观经济', '期货', '期权', '名单和日历']
const rankOf = name => (ORDER.indexOf(name) + 1 || 99)
/** 没有常用指标的表归到哪一类：按登记的分组对应过来，从最细的一级往上找。 */
const GROUP = { 基础数据: '名单和日历', 行情数据: '价格和成交', 财务数据: '业绩和财务', 参考数据: '股东和分红', 特色数据: '业绩和财务', 两融及转融通: '融资融券', 资金流向数据: '资金流向', 打板专题数据: '涨停和龙虎榜',
  ETF专题: 'ETF和基金', 公募基金: 'ETF和基金', 指数专题: '指数和行业', 期货数据: '期货', 现货数据: '汇率和黄金', 期权数据: '期权', 债券专题: '利率和债券', 外汇数据: '汇率和黄金', 官方储备资产: '宏观经济', 港股数据: '海外市场', 美股数据: '海外市场',
  利率数据: '利率和债券', 美国利率: '利率和债券', 国内宏观: '宏观经济', 国际宏观: '海外市场' }

/** 表的先后：规范层、应用层在前，贴源层（来源的原样）在后。 */
const deep = t => (t.layer === '贴源层' ? 1 : 0)

/** 这个指标是不是一只股票一个数（全部股票放在一起看，也能单独看一只）。 */
export const perStock = c => !!c.stock

const low = s => String(s ?? '').toLowerCase()
/** 全角字母、数字换成半角，长度不变。 */
const half = s => s.replace(/[！-～]/g, c => String.fromCharCode(c.charCodeAt(0) - 0xFEE0))
/** 股票名在来源里会夹空格和全角字母（「万 科Ａ」「五 粮 液」），写给人看、拿来搜都要理顺。 */
export const tidy = s => half(String(s ?? '')).replace(/(?<=[\u4e00-\u9fff])[\s\u3000]+(?=[\u4e00-\u9fff])/g, '')
/** 十年国债 → 10年国债、三个月 → 3个月：库里的名字都写阿拉伯数字。 */
const DIGIT = { 一: '1', 二: '2', 两: '2', 三: '3', 五: '5', 六: '6', 七: '7', 十: '10' }
const digits = s => s.replace(/[一二两三五六七十](?=年|个月|周|天)/g, c => DIGIT[c])
/** 大家嘴上的简称，名字里连不成一段，查不到的几个。 */
const NICK = { 工行: '工商银行', 建行: '建设银行', 农行: '农业银行', 中行: '中国银行', 交行: '交通银行', 招行: '招商银行', 邮储: '邮储银行', 中石油: '中国石油', 中石化: '中国石化', 中海油: '中国海油', 中移动: '中国移动', 中免: '中国中免', 东财: '东方财富', 宁王: '宁德时代' }
const inOrder = (name, w) => { let i = 0; for (const c of name) if (c === w[i]) i++; return i === w.length }

const esc = s => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
/** 名字里有没有这个词。英文要从一个词的开头对起：hibor（香港）不算在 shibor（上海）里。 */
const has = (s, w) => {
  if (!/^[a-z]/.test(w)) return s.includes(w)
  for (let i = s.indexOf(w); i >= 0; i = s.indexOf(w, i + 1)) if (!/[a-z]/.test(s[i - 1] ?? '')) return true
  return false
}

/** 一个词和一个名字有多像：一字不差 > 开头就是 > 别名就是 > 字段名就是 > 中间有 > …… 0 是不沾边。 */
function score(n, w) {
  if (n.name === w || n.key === w) return 100   // daily_basic.pe_ttm：表名加列名，从代码里抄来的
  if (n.name.startsWith(w)) return n.alias.includes(w) ? 95 : 92
  if (n.alias.includes(w)) return 90
  if (n.id === w) return 75
  const kin = n.theme?.startsWith(w) || n.theme?.endsWith(w)   // 说的就是这一类：搜「利率」先出利率和债券那一类，毛利率、净利率在后
  if (has(n.name, w)) return kin ? 70 : 60
  if (kin) return 62
  if (n.alias.some(a => has(a, w))) return 50
  if (w.length > 3 ? has(n.id, w) : w.length > 2 && !/^[a-z]+$/.test(w) ? has(n.id, w) : n.id === w || new RegExp(`(^|_)${esc(w)}(_|$)`).test(n.id)) return 30   // pe 不去匹配 open、type、period；lpr 不去匹配 s_info_lprice
  return w.length >= 3 && (w.match(/[a-z]+/g) ?? []).every(x => has(n.name, x)) && inOrder(n.name, w) ? 25 : 0
}

export function createFinder(index, items, stocks = [], sw = []) {
  const byId = new Map(index.tables.map(t => [t.id, t]))
  // 旧名字也找得到：写惯了 daily.close、收藏里存着旧地址的，搜到、点开的是换过的那一列
  const was = new Map(), wasIn = new Map()
  for (const m of index.moved ?? []) { const [t] = m.new.split('.'), [o] = m.old.split('.'); (was.get(m.new) ?? was.set(m.new, []).get(m.new)).push(low(m.old), low(m.old.split('.')[1])); if (o !== t) (wasIn.get(t) ?? wasIn.set(t, new Set()).get(t)).add(low(o)) }
  const themes = new Map(index.tables.map(t => [t.id, new Set()]))
  for (const c of items) { c.t = byId.get(c.table); themes.get(c.table)?.add(c.theme) }   // 每个指标带着它那张表：能不能用、多久更新、数据到哪天都从这里看
  for (const [id, set] of themes) if (!set.size) set.add(byId.get(id).theme || ([...byId.get(id).group].reverse().map(g => GROUP[g]).find(Boolean) ?? '名单和日历'))
  const list = items.map(c => ({ c, key: low(`${c.table}.${c.field}`), name: low(c.name), id: low(c.field), alias: [...c.alias.map(low), ...(was.get(`${c.table}.${c.field}`) ?? [])], theme: low(c.theme), more: low(`${c.object} ${c.theme} ${c.plain} ${(c.all?.list ?? []).map(x => x[1]).join(' ')}`), kin: new Set((c.all?.list ?? []).map(x => low(x[1]))) }))
  const main = new Set(items.map(c => c.code).filter(Boolean))   // 沪深300 有沪、深两个代码，点位那一条用的是哪个就认哪个
  const taken = new Set(items.map(c => `${c.table}.${c.field}`))
  const fields = index.tables.flatMap(t => (index.fields[t.id] ?? []).filter(f => !f[0].startsWith('_') && !taken.has(`${t.id}.${f[0]}`))
    .map(f => ({ f: { table: t.id, t, field: f[0], name: f[1] || f[0], unit: f[2] || '' }, key: low(`${t.id}.${f[0]}`), name: low(f[1]), id: low(f[0]), alias: [], more: '' })))
  const tables = index.tables.map(t => ({ t, name: low(t.name), id: low(t.id), alias: [...(wasIn.get(t.id) ?? [])].filter(x => !byId.has(x)), more: low(`${t.group.join(' ')} ${t.row ?? ''}`) }))
  let people = [], trades = new Map()
  /** trades：行业的叫法 → 申万一级行业。细行业（白酒）里八成以上的股票归在同一个申万行业，才算它归在那里。 */
  function setStocks(rows, sw = []) {
    people = rows.map(([code, name, py, industry]) => ({ code, name: tidy(name), py, industry, low: low(tidy(name)) }))
    const fine = new Map()
    people.forEach((s, i) => { if (s.industry && sw[i]) { const n = fine.get(s.industry) ?? new Map(); n.set(sw[i], (n.get(sw[i]) ?? 0) + 1); fine.set(s.industry, n) } })
    trades = new Map()
    for (const [name, n] of fine) { const all = [...n.values()].reduce((a, b) => a + b, 0), [to, most] = [...n].sort((a, b) => b[1] - a[1])[0]; if (most >= all * .8) trades.set(low(name), to) }
    for (const x of new Set(sw)) if (x) trades.set(low(x), x)
    for (const [said, name] of Object.entries(TRADE)) if (trades.has(name)) trades.set(said, trades.get(name))
  }
  setStocks(stocks, sw)
  /** 「所有银行股的市净率」→ { to: 银行, said: 银行, rest: 市净率 }；「招商银行股票」说的是一只股票，不算。 */
  function sector(ask) {
    if (!trades.size) return null
    const names = [...trades.keys()].sort((a, b) => b.length - a.length).join('|'), m = new RegExp(`^(.*?)(${EVERY})?(?:的)?(${names})(?:行业|板块|类)?(?:的|里面?的?|当中)?(${EVERY})?(${KIND})?(?:里面?|当中)?(.*)$`).exec(ask)
    if (!m || !(m[2] || m[4] || m[5])) return null
    const [, before, , said] = m, lead = before.replace(WIDE, ' ').replace(NOISE, ' ')
    if (lead.trim() && !/[\s的]$/.test(before) && !known(lead.trim())) return null
    return { said, to: trades.get(said), rest: `${before} ${m[6]}` }
  }

  const known = w => list.some(n => score(n, w) >= 50)
  /** 一个词是不是在说某只股票：代码、拼音首字母、名字。命中超过 8 只的（银行、科技）当普通词。 */
  function who(w) {
    if (/^\d{6}(\.[a-z]{2})?$/.test(w)) { const got = people.filter(s => low(s.code).startsWith(w)); return got.length ? got : people.filter(s => s.code.startsWith(w.slice(0, 6))) }   // 600519.SZ：后缀写错了，六位数对得上就是它
    if (/^[a-z*]{3,}$/.test(w)) return people.filter(s => s.py === w)
    if (w.length < 2 || clock.test(w)) return []   // 「今天上证指数」说的不是今天国际
    if (NICK[w]) return people.filter(s => s.name === NICK[w])
    const got = people.filter(s => s.low.includes(w)).sort((a, b) => a.name.length - b.name.length)
    return got.length > 8 && got[0].low !== w ? [] : got.slice(0, 8)
  }

  /** 把问话拆成「谁」和「什么」：茅台市盈率 → 贵州茅台 + 市盈率。 */
  function split(q) {
    const words = digits(low(half(q))).replace(/^[\s/]+/, '').split(/[\s,，、;；]+/).filter(Boolean).map(w => w.replace(/^(?:sh|sz|bj)\.?(\d{6})$/, '$1'))   // sh600519 也是一种写法
    for (const w of words) {
      if (known(w)) continue
      let got = who(w)
      if (got.length) return { stocks: got, words: words.filter(x => x !== w) }
      for (let n = Math.min(w.length - 1, 6); n >= 2; n--) {
        for (const [a, b] of [[w.slice(0, n), w.slice(n)], [w.slice(-n), w.slice(0, -n)]]) {
          if (b.length < 2 || !known(b)) continue
          got = who(a)
          if (known(a) && got[0]?.low !== a) continue   // 「黄金价格」说的是黄金，不是招金黄金
          if (got.length) return { stocks: got, words: words.map(x => (x === w ? b : x)) }
        }
      }
    }
    return { stocks: [], words }
  }

  /** 「沪深300市盈率」「银行 市净率」：清单里是全部指数、全部行业的，词里写了哪一个就是哪一个。 */
  function whose(c, words) {
    const l = c?.all?.list ?? [], n = list.find(x => x.c === c)
    if (!l.length) return {}
    const got = words.map(w => l.filter(r => low(r[1]) === w || low(r[0]) === w)).find(x => x.length)
      ?? words.filter(w => w.length > 1 && score(n, w) < 50).map(w => l.filter(r => low(r[1]).includes(w))).find(x => x.length === 1) ?? []
    const one = got.find(r => main.has(r[0])) ?? got[0]
    return one ? { whose: { code: one[0], name: one[1] } } : {}
  }

  /** 每个词都要沾边才算；按像的程度从高到低，一样像的照原来的顺序。 */
  function rank(all, words, limit) {
    const out = []
    for (const [i, n] of all.entries()) {
      let sum = 0
      for (const w of words) { const s = score(n, w) || (n.kin?.has(w) ? 40 : has(n.more, w) ? 15 : 0); if (!s) { sum = 0; break } sum += s }
      if (sum) out.push([sum, i, n])
    }
    return out.sort((a, b) => b[0] - a[0] || a[1] - b[1]).slice(0, limit).map(x => x[2])
  }

  /** 连着写的两样东西拆开：沪深300市盈率 → 沪深300 + 市盈率。哪种拆法对得上的指标最像，就用哪种。 */
  function pair(words) {
    if (words.length !== 1 || words[0].length < 4 || /^\d+$/.test(words[0])) return words   // 一串数字是代码，不拆
    const w = words[0]
    let best = null
    for (let n = 2; n <= w.length - 2; n++) {
      const two = [w.slice(0, n), w.slice(n)]
      const top = rank(list, two, 1)[0]
      const s = top && two.some(x => score(top, x) >= 50) ? two.reduce((a, x) => a + score(top, x), 0) + Math.min(n, w.length - n) : 0
      if (s > (best?.s ?? 0)) best = { s, two }
    }
    return best?.two ?? words
  }

  function look(q, limit) {
    let { stocks, words } = split(q)
    const stock = stocks[0] ?? null
    if (stock) words = words.map(w => w.replace(/^(?:股票|个股|a股)/, '')).filter(Boolean)   // 「招商银行股票的市净率」
    if (!rank(list, words, 1).length && !rank(fields, words, 1).length && !rank(tables, words, 1).length) words = pair(words)
    if (stock && !words.length) return { stock, stocks, words, items: items.filter(perStock), fields: [], tables: [] }   // 只写了一只股票：把能按它看的指标全列出来
    const got = own(rank(list, words, limit), stock, words)
    return { stock, stocks, words, items: got, ...(stock ? {} : whose(got[0], words)), fields: rank(fields, words, limit).map(n => n.f), tables: rank(tables, words, limit).map(n => n.t) }
  }

  // sure：打的那个字在所有名字里都没出现过（赢），八成是打错；出现过的（存款利率的「存」）可能真是另一样东西，只问一句，不替人换
  /** 打错一个字：市赢率 → 市盈率。和某个名字、别名一样长、只差一个字的那段换过来；最长的那个名字优先。本来就写对的那段不动（市盈率和市净率也只差一个字）。 */
  const plainNames = [...new Set(items.flatMap(c => [c.name.replace(/[（(].*$/, ''), ...c.alias]).map(low))].filter(n => n.length >= 3 && /^[\u4e00-\u9fff]+$/.test(n)).sort((a, b) => b.length - a.length)
  const usual = new Set([...list, ...fields, ...tables].flatMap(n => [...n.name]))
  function mend(q) {
    const s = digits(low(half(q))), right = new Array(s.length).fill(false)
    for (const n of plainNames) for (let at = s.indexOf(n); at >= 0; at = s.indexOf(n, at + 1)) right.fill(true, at, at + n.length)
    for (const n of plainNames) for (let i = 0; i + n.length <= s.length; i++) {
      const w = s.slice(i, i + n.length)
      if (!/\s/.test(w) && [...w].filter((c, k) => c !== n[k]).length === 1 && !(n.length < 4 && i > 0 && !/\s/.test(s[i - 1]) && usual.has([...w].find((c, k) => c !== n[k]))) && !right[i + [...w].findIndex((c, k) => c !== n[k])]) return { from: w, to: n, q: s.slice(0, i) + n + s.slice(i + n.length), sure: !usual.has([...w].find((c, k) => c !== n[k])) }
    }
    return null
  }

  /** 一串没认出来的字里，认得的那一段（最长的一个指标名或别名）：「存款利率」里的「利率」。 */
  const heard = [...new Set(items.flatMap(c => [c.name.replace(/[（(].*$/, ''), ...c.alias]).map(low))].filter(n => n.length >= 2).sort((a, b) => b.length - a.length)
  const part = w => { const n = heard.find(x => w.includes(x)); return n ? [n] : [] }

  /** 股票名打错一个字、代码少打一两位：五粮夜 → 五粮液，60051 → 600519。只列出来问，不替人换。 */
  const near = w => (/^\d{4,6}$/.test(w) ? people.filter(s => s.code.startsWith(w.slice(0, 5))).slice(0, 5) : w.length < 3 ? [] : people.filter(s => s.low.length === w.length && [...w].filter((c, k) => c !== s.low[k]).length === 1).slice(0, 5))

  /** 「去年 净利润」：说明里正好写着「去年」的那个数不是要的，这个词说的是时间。 */
  const clock = new RegExp(`^(?:${TIME})$`), vague = r => { const n = r.items.length ? list.find(x => x.c === r.items[0]) : null; return !!n && r.words.some(w => clock.test(w) && !score(n, w)) }

  /** 说了要哪一批股票、没说要哪个数的（「银行股」）：先给涨跌幅。 */
  const batch = ({ said, to }, wide = 0) => ({ stock: null, stocks: [], words: [], items: items.filter(c => perStock(c) && c.all && c.name === '涨跌幅'), fields: [], tables: [], wide, sector: { said, to } })

  /** 认出了股票，能按它看的指标排前面，指数、行业那几个靠后。 */
  const own = (got, stock, words) => {
    if (!stock) return got.map(n => n.c)
    const hit = n => words.every(w => score(n, w) >= 50), at = n => (perStock(n.c) ? (hit(n) ? 0 : 2) : hit(n) && !n.c.series && !n.c.every ? 1 : 3)   // 说中了名字的榜单（招商银行 分红 → 每股分红）排在只是说明里沾边的前面
    return got.map((n, i) => [at(n), i, n.c]).sort((a, b) => a[0] - b[0] || a[1] - b[1]).map(x => x[2])
  }

  return {
    items, byId, setStocks,
    /** [{ name, items, tables }]：每一类的常用指标，和归在这一类的整张表（有数据的在前）。 */
    themes: [...new Set([...items.map(c => c.theme), ...[...themes.values()].flatMap(x => [...x])])].sort((a, b) => rankOf(a) - rankOf(b)).map(name => ({ name,
      items: items.filter(c => c.theme === name), tables: index.tables.filter(t => themes.get(t.id).has(name)).sort((a, b) => !!b.rows - !!a.rows || deep(a) - deep(b)) })),
    /** 这个词是一个行业：「银行 市净率」给的是行业整体一个数，旁边还要能去看每一只银行股。 */
    tradeOf: w => trades.get(w) ?? null,
    /** 一张表归在哪几类。 */
    themesOf: id => [...(themes.get(id) ?? [])],
    /**
     * { stock, stocks, words, items, fields, tables }；什么都没搜就是 null。whose：第一个指标说的是全部指数、全部行业里的哪一个。
     * 改了一个错字才找到的带 fixed: { from, to }；还是没找到的带 known（问话里认得的那几个词）、near（名字像的股票）、maybe（像的问法）。
     */
    find(q, limit = 60) {
      if (!(q = trim(q)).trim()) return null
      for (const [re, to] of SAID) q = q.replace(re, to)
      q = plainDate(q)
      const ask = low(half(q)), of = sector(ask), cut = (of?.rest ?? ask).replace(WIDE, ' '), rest = cut.replace(/的/g, ' ').trim()
      if (of || (rest && cut !== ask)) {
        const tries = [rest, rest.replace(NOISE, ' '), rest.replace(NOISE, ' ').replace(/股票|个股|a股/g, ' ')], share = of || /股票|个股|a股|公司/.test(ask), fits = c => c.all && (!share || perStock(c))
        if (of && !tries[2].trim()) return { ...batch(of, toward(ask)), ...timed(rest) }
        const alt = tries.map((x, i) => ({ ...look(x, limit), ...(i ? timed(rest) : {}) })).find(r => !vague(r) && r.items.some(fits)), first = alt?.items.find(fits)
        if (first && !alt.stock) return { ...alt, items: [first, ...alt.items.filter(c => c !== first)], wide: toward(ask), ...(of ? { sector: { said: of.said, to: of.to } } : {}) }
      }
      const any = r => r.items.length || r.fields.length || r.tables.length, plain = q.replace(NOISE, ' ')
      let got = look(q, limit)
      if (!got.stock && !got.items.length && trades.has(ask.trim())) return batch({ said: ask.trim(), to: trades.get(ask.trim()) })   // 只写了一个行业：「通信」
      const soft = plain.trim() && plain !== q ? look(plain, limit) : null
      if (any(got) && !vague(got) && !(!got.items.length && soft?.items.length && timed(q).time)) return got   // 「去年净利润」要的是净利润，不是业绩快报里「去年同期净利润」那一列
      if (soft?.items.length) return { ...soft, ...timed(q) }
      const bare = plain.replace(/股票|个股|a股|涨跌幅/gi, ' ')
      if (bare.trim() && bare !== plain) { const r = look(bare, limit); if (r.items.length && !r.stock) return { ...r, ...timed(q) } }   // 「连板股票」；去掉「股票」才对上一只股票的（新能源股票 → 宝新能源）不算
      if (soft && any(soft)) return { ...soft, ...timed(q) }   // 常用的数里没有，表和列里有
      // 「银行股息率」：没有行业整体的这个数，要的就是银行股各自的
      const trade = sector(`所有${low(half(plain)).trim()}`), alone = trade?.rest.replace(/^股(?=票)/, '').trim(), each = alone && known(alone) ? look(alone, limit) : null, first = each?.stock ? null : each?.items.find(c => c.all && perStock(c))
      if (first) return { ...each, items: [first, ...each.items.filter(c => c !== first)], wide: 0, sector: { said: trade.said, to: trade.to }, ...timed(q) }
      const fixed = mend(q)
      if (fixed?.sure) { const r = look(fixed.q, limit); if (any(r)) return { ...r, fixed } }
      return { ...got, known: [...new Set(got.words.flatMap(w => (known(w) ? [w] : part(w))))], near: got.words.filter(w => !known(w)).flatMap(near), maybe: fixed && any(look(fixed.q, limit)) ? fixed.q : null }
    },
    /** 换一只股票：代码、名字、拼音都行，返回最像的几只。 */
    stocks: q => { const w = low(tidy(q.trim())); return !w ? [] : [...new Set([...people.filter(s => low(s.code).startsWith(w) || s.low === w || s.py === w), ...people.filter(s => s.low.includes(w) || s.py.startsWith(w))])].slice(0, 8) },
  }
}

/** 名字里和搜索词对上的几段：[[起, 止], …]，画荧光笔用。拆不出连续一段的（10年国债 对 中国10年期国债收益率）分几段标。 */
export function spans(text, words) {
  const s = low(text), hit = new Array(s.length).fill(false)
  for (const w of words) {
    let at = s.indexOf(w)
    // 拆成尽量长的几段标：「国债收益率」在「美国国债实际收益率」里是「国债」和「收益率」，不是「国」「债」「收益率」
    if (at < 0 && w.length >= 3 && inOrder(s, w)) for (let i = 0, k = 0; i < w.length;) { let n = w.length - i, p = -1; while (n && (p = s.indexOf(w.slice(i, i + n), k)) < 0) n--; if (!n) break; hit.fill(true, p, p + n); i += n; k = p + n }
    for (; at >= 0; at = s.indexOf(w, at + w.length)) hit.fill(true, at, at + w.length)
  }
  const out = []
  hit.forEach((h, i) => { if (h) { if (out.at(-1)?.[1] === i) out.at(-1)[1]++; else out.push([i, i + 1]) } })
  return out
}
