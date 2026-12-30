// 几页共用的几样东西：常用指标、搜索、走势从哪读、一个数的地址。
// 不记「现在看的是哪只股票」：点进来就是全部股票，单独一只只在人自己搜名字、点那一行时才有，写在地址里（用户 2026-12-23 定）。
import { createFinder, tidy } from './finder.js'
import { createSeries } from './series.js'
import { createMarket } from './market.js'
import { setRoles } from './roles.js'
import { DEMO } from './model.js'

const FAV = 'eaqs-fav', NAMES = 'eaqs-names', LIST = 'eaqs-list', MOST = 12
const kept0 = key => { try { return JSON.parse(localStorage.getItem(key)) } catch { return null } }   // 没开存储，或者存的不是这种写法：当没有

export async function createState(db, index) {
  DEMO.on = !!index.summary.demo
  setRoles(index.roles)   // 看板里几个固定位置用哪张表哪一列：先放好，后面都到 roles.js 取
  // 旧的站点数据里没有 finder.json：常用指标是空的，首页改放全部数据表
  let lost = null
  const items = await db.json('_site/finder.json').then(x => x.items, err => { lost = err; return [] })
  const finder = createFinder(index, items)
  const label = new Map([...items.flatMap(c => (c.all?.list ?? []).map(x => [x[0], x[1]])), ...items.filter(c => c.code && c.object && !/^\d/.test(c.object)).map(c => [c.code, c.object])])   // 几十个指数、行业的名字清单里就有；股票的等名单读来
  let loading = null, favs = [], kept = true, list = []
  favs = kept0(FAV) ?? []
  for (const [code, name] of Object.entries(kept0(NAMES) ?? {})) if (!label.has(code)) label.set(code, String(name))   // 收藏的那几只叫什么：刷新以后名单还没读来，也写得出名字

  try { list = (JSON.parse(localStorage.getItem(LIST)) ?? []).filter(isStock) } catch { /* 没开存储：名单只管这一次 */ }

  const state = {
    db, index, finder, items, series: createSeries(db),
    /** 我的名单：自己贴进来的一串股票代码，存在这台电脑的浏览器里。 */
    get list() { return list },
    setList(codes) { list = [...codes]; try { localStorage.setItem(LIST, JSON.stringify(list)) } catch { /* 存不了就只管这一次 */ } },
    /** 常用指标没读到的原因；读到了是 null。 */
    lost,
    /** 在市股票名单（约 270 KB）：搜索框一有焦点就读。 */
    people() {
      loading ??= db.json('_site/words.json').then(w => { finder.setStocks(w.stocks, w.sw); for (const [code, name] of w.stocks) label.set(code, tidy(name)); return true }, () => { loading = null; return false })
      return loading
    },
    nameOf: code => label.get(code) ?? code,
    /** 指标下面写的对象：单独一只写它的名字，别的写清单里的说法（上证指数、螺纹钢）；看全部的、看全国的不写。 */
    who(c, code) {
      const s = c.every ? (code ? label.get(code) ?? code : '') : c.object
      return !s || WHOLE.has(s) || c.name.includes(s) ? '' : s
    },
    /** 常看的数，存在这台电脑的浏览器里：[{ c: 指标, code }]。清单里已经没有的不列。 */
    get favs() { return favs.map(k => { const [key, code = ''] = String(k).split('|'), c = itemOf(state, key, code); return c && (c.every || c.other || c.code === code) ? { c, code } : null }).filter(Boolean) },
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
    /** 别的对象也叫得出名字：从「全部指数」点进来的那一个。 */
    call(code, name) { if (name) label.set(code, name) },
  }
  state.market = createMarket(state)
  return state
}
const WHOLE = new Set(['中国', '美国', '香港', '银行间', '全市场', 'IF 主力', 'GC001'])

/** 放在一张全部的表里时，这一列叫什么、单位是什么：「沪深300」要叫「收盘点位」。 */
export const titled = c => (c.all?.measure ? { ...c, name: c.all.measure, unit: c.all.unit ?? c.unit } : c)
export const keyOf = c => `${c.table}.${c.field}`
/**
 * 地址里的「表.字段」和代码 → 指标。没写代码：说的是一种数（市盈率）就是全部的那一条，否则是清单里头一个（上证指数）。
 * 写了代码：股票的那一条不变，看谁由代码说；别的（全部指数里点进来的那一个）照这一列现做一个，走势现读。
 */
export function itemOf(state, key, code) {
  const same = state.items.filter(c => keyOf(c) === key), kind = same.find(c => c.every)
  if (!code || kind?.stock) return kind ?? same[0] ?? null
  const own = same.find(c => !c.every && c.code === code), kin = own ? null : kind ?? same.find(c => c.all)
  // 借来的那一条说的是它自己（「每克黄金的收盘价」「美国 500 家大公司」）：换成白银、日经225 就不是这么回事了，说明不跟过来。这一列对谁都一样的说明（kind）照用。
  return own ?? (kin ? { ...titled(kin), every: false, code, object: state.nameOf(code), series: null, top: null, other: true, alias: [], ...(kin === kind ? {} : { plain: '' }) } : null)
}

// ---------------------------------------------------------------- 地址

const enc = encodeURIComponent
/** 一个指标的地址：说的是一种数的进全部的那一页（写了代码才进单独那一个），有走势的进指标页，榜单、名单进那张表并按这一列排。 */
export const itemHref = (c, code = c.code) => (c.every && !code && c.all ? manyHref(c) : c.every && code || c.other || c.series && !c.every || (!c.has && !c.t?.rows) ? `#/i/${enc(keyOf(c))}${code ? `/${enc(code)}` : ''}` : tableHref(c.table, c.field))
/** 「全部股票」「我的名单」「全部指数」的地址。more：d 哪一天、w 再加哪几个数、in 哪个行业、by 按行业、s 按哪列排、b 只看哪一档。 */
export function manyHref(c, scope = 'all', more = {}) {
  const p = Object.entries(more).filter(x => x[1] !== '' && x[1] !== null && x[1] !== undefined).map(([k, v]) => `${k}=${enc(v).replace(/%2C/g, ',')}`).join('&')
  return `#/i/${enc(`${c.table}.${c.field}`)}/${scope}${p ? `?${p}` : ''}`
}
/** 一张表的地址。more：k 只看这个代码、d 看哪一天、q 在表里找什么、n 点开第几行、v=k 走势直接画成 K 线。 */
export function tableHref(id, field, more = {}) {
  const p = Object.entries({ f: field, ...more }).filter(x => x[1]).map(([k, v]) => `${k}=${enc(v)}`).join('&')
  return `#/t/${enc(id)}${p ? `?${p}` : ''}`
}
/** 是不是一只股票的代码（场内基金、指数的代码也是六位，开头不一样）。 */
export const isStock = code => /^((60|68)\d{4}\.SH|(00|30)\d{4}\.SZ|\d{6}\.BJ)$/.test(code ?? '')
export const themeHref = name => `#/c/${enc(name)}`
