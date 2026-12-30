// 搜索里的时间词：「去年净利润」「2020年」「最近一周」。能对上某一期的就给那一期；对不上的在答案上面写明，不许拿最近一期顶上又不说。
// 不碰页面，node 里也能跑（tests/site/finder.mjs）。
import { isReport, when, weekday, rhythm } from './figures.js'
import { R } from './roles.js'

/** 说时间的字。去掉它们才搜得到数，去掉了哪几个要带在结果里（finder.js 的 time）。 */
export const TIME = '(?:20\\d\\d年|去年|今年|前年)?\\d{1,2}月(?:\\d{1,2}[日号]|份)?(?!期|合约|交割)|20\\d\\d-\\d{1,2}-\\d{1,2}|20\\d\\d(?:0\\d|1[0-2])[0-3]\\d|20\\d\\d年?[qQ][1-4]|上一?个?季度|上一年|(?:最近|过去|近|这|前)(?:半|[一二两三四五六七八九十几]|\\d{1,3})(?:个)?(?:年|季度|月|周|星期|天|交易日)(?:以?来)?|(?:今年|年初)以?来|今年|去年|前年|本周|这周|上周|本月|这个月|上个?月|20\\d\\d年(?:度|全年)?|全年|今天|今日|昨天|昨日|前天|年报|半年报|中报|[一三]季报|第?[一二三四]季度|上半年|历史(?=最|新)|史上'
const YEAR = { 今年: 0, 去年: 1, 上一年: 1, 前年: 2 }, DAY = { 今天: 0, 今日: 0, 昨天: 1, 昨日: 1, 前天: 2 }, MONTH = { 本月: 0, 这个月: 0, 上月: 1, 上个月: 1 }
const PART = [[/一季|q1/i, '0331', 'Q1'], [/半年|中报|二季|q2/i, '0630', 'Q2'], [/三季|q3/i, '0930', 'Q3'], [/年报|全年|四季|q4/i, '1231', 'Q4']]
const before = (today, n) => { const d = new Date(Date.UTC(+today.slice(0, 4), today.slice(4, 6) - 1, +today.slice(6) - n)); return d.toISOString().slice(0, 10).replace(/-/g, '') }
export const today = (d = new Date()) => `${d.getFullYear()}${String(d.getMonth() + 1).padStart(2, '0')}${String(d.getDate()).padStart(2, '0')}`

const two = n => String(n).padStart(2, '0')

/** 时间词说的是哪年、哪个月、哪一天、哪个季度；说不成一个点的（最近一周）是 span。rel：上个月、本月，日线上当一段时间看。 */
function moment(words, now) {
  const at = { year: null, month: null, day: null, part: null, span: false, rel: false }, y0 = +now.slice(0, 4), m0 = +now.slice(4, 6)
  for (const w of words) {
    const md = /^(20\d\d年|去年|今年|前年)?(\d{1,2})月(?:(\d{1,2})[日号])?/.exec(w), ymd = /^(20\d\d)-?(\d{1,2})-?(\d{1,2})$/.exec(w), p = PART.find(x => x[0].test(w)), y = /^(20\d\d)/.exec(w)
    if (ymd) at.day = `${ymd[1]}${two(ymd[2])}${two(ymd[3])}`
    else if (md && +md[2] >= 1 && +md[2] <= 12) {
      const said = md[1] ? (md[1] in YEAR ? y0 - YEAR[md[1]] : +md[1].slice(0, 4)) : at.year   // 「2025年 12月」分开写的也认
      at.month = +md[2]; at.year = said ?? (at.month > m0 ? y0 - 1 : y0)   // 没说哪年的，说的是最近过去的那个
      if (md[3]) at.day = `${at.year}${two(md[2])}${two(md[3])}`
    } else if (/^上一?个?季度$/.test(w)) { const q = Math.ceil(m0 / 3) - 1; at.part = PART[(q + 3) % 4]; at.year = q ? y0 : y0 - 1 }
    else if (w in YEAR) at.year = y0 - YEAR[w]
    else if (w in MONTH) { const n = y0 * 12 + m0 - 1 - MONTH[w]; at.year = Math.floor(n / 12); at.month = n % 12 + 1; at.rel = true }
    else if (w in DAY) at.day = before(now, DAY[w])
    else if (y || p) { if (y) at.year = +y[1]; if (p) at.part = p }
    else at.span = true
  }
  return at
}

/**
 * words 是搜索时去掉的时间词，days 是手上有的各期（从早到晚），now 是今天（yyyymmdd）。
 * 返回 null（没说时间，或者给的正好就是）或 { word, want, at, span }：
 * at 是对上的那一期；want 是要的那一期、手上没有；span 是一段时间（最近一周、2025 年的股价），给的只是其中一天。
 */
export function asked(words, item, days, now = today()) {
  const last = days.at(-1), own = String(item.name).toLowerCase().replace(/[（()）]/g, '')
  words = (words ?? []).filter(w => !own.includes(w))   // 「近12个月市盈率」：名字里本来就有
  if (!words.length || !last) return null
  // 按月、按季的数，日期可能写成 202611、2026Q3，也可能写成期末那一天（20261130）
  const often = !isReport(item) && /^\d{8}$/.test(last) ? rhythm(days.map(d => [d])) : '', far = often === '月' || often === '季' ? { far: true } : null
  const word = words.join(''), report = isReport(item), parts = report || often === '季' || /Q\d$/.test(last), monthly = often === '月' || /^\d{6}$/.test(last)
  const { year, month, day, part, span, rel } = moment(words, now), hit = ask => { const want = far && ask.length === 6 ? days.find(d => d.startsWith(ask)) ?? ask : ask; return want === last ? null : days.includes(want) ? { word, at: want, ...far } : { word, want, ...far } }
  if (day) return days[0] < day && day < last && !days.includes(day) && !report ? { word, want: day, shut: true } : hit(day)   // 周末、放假：前后都有，就这天没有
  if (span || rel && !monthly || part && !parts) return { word, span: true, ...far }
  if (month) {
    const ym = `${year}${two(month)}`
    return monthly ? hit(ym) : days.some(d => d.startsWith(ym)) ? { word, span: true } : { word, want: ym }
  }
  if (!parts) return year < +last.slice(0, 4) ? { word, want: String(year) } : { word, span: true }
  if (!part && year === +last.slice(0, 4)) return null   // 今年到目前为止的，就是最近一期
  const tail = (part ?? PART[3])[report || far ? 1 : 2]
  return hit(year ? `${year}${tail}` : days.filter(d => d.endsWith(tail)).at(-1) ?? '')
}

const CN = ['一', '二', '三', '四', '五', '六', '七', '八', '九', '十', '十一', '十二']
/** 手上只有最近公布的一期（CPI、M2）：period 是那一期（十一月），day 是哪天公布的。说的时间不是它就写一句。 */
export function askedOnce(words, item, period, day, now = today()) {
  const m = CN.indexOf(String(period).replace(/月.*$/, '')) + 1, own = String(item.name).toLowerCase()
  words = (words ?? []).filter(w => !own.includes(w))
  if (!words.length || !m) return null
  const t = moment(words, now), year = +day.slice(0, 4) - (m > +day.slice(4, 6) ? 1 : 0)
  if (!t.span && !t.day && !t.part && t.year === year && (!t.month || t.month === m)) return null
  return `下面是 ${year} 年${CN[m - 1]}月的，不是「${words.join('')}」的。`
}

/** 「二季度净利润」：财报是从年初累计的，中报不是二季度单季。 */
export const notAlone = (words, item) => {
  const sums = R.summed.includes(item.table) && !R.still.includes(`${item.table}.${item.field}`)   // 总资产这类是那一天的数，不累计
  const w = sums ? (words ?? []).find(x => /[二三四]季度|上一?个?季度|q[2-4]/i.test(x)) : null
  return w ? `财报的数从年初累计：中报是一到六月，三季报是一到九月，年报是全年，不是「${w}」单季的。` : null
}

/** 2026-12-17 的、三季报的：数字后面空一格。 */
export const ofDay = s => `${s}${/[\w)]$/.test(s) ? ' ' : ''}的`
/** 对不上的时候说的那一句。big：上面有大字、下面有每一期的数；first：库里这张表最早到哪天；own：first 是不是这个数自己的（一张表里放着好多个指标的，不是）。 */
export function askedSay(a, item, last, { big = false, first = null, own = true } = {}) {
  const shown = when(item, last), daily = /^\d{8}$/.test(last) && !isReport(item) && !a.far, here = big ? '大字' : '下面'
  if (a.span) return `${here}是 ${ofDay(`${shown}${daily ? ' 一天' : ''}`)}，没有按「${a.word}」合起来算${big ? `，每${daily ? '天' : '期'}的数在下面${first && own ? `（库里从 ${when(item, first)}${daily ? ' ' : ''}起）` : ''}` : ''}。`
  if (a.shut) return `${when(item, a.want)}${weekday(a.want) ? `（${weekday(a.want)}）` : ''}没有这个数，${here}是 ${ofDay(shown)}。`
  if (a.want > last) return `库里最近到 ${shown}，下面是这${daily ? '天' : '期'}的，不是「${a.word}」的。`
  if (/^周[六日]$/.test(weekday(a.want))) return `${when(item, a.want)} 是${weekday(a.want)}，股市不开。${here}是 ${ofDay(shown)}。`
  const it = a.want.length === 4 ? `${a.want} 年` : a.want ? when(item, a.want) : `「${a.word}」`
  if (!a.want || first && first.slice(0, a.want.length) <= a.want) return `${here}是 ${ofDay(shown)}，不是${a.want ? ` ${ofDay(it)}` : `${it}的`}。${a.want ? own ? `${ofDay(it)}点进去改日期取。` : `库里有没有，点进去看。` : ''}`
  return `库里没有 ${ofDay(it)}${first && own ? `（最早到 ${when(item, first)}）` : ''}，下面是最近的，${shown}。`
}
