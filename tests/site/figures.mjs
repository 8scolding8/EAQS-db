// tests/site/test_figures.py 调用：在 Node 里跑「数怎么写」（site/js/figures.js）和「走势从哪读」（site/js/series.js），结果打成一行 JSON。
// 用法：node figures.mjs <数据根目录>。直接读本机文件，不起服务。
import { readFile } from 'node:fs/promises'
import { pathToFileURL, fileURLToPath } from 'node:url'
import { Database } from '../../site/js/eaqs-data.js'
import { createFinder } from '../../site/js/finder.js'
import { createSeries, pick } from '../../site/js/series.js'
import * as fig from '../../site/js/figures.js'

const fetch = async (url, { headers = {} } = {}) => {
  let body
  try { body = await readFile(fileURLToPath(url)) } catch { return new Response(null, { status: 404 }) }
  const m = /bytes=(\d+)-(\d+)/.exec(headers.Range ?? '')
  return m ? new Response(body.subarray(+m[1], +m[2] + 1), { status: 206 }) : new Response(body)
}
const open = f => new Database(pathToFileURL(`${process.argv[2]}/`).href, { fetch: f })
const db = open(fetch)
const f = createFinder(await db.index(), (await db.json('_site/finder.json')).items)
const write = (unit, v, more = {}, list) => { const k = fig.scale({ unit, name: '', ...more }, v, list); return `${k.f(v)} ${k.u}`.trim() }

const out = {
  written: [write('千元', 3616596.255), write('亿元', 22300.75), write('万元', 189012338.0712), write('元', 1512), write('元', 4.069, {}, [4.069, 4.1]), write('元', 6.71258),
    write('元', -6351106048), write('手(100股)', 23909.63), write('手(合约)', 1793290), write('万股', 125008.1601), write('%', 1.5368, { theme: '利率和债券' }), write('%', 77.87),
    write('倍', 8.6469, { field: 'adj_factor' }), write('倍', 23.0052), write('小数比例', 0.0123), write('户', 30), write('无量纲', 111990395), write('元', 0), write('亿元', 250000)],
  signed: ['涨跌幅', '市盈率（近12个月）', '大盘主力净流入', 'GDP 同比'].map(name => fig.signed({ name })),
  when: [fig.when({ t: { kind: 'report' } }, '20260930'), fig.when({}, '2026Q3'), fig.when({}, '202612'), fig.when({ t: { kind: 'panel' } }, '20260930'), fig.brief({ t: { kind: 'report' } }, '20251231'), fig.brief({}, '20261217'), fig.weekday('20261217')],
  streak: [fig.streak([['a', 1], ['b', 2], ['c', 3], ['d', 2.5], ['e', 2]]), fig.streak([['a', 1], ['b', 1]]), fig.streak([])],
  // 同一报告期两行：留最后公告的；空值、写成文字的空不算数
  picked: pick({ columns: ['end_date', 'v', 'f_ann_date', 'update_flag'], rows: [['20260930', 1, '20261030', '1'], ['20260930', 2, '20261101', '0'], ['20260630', '', '20260801', '1'], ['20260331', 5n, '20260401', '1']] }, 'end_date', 'v', ['f_ann_date', 'update_flag']),
  versus: {}, one: {}, same: {}, none: null,
  // 说「涨跌」还是「多少」：从单位和名字认
  moves: Object.fromEntries(f.items.filter(c => c.series).map(c => [c.name, fig.moves(c)[0]])),
  lasting: [['点', '沪深300', -1], ['千元', '成交额', -1], ['%', 'Shibor 隔夜', 1]].map(([unit, name, dir]) => fig.lasting({ unit, name }, { u: unit }, { n: 4, dir })),
  // 去年那一格是空的：认出是亏的只说亏；同比不到 100% 说明去年是赚的，照写；超过 100% 又认不出的不写；营业收入照写
  blank: [['basic_eps_yoy', '亏'], ['basic_eps_yoy', 36.36], ['basic_eps_yoy', 162], ['or_yoy', 162], ['basic_eps_yoy', undefined]].map(([yoy, rate]) => {
    const c = { unit: '元/股', name: '每股收益', t: { kind: 'report' }, yoy }, s = [['20260630', 1.2, 5], ['20260930', 2.1369, rate]], w = fig.versus(c, s)
    return w && [fig.against(c, fig.scale(c, 2.1369), w), fig.short(w)]
  }),
  // 和两期直接相除对不上的说一句为什么；每股收益很小、只是四舍五入差的不算
  why: [['每股收益', 3.07, 2.95, 34.7032], ['每股收益', 1.72, 1.56, 0], ['每股收益', 0.02, 0.03, 21.8], ['每股收益', 1, 1.1, 10]].map(([name, was, now, rate]) => {
    const c = { unit: '元/股', name, t: { kind: 'report' }, yoy: 'basic_eps_yoy' }; return fig.against(c, fig.scale(c, now), fig.versus(c, [['20250930', was], ['20260930', now, rate]]))
  }),
  // 有亏损的不说「多多少」，直接写去年是多少；来源公布了同比的用公布的，去年那一行没重述过也不受影响
  loss: (() => { const c = { unit: '元', name: '归母净利润', t: { kind: 'report' }, yoy: 'netprofit_yoy' }, s = [['20250930', -2.8e10, -900], ['20260930', -2.4e10, 14.5]]; return fig.against(c, fig.scale(c, -2.4e10), fig.versus(c, s)) })(),
  told: (() => { const c = { unit: '元', name: '归母净利润', t: { kind: 'report' }, yoy: 'netprofit_yoy' }, s = [['20250930', 3.9e10], ['20260930', 4.4e10, 3.79]]; return fig.against(c, fig.scale(c, 4.4e10), fig.versus(c, s)) })(),
}
const said = (item, s, i) => { const d = fig.versus(item, s, i); return d && fig.say(d, d.than) }
for (const name of ['收盘价', '营业收入', '中国10年期国债收益率', '大盘主力净流入', '两融余额', 'GDP 同比']) { const c = f.items.find(x => x.name === name); if (c?.series) out.versus[name] = said(c.every ? fig.asWhole(c) : c, c.series) }

// 换股票：小份和现读数据文件要一样；小份没有（404）时自己去读数据文件
const small = createSeries(db), bare = createSeries(open((u, o) => (/_site\/stocks\//.test(u) ? Promise.resolve(new Response(null, { status: 404 })) : fetch(u, o))))
for (const [name, code] of [['收盘价', '600519.SH'], ['市盈率（近12个月）', '300750.SZ'], ['营业收入', '600519.SH'], ['两融余额', '']]) {
  const c = f.items.find(x => x.name === name)
  if (!c?.series) continue
  const a = await small.recent(c, code), b = await bare.recent(c, code), w = await small.all(c, code)
  const two = l => JSON.stringify(l.map(x => x.slice(0, 2)))   // 第三个数是来源公布的同比，只有小份里带着
  if (code) out.one[name] = said(c, a)
  out.same[name] = [a.length, two(a) === two(b.slice(-a.length)), two(a) === two(w.slice(-a.length)), small.recent(c, code) === a || Array.isArray(small.recent(c, code))]
}
const pe = f.items.find(x => x.name === '市盈率（近12个月）')
if (pe?.series) out.none = (await small.recent(pe, '000000.SZ')).length
console.log(JSON.stringify(out))
