// 几页共用的几样东西：常用指标、搜索、走势从哪读、现在看的是哪只股票。
import { createFinder, perStock, tidy } from './finder.js'
import { createSeries } from './series.js'
import { createMarket } from './market.js'

const KEY = 'eaqs-stock', FAV = 'eaqs-fav', NAMES = 'eaqs-names', LIST = 'eaqs-list', MOST = 12
const kept0 = key => { try { return JSON.parse(localStorage.getItem(key)) } catch { return null } }   // 没开存储，或者存的不是这种写法：当没有

export async function createState(db, index) {
  // 旧的站点数据里没有 finder.json：常用指标是空的，首页改放全部数据表
  let lost = null
  const items = await db.json('_site/finder.json').then(x => x.items, err => { lost = err; return [] })
  const finder = createFinder(index, items)
  const label = new Map(items.filter(c => c.code && c.object).map(c => [c.code, c.object]))   // 股票名单读来之前，默认的几个先叫得出名字
  const home = items.find(perStock)?.code ?? null   // 默认看的那只：清单里第一个个股指标的对象
  let me = home
  try {
    const [code, name] = JSON.parse(localStorage.getItem(KEY)) ?? []
    if (home && /^\d{6}\.[A-Z]{2}$/.test(code)) { me = code; if (name) label.set(code, String(name)) }
  } catch { /* 没开存储，或者存的不是这种写法：从默认的那只开始 */ }
  let loading = null, favs = [], kept = true, list = []
  favs = kept0(FAV) ?? []
  for (const [code, name] of Object.entries(kept0(NAMES) ?? {})) if (!label.has(code)) label.set(code, String(name))   // 收藏的那几只叫什么：刷新以后名单还没读来，也写得出名字

  try { list = (JSON.parse(localStorage.getItem(LIST)) ?? []).filter(isStock) } catch { /* 没开存储：名单只管这一次 */ }

  const state = {
    db, index, finder, items, series: createSeries(db),
    /** 我的名单：自己贴进来的一串股票代码，存在这台电脑的浏览器里。 */
    get list() { return list },
    setList(codes) { list = [...codes]; try { localStorage.setItem(LIST, JSON.stringify(list)) } catch { /* 存不了就只管这一次 */ } },
    /** 现在看的这只是不是人自己选的（不是打开网站默认的那只）。 */
    get chosen() { return me !== home },
    /** 常用指标没读到的原因；读到了是 null。 */
    lost,
    get me() { return me },
    /** 在市股票名单（约 270 KB）：搜索框、换股票的框一有焦点就读。 */
    people() {
      loading ??= db.json('_site/words.json').then(w => { finder.setStocks(w.stocks, w.sw); for (const [code, name] of w.stocks) label.set(code, tidy(name)); return true }, () => { loading = null; return false })
      return loading
    },
    nameOf: code => label.get(code) ?? code,
    /** 这个指标现在看谁。右上角写的是哪只，就一律是哪只：没有这个数就写没有，不拿别家的顶上。 */
    codeFor: c => (perStock(c) ? me : c.code),
    /** 指标下面写的对象：股票写名字，别的写清单里的说法（沪深300、螺纹钢）；看全国、全市场的不写。 */
    who(c, code) {
      const s = perStock(c) ? label.get(code) ?? code : c.object
      return !s || WHOLE.has(s) || c.name.includes(s) ? '' : s
    },
    /** 常看的数，存在这台电脑的浏览器里：[{ c: 指标, code }]。清单里已经没有的不列。 */
    get favs() { return favs.map(k => { const [key, code] = String(k).split('|'), c = items.find(x => `${x.table}.${x.field}` === key && (x.stock || x.code === (code ?? ''))); return c ? { c, code: code ?? '' } : null }).filter(Boolean) },
    isFav: (c, code) => favs.includes(`${c.table}.${c.field}|${code}`),
    /** 收藏存住了没有：浏览器不让网页存东西时，刷新就没了，要告诉人。 */
    get kept() { return kept },
    /** 加进去或拿出来，返回现在在不在；满了返回 null。 */
    toggleFav(c, code) {
      favs = kept0(FAV) ?? favs   // 别的标签页可能刚加过一个，先读回来再改，不把它盖掉
      const k = `${c.table}.${c.field}|${code}`, on = favs.includes(k)
      if (!on && favs.length >= MOST) return null
      favs = on ? favs.filter(x => x !== k) : [...favs, k]
      try { localStorage.setItem(FAV, JSON.stringify(favs)); localStorage.setItem(NAMES, JSON.stringify(Object.fromEntries(favs.map(x => x.split('|')[1]).filter(x => label.has(x)).map(x => [x, label.get(x)])))); kept = true } catch { kept = false }
      return !on
    },
    /** 换一只股票。quiet：正要换页，这一页不用跟着重画。 */
    choose(code, quiet = false) {
      if (!code || code === me) return false
      me = code
      try { localStorage.setItem(KEY, JSON.stringify([code, label.get(code) ?? ''])) } catch { /* 存不了就只管这一次 */ }
      if (!quiet) document.dispatchEvent(new CustomEvent('stockchange'))
      return true
    },
    /** 别的对象也叫得出名字：从「全部指数」点进来的那一个。 */
    call(code, name) { if (name) label.set(code, name) },
  }
  state.market = createMarket(state)
  return state
}
const WHOLE = new Set(['中国', '美国', '香港', '银行间', '全市场', 'IF 主力', 'GC001'])

// ---------------------------------------------------------------- 地址

const enc = encodeURIComponent
/** 一个指标的地址：有走势的进指标页，榜单、名单进那张表并按这一列排。 */
export const itemHref = (c, code) => (c.series || (!c.has && !c.t?.rows) ? `#/i/${enc(`${c.table}.${c.field}`)}${code ? `/${enc(code)}` : ''}` : tableHref(c.table, c.field))
/** 「全部股票」「我的名单」「全部指数」的地址。more：d 哪一天、w 再加哪几个数、in 哪个行业、by 按行业、s 按哪列排、b 只看哪一档。 */
export function manyHref(c, scope = 'all', more = {}) {
  const p = Object.entries(more).filter(x => x[1] !== '' && x[1] !== null && x[1] !== undefined).map(([k, v]) => `${k}=${enc(v).replace(/%2C/g, ',')}`).join('&')
  return `#/i/${enc(`${c.table}.${c.field}`)}/${scope}${p ? `?${p}` : ''}`
}
/** 一张表的地址。more：k 只看这个代码、d 看哪一天、q 在表里找什么、n 点开第几行。 */
export function tableHref(id, field, more = {}) {
  const p = Object.entries({ f: field, ...more }).filter(x => x[1]).map(([k, v]) => `${k}=${enc(v)}`).join('&')
  return `#/t/${enc(id)}${p ? `?${p}` : ''}`
}
/** 是不是一只股票的代码（场内基金、指数的代码也是六位，开头不一样）。 */
export const isStock = code => /^((60|68)\d{4}\.SH|(00|30)\d{4}\.SZ|\d{6}\.BJ)$/.test(code ?? '')
export const themeHref = name => `#/c/${enc(name)}`
