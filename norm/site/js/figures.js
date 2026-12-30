// 数怎么写给人看：换成万、亿，留几位小数，和上一次比是高了还是低了，报告期写成「三季报」。
// 不碰页面（node 里也能用）。库里的数不改，代码取回来的还是原来的单位；页面上换了单位的地方都写着换成了什么。

import { R } from './roles.js'

const nf = new Map()
/** 千分位、固定小数位。格式器建一次反复用（新建一个要 0.1 毫秒，首页有几百个数）。 */
export function fixed(v, a, b = a) {
  const k = `${a}|${b}`
  if (!nf.has(k)) nf.set(k, new Intl.NumberFormat('en-US', { minimumFractionDigits: a, maximumFractionDigits: b }))
  return nf.get(k).format(v).replace(/^-(?=[0.,]+$)/, '')   // -0.00 写成 0.00
}
const digits = v => (String(v).split('.')[1] ?? '').replace(/e.*$/, '').length
/** 这几个数里小数最多的有几位，收在 lo～hi 之间。 */
const places = (list, lo, hi) => Math.min(hi, Math.max(lo, ...list.map(digits)))

const FOLD = { 千: 1e3, 万: 1e4, 百万: 1e6, 亿: 1e8 }
/** 能换成万、亿的单位拆成 [倍数, 本位]：千元 → [1000, 元]，手(100股) → [1, 手]。不能换的返回 null。 */
export function parts(unit) {
  const m = /^(百万|千|万|亿)?(元|美元|港元|股|份|手|吨|张)(\(.*\))?$/.exec(unit ?? '')
  return m ? [m[1] ? FOLD[m[1]] : 1, m[2]] : null
}
/** 不是单位、是在说单位怎么了的几种写法：不跟在数字后面，在说明里讲。 */
const SILENT = new Set(['—', '', '无量纲', '随行单位', '随品种报价单位', '未注明', '名次', '序号', undefined, null])
const EXACT = new Set(['户', '家', '次', '只', '个', '条', '人', '天', '笔'])

const PRICE = /价(（.*）)?$/   // 收盘价、复权开盘价、均价；「总价」不在库里

/**
 * 一串数用同一个单位和小数位。item：{ unit, theme, field }；ref 是最近的那个数，list 是要一起显示的几个数（定小数位用）。
 * 返回 { f: 数 → 字, u: 跟在后面的单位, k: 乘了多少 }。
 */
export function scale(item, ref, list = [ref]) {
  const { unit } = item, a = Math.abs(ref ?? 0), p = unit === '元' && PRICE.test(item.name ?? '') ? null : parts(unit)   // 价格不换成万元：复权价 13,468.55 元写成 1.35 万元就看不出涨跌了
  if (!p && unit === '元') { const n = places(list, 2, 4); return { f: v => fixed(v, n), u: '元', k: 1 } }
  if (p) {
    const total = a * p[0]
    // 十万亿以上才写万亿：两融余额写 22,300.75 亿元，每天差几亿看得出来，也和库里的写法一样
    const [w, k] = total >= 1e13 ? ['万亿', 1e12] : total >= 1e8 ? ['亿', 1e8] : total >= 1e4 ? ['万', 1e4] : ['', 1]
    const u = w + p[1], by = p[0] / k
    if (!w) { const n = p[1] === '元' ? (item.whole ? 2 : places(list, 2, 4)) : places(list, 0, 2); return { f: v => fixed(v * by, n), u, k: by } }
    return { f: v => fixed(v * by, 2), u, k: by }
  }
  if (unit === '小数比例') { const n = places(list.map(v => +(v * 100).toPrecision(12)), 2, 4); return { f: v => fixed(v * 100, n), u: '%', k: 100 } }
  if (unit === '年') return { f: String, u: '年', k: 1 }   // 1980 年不写成 1,980
  if (EXACT.has(unit)) return { f: v => fixed(v, 0, 2), u: unit, k: 1 }
  if (SILENT.has(unit)) return { f: v => fixed(v, 0, 4), u: '', k: 1 }
  // 利率差万分之几就有意思，照来源的位数写；别的百分数两位。复权因子、净值四舍五入到两位就看不出变化了
  const n = (unit === '%' && item.theme === '利率和债券') || unit === '元/份' || /adj_?factor/i.test(item.field ?? '') ? places(list, 2, 4) : 2
  return { f: v => fixed(v, n), u: unit, k: 1, n }
}

/** 照来源公布的位数写（CPI 0.6% 不写成 0.60%）；换过单位的照旧。 */
export const asGiven = (k, v) => (k.k === 1 ? fixed(v, 0, 4) : k.f(v))

/** 本身就有正负的数（涨跌幅、净流入、同比）：正数前面写 +，按正负上色。 */
export const signed = item => /涨跌幅|净流入|净买入|同比|增速|增幅/.test(item.name ?? '')
export const isReport = item => item.t?.kind === 'report'
/** 市盈率、市净率不会正好是 0：来源写 0 的意思是没有（每日股票资料快照里，亏损的写 0），取中位数时不算它。f 是表里的一列。 */
export const zeroed = f => f?.unit === '倍' && /市[盈净销]率/.test(f.name ?? '')
export const tone = n => (n > 0 ? 'up' : n < 0 ? 'down' : 'flat')
/** 带正号的写法。 */
export const written = (item, k, v) => (signed(item) && v > 0 ? '+' : '') + k.f(v)

const QUARTER = { '0331': '一季报', '0630': '中报', '0930': '三季报', 1231: '年报' }
/** 日期写全：2026-12-17、2026 年三季报、2026 年三季度、2026-12。 */
export function when(item, t) {
  const s = String(t ?? '')
  let m
  if (isReport(item) && QUARTER[s.slice(4)]) return `${s.slice(0, 4)} 年${QUARTER[s.slice(4)]}`
  if ((m = /^(\d{4})Q([1-4])$/.exec(s))) return `${m[1]} 年${'一二三四'[m[2] - 1]}季度`
  if (/^\d{8}$/.test(s)) return `${s.slice(0, 4)}-${s.slice(4, 6)}-${s.slice(6)}`
  if (/^\d{6}$/.test(s)) return `${s.slice(0, 4)}-${s.slice(4)}`
  return s
}
/** 日期写短：12-17、三季报、三季度。 */
export const brief = (item, t) => { const s = when(item, t); return /^\d{4}-\d{2}-\d{2}$/.test(s) ? s.slice(5) : s.replace(/^\d{4} 年/, '') }
const WEEK = '日一二三四五六'
export const weekday = t => (/^\d{8}$/.test(t) ? `周${WEEK[new Date(Date.UTC(+t.slice(0, 4), t.slice(4, 6) - 1, +t.slice(6))).getUTCDay()]}` : '')

/**
 * 价格、点位、净值、市值、估值倍数说「涨、跌」；成交额、余额、份额、利润、户数这些说「多、少」（「成交额跌 15%」贴进材料会被当成股价跌）。
 * 从单位和名字认，不逐个写名单：点、倍、元/份、元/克、元/吨是价格，元/股不是（每股收益、每股净资产）；只写「元」的看名字。
 */
export const moves = item => (/^(点|倍)$|^元\/(?!股)/.test(item.unit ?? '') || /价|点位|市值|成本|人民币$/.test(item.name ?? '') ? ['涨', '跌'] : ['多', '少'])

/** 差得很小时多写几位：差 0.004 不写成「低 0.00」。 */
const least = (x, n) => { while (x && n < 8 && !Number(fixed(x, n).replace(/,/g, ''))) n++; return fixed(x, n) }
/** v 和 p 比。返回 { dir: 1 | 0 | -1, word: 涨跌高低多少, by: 差多少（带单位） }。百分数比差几个百分点；有正负的钱比多少；其余比百分比。 */
export function diff(item, v, p, k) {
  const dir = Math.sign(v - p), gap = Math.abs(v - p)
  if (!dir) return { dir, word: '一样', by: '' }
  if (k.u === '%') return { dir, word: dir > 0 ? '高' : '低', by: `${least(gap * k.k, k.n ?? 2)} 个百分点` }
  if (p <= 0 || v <= 0) { const g = scale(item, gap); return { dir, word: dir > 0 ? '多' : '少', by: `${g.f(gap)} ${g.u}`.trim(), loss: true } }
  return { dir, word: moves(item)[dir > 0 ? 0 : 1], by: `${least(Math.abs(v / p - 1) * 100, 2)}%` }
}
/** 看全部的时候，那一个数是怎么来的：'中位数'、'合计'，没有的是空的。 */
export const sumUp = c => (c.every && c.series ? { mid: '中位数', updown: '中位数', sum: '合计' }[c.all?.middle] ?? '' : '')
/** 说的是一种数、又没说看谁：序列是全部的中位数或合计，和去年比、同比这些单独一家的做法都不用。 */
export const asWhole = c => ({ ...c, whole: true, yoy: null })
/** 最大的那个怎么叫：涨跌幅、比率说最高，钱和股数说最多。 */
export const most = c => (c.unit === '%' || c.unit === '倍' ? '最高' : '最多')
/** 一句话：比前一天跌 0.13%。 */
export const say = (d, than) => (d.dir ? `比${than}${d.word} ${d.by}` : `和${than}一样`)
/** 一句话说清和上一次比：有亏损的直接写那时候是多少（-239 亿比 -280 亿「多 40 亿」容易读反），库里没有那个数的只说是亏的；和两期直接相除对不上的，跟一句为什么。 */
export const against = (item, k, w) => (!w.loss ? `${say(w, w.than)}${w.why ? `（${w.why}）` : ''}` : w.was === undefined ? `${w.than}是亏的` : `${w.than}是 ${written(item, k, w.was)} ${k.u}`)
/** 表格里的短写：+0.13%、−0.0021、+3.20 亿元；去年亏、又没有那个数的写「去年亏」。 */
export const short = d => (d.loss && !d.by ? '去年亏' : d.dir ? `${d.dir > 0 ? '+' : '−'}${d.by.replace(' 个百分点', '')}` : '0')

/** 小份里同比那一格写着它：去年同期是亏的，百分比没有意义（eaqs_db/finder.py 的 LOST）。 */
export const LOST = '亏'
/** 本身就说涨跌的数涂什么颜色：去年同期是亏的那种增速没有意义，不涂。row 是 [日期, 数, 去年亏不亏]。 */
export const paint = (item, row) => (signed(item) && row[2] !== LOST ? tone(row[1]) : '')
/**
 * 来源公布的同比，和库里两期直接相除差得多不多：先留出四舍五入的余地（每股收益 0.03 比 0.02，本身就能差几十个百分点），
 * 剩下的差超过 1 个百分点、也超过同比本身的 2%，才算对不上。
 */
function apart(v, p, rate) {
  const half = x => 0.5 * 10 ** -Math.max(2, digits(x)), low = ((v - half(v)) / (p + half(p)) - 1) * 100, high = p > half(p) ? ((v + half(v)) / (p - half(p)) - 1) * 100 : Infinity
  return Math.max(low - rate, rate - high) > Math.max(1, Math.abs(rate) * .02)
}

const at0 = t => { const m = /^(\d{4})(\d\d)(\d\d)?$/.exec(t), q = /^(\d{4})Q([1-4])$/.exec(t); return m ? Date.UTC(+m[1], m[2] - 1, +(m[3] ?? 1)) : q ? Date.UTC(+q[1], q[2] * 3 - 1, 1) : NaN }
const month = t => { const d = new Date(at0(t)); return d.getUTCFullYear() * 12 + d.getUTCMonth() }
const STEP = { 月: 1, 季: 3, 年: 12 }, PREV = { 日: '前一天', 周: '上一周', 月: '上个月', 季: '上一季', 年: '上一年' }, SPAN = { 日: '天', 周: '周', 月: '个月', 季: '个季度', 年: '年' }
/**
 * 哪几期和前一期之间空了一大段：返回这几期的序号。比前后几期平常隔的多出一倍半、又超过两个星期才算（春节、国庆最长隔 11 天）。
 * 和旁边的比，不和整条比：有的早年一月一次、后来一天一次，早年那段不是缺。日期认不出来的不判。
 */
export function holes(days) {
  const t = days.map(d => at0(String(d))), g = t.map((x, i) => (i ? (x - t[i - 1]) / 864e5 : 0)), out = []
  for (let i = 1; i < g.length; i++) {
    if (!(g[i] > 14)) continue
    const near = [...g.slice(Math.max(1, i - 4), i), ...g.slice(i + 1, i + 5)].filter(Number.isFinite).sort((a, b) => a - b)
    if (near.length > 1 && g[i] > 2.5 * near[near.length >> 1]) out.push(i)
  }
  return out
}
/** 日期 → 毫秒，画横轴用；认不出来的是 NaN。 */
export const timeOf = t => at0(String(t))
/** 每一期的数怎么叫。 */
export const EVERY = { 日: '每天的数', 周: '每周的数', 月: '每月的数', 季: '每季的数', 年: '每年的数' }
/** 这个数自己多久一期：看最近几期隔多久，取中间那个。不看表：宏观的数日、周、月、季都放在一张表里。看不出来的是空的。 */
export function rhythm(series) {
  const d = series.slice(-9).map(x => at0(String(x[0]))), g = d.slice(1).map((x, i) => (x - d[i]) / 864e5).filter(Number.isFinite).sort((a, b) => a - b), mid = g[g.length >> 1]
  return mid < 5 ? '日' : mid < 12 ? '周' : mid > 24 && mid < 45 ? '月' : mid > 75 && mid < 110 ? '季' : mid > 330 && mid < 400 ? '年' : ''
}
/** 第 i 期的上一次怎么叫：前一天、上个月、上一季。中间缺了一期的（美国失业率没有 2025 年 10 月）叫「上一期」。 */
function prior(series, i) {
  const often = rhythm(series.slice(0, i + 1)), [a, b] = [series[i - 1][0], series[i][0]]
  if ((often === '日' || !often) && holes(series.slice(Math.max(0, i - 8), i + 1).map(x => x[0])).at(-1) === Math.min(i, 8)) return '上一次有数时'   // 停牌几个月、来源缺一大段：不能说「前一天」
  return (STEP[often] ? month(b) - month(a) === STEP[often] : often === '周' ? at0(b) - at0(a) < 12 * 864e5 : often) ? PREV[often] : '上一期'
}

/**
 * 第 i 期和它的上一次比：财报是累计数，和去年同一期比；别的和前一期比。没得比返回 null。
 * 财报的同比优先用来源公布的（序列里第三个数，finder.py 配好的）：公司后来改过去年的数，拿库里去年那一行去除会和官方的对不上。没有公布的才自己算，写明比的是当时公布的数。
 * 去年那一格是空的时候：来源的同比是（今年 − 去年）÷ |去年|，今年是赚的，不到 100% 就说明去年也是赚的；超过 100% 时去年可能赚得少，也可能是亏的，
 * 小份里认出是亏的写着 LOST，认不出的不写百分比。营业收入没有亏不亏，照写。
 */
export function versus(item, series, i = series.length - 1, k = scale(item, series[i]?.[1])) {
  if (i < 0 || item.whole && isReport(item)) return null   // 全部公司的中位数、合计：两年之间公司换了一批，不拿来和去年比
  const [t, v] = series[i]
  if (isReport(item)) {
    const old = series.find(x => x[0] === `${t.slice(0, 4) - 1}${t.slice(4)}`), rate = series[i][2]
    if (!old && rate === LOST) return { dir: 1, word: '', by: '', loss: true, than: '去年同期' }
    if (!old && rate > 100 && item.yoy !== R.yoy_plain) return null
    if (Number.isFinite(rate) && v > 0 && !(old && old[1] <= 0)) {
      const why = old && apart(v, old[1], rate) ? `和两期直接相除对不上，多半是${/^每股/.test(item.name ?? '') ? '送过股，或者' : ''}公司后来改过去年的数` : ''
      return { dir: Math.sign(rate), word: rate ? moves(item)[rate > 0 ? 0 : 1] : '一样', by: rate ? `${fixed(Math.abs(rate), 2)}%` : '', than: '去年同期', at: old?.[0], was: old?.[1], why }
    }
    return old ? { ...diff(item, v, old[1], k), than: '去年同期公布的', at: old[0], was: old[1] } : null
  }
  if (!i) return null
  const [at, was] = series[i - 1]
  return { ...diff(item, v, was, k), than: prior(series, i), at, was }
}

/** 连着几天的说法：股价「连着跌了 4 天」，利率「连着降了 3 天」，成交额「连着 4 天变少」；按月的写「3 个月」，中间缺过一期的写「3 次」。run 是 streak 的结果。
    数到这一段的开头还没断，说「至少」：再往前的日子这里没有，不知道。 */
export function lasting(item, k, { n, dir }, series = null) {
  const often = series ? rhythm(series) : '日', long = `${n} ${STEP[often] && month(series.at(-1)[0]) - month(series.at(-1 - n)[0]) !== n * STEP[often] ? '次' : SPAN[often] ?? '次'}`
  const least = series && n >= series.length - 1 ? '至少' : ''
  return k.u === '%' ? `连着${dir > 0 ? '升' : '降'}了${least} ${long}` : moves(item)[0] === '涨' ? `连着${dir > 0 ? '涨' : '跌'}了${least} ${long}` : `连着${least} ${long}变${dir > 0 ? '多' : '少'}`
}

/** 连着涨或跌了几次（最近一次往回数）。 */
export function streak(series) {
  let n = 0, dir = 0
  const gap = new Set(holes(series.map(x => x[0])))
  for (let i = series.length - 1; i > 0 && !gap.has(i); i--) {   // 数到空档就停：中间那段涨跌不知道
    const s = Math.sign(series[i][1] - series[i - 1][1])
    if (!s || (dir && s !== dir)) break
    dir = s; n++
  }
  return { n, dir }
}
