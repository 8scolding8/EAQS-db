// 详情页的图表（ECharts 5.6.0，同源加载，进到图表区才加载）。
// 规则（docs/看板设计.md）：
// - 单条线：「库里现有」那个颜色，线下一块很淡的面积；不放图例（标题写明是哪个字段）。
// - 多条线（宽表）：同时最多 4 条，配色是 dataviz 校验器在面板色 #0a1a28 上全部两两通过的四色
//   （青、橙、紫、洋红，令牌 --s1～--s4，深浅两套各验过；按这个顺序分给字段，不随筛选重排），
//   另用实线、虚线、点线、点划线区分；图例就是图上面那排勾选框（带同样颜色和线型），线尾直接写名字。
// - K 线：红涨绿跌（A 股习惯，涨红 #f0645f、跌绿 #3fb37a，读令牌）。
// - 全部股票每天的中位数（band）：中位数一条线，中间一半的股票在哪一段画成很淡的带子。
// - 事件、每天多少条：按日计数的细柱。
// - 一根纵轴，不做双轴；网格和坐标轴退后；提示框是抬升底、灰蓝细边；下方可拖的缩放条，另有「重置」。
// - 少于 4 个点不画线，改写读数（ui-ux-pro-max 的规则）。图下的结果表就是这张图的表格视图。

import { nextFrame } from './ui.js'
import { holes, timeOf } from './figures.js'

let loading = null
const FILE = new URL('../vendor/echarts/echarts.min.js', import.meta.url).href

/** 先把图表库下载好，不装：装它要占住页面三四百毫秒，等上面那张表露面以后、真要画图时再装。 */
export function fetchECharts() { if (!globalThis.echarts && !loading) fetch(FILE).then(r => r.blob()).catch(() => {}) }

export function loadECharts() {
  if (globalThis.echarts) return Promise.resolve(globalThis.echarts)
  loading ??= new Promise((resolve, reject) => {
    const s = document.createElement('script')
    s.src = FILE
    s.onload = () => resolve(globalThis.echarts)
    s.onerror = () => { loading = null; reject(new Error('图表库没有加载成功（vendor/echarts/echarts.min.js）')) }
    document.head.append(s)
  })
  return loading
}

const FONT = '"Barlow Semi Condensed", "PingFang SC", "Microsoft YaHei", "Noto Sans CJK SC", sans-serif'

function token(name, fallback) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback
}

function alpha(hex, a) {
  const h = hex.replace('#', '')
  const n = parseInt(h.length === 3 ? h.split('').map(c => c + c).join('') : h, 16)
  return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${a})`
}

export const SERIES = ['var(--s1)', 'var(--s2)', 'var(--s3)', 'var(--s4)']   // 页面上的色块用；画布上按 seriesColor 取实际值
const seriesColor = i => token(`--s${i + 1}`, ['#0aa5c8', '#e06d1f', '#9b5de5', '#c0397d'][i])
export const DASHES = ['solid', 'dashed', 'dotted', [8, 3, 2, 3]]
export const MAX_LINES = SERIES.length

/** 取值 → 画图用的数：BigInt 转 number；文字型数值（来源把数写成文字）转 number；其余为 null。 */
export function toNumber(v) {
  if (v === null || v === undefined) return null
  if (typeof v === 'number') return Number.isFinite(v) ? v : null
  if (typeof v === 'bigint') return Number(v)
  if (typeof v === 'string' && v.trim() !== '' && Number.isFinite(Number(v))) return Number(v)
  return null
}

/** 结果里能画图的字段：登记为数值的，加上九成以上非空值能读成数的文字列（标明「文字转数」）。 */
export function numericColumns(meta, result) {
  const declared = new Set(meta.shape.values ?? [])
  const skip = new Set([meta.shape.date, meta.shape.code])
  const out = []
  // 目录登记了数值列（tushare 的表都登记了）就只画这些；日期、代码、类型这类「数字写成的文字」不出图
  if (declared.size) {
    for (const c of result.columns) if (declared.has(c) && !skip.has(c)) out.push({ field: c, text: false })
    return out
  }
  // 没登记数值列的表（如用户文件）：文字里 ≥ 90% 是数、又不像日期的列，标「文字转数」
  result.columns.forEach((c, i) => {
    if (skip.has(c) || c.startsWith('_')) return
    let seen = 0, ok = 0, dates = 0
    for (const r of result.rows) {
      const v = r[i]
      if (v === null || v === undefined || v === '') continue
      seen++
      if (typeof v === 'number' || typeof v === 'bigint' || (typeof v === 'string' && Number.isFinite(Number(v)))) ok++
      if (/^(19|20)\d{4}(\d{2})?$/.test(String(v))) dates++
      if (seen >= 200) break
    }
    if (seen && ok / seen >= 0.9 && dates / seen < 0.5) out.push({ field: c, text: typeof result.rows.find(r => r[i] !== null)?.[i] === 'string' })
  })
  return out
}

function axisStyle() {
  const ink3 = token('--ink-3', '#7f9bb1')
  const line = token('--line', '#16304a')
  const line2 = token('--line-2', '#22425f')
  return {
    axisLine: { lineStyle: { color: line2 } },
    axisTick: { show: false },
    axisLabel: { color: ink3, fontSize: 12, fontFamily: FONT, hideOverlap: true },
    splitLine: { lineStyle: { color: line } },
  }
}

function base(labels) {
  const main = token('--main', '#38bdf8')
  const ink = token('--ink', '#e0f2fe')
  const raised = token('--raised', '#0f2233')
  const ax = axisStyle()
  return {
    animation: false,
    textStyle: { fontFamily: FONT },
    grid: { left: 4, right: 40, top: 14, bottom: 52, containLabel: true },
    tooltip: {
      trigger: 'axis', confine: true,
      backgroundColor: raised, borderColor: token('--line-2', '#4a6b84'), borderWidth: 1,
      textStyle: { color: ink, fontSize: 13 },
      extraCssText: 'box-shadow: var(--shadow); border-radius: 4px;',
      axisPointer: { type: 'line', lineStyle: { color: alpha(main, 0.6), width: 1 } },
    },
    xAxis: { type: 'category', data: labels, boundaryGap: false, ...ax, splitLine: { show: false },
      axisLabel: { ...ax.axisLabel, alignMinLabel: 'left', alignMaxLabel: 'right' } },   // 首尾两个日期往里靠，不出画布
    yAxis: { type: 'value', scale: true, ...ax },
    dataZoom: [
      // 只用下面的拖动条缩放。图库的「在图上直接缩放」会吞掉滚轮和上划（设成按 Ctrl 才响应也一样吞），图占首屏一大块，页面就滚不动了
      {
        type: 'slider', height: 18, bottom: 6, minValueSpan: 3, borderColor: token('--line-2', '#22425f'),
        backgroundColor: token('--sunken', '#071420'), fillerColor: alpha(main, 0.15),
        handleStyle: { color: token('--surface', '#0a1a28'), borderColor: main },
        moveHandleStyle: { color: alpha(main, 0.5) },
        dataBackground: { lineStyle: { color: token('--ink-3', '#7f9bb1') }, areaStyle: { color: alpha(main, 0.08) } },
        textStyle: { color: token('--ink-3', '#7f9bb1'), fontSize: 11 },
        labelFormatter: (i) => labels[i] ?? '',
      },
    ],
  }
}

/**
 * 横轴一个日子占一格，来源缺了几个月的两头会紧挨着，看着像一天大涨。空了一大段的地方按大约缺几期插进空格：线断开，空出来的宽度写着「没有数」。
 * 数条数的柱子不用：没有就是 0 条。
 */
export function spaced(spec) {
  if (spec.kind === 'count') return spec
  const days = spec.labels.map(x => String(x).replace(/-/g, '')), cut = holes(days)
  if (!cut.length) return spec
  const t = days.map(timeOf), gap = t.slice(1).map((x, i) => (x - t[i]) / 864e5).sort((a, b) => a - b), step = Math.max(1.4, gap[gap.length >> 1]), room = spec.labels.length / cut.length   // 一天一期的，一周七天只有五天有数
  const add = new Map(cut.map(i => [i, Math.max(1, Math.min(Math.round((t[i] - t[i - 1]) / 864e5 / step) - 1, Math.ceil(room)))]))
  const open = (list, blank) => list?.flatMap((x, i) => (add.has(i) ? [...Array(add.get(i)).fill(blank), x] : [x]))
  return { ...spec, labels: open(spec.labels, '没有数'), series: spec.series.map(s => ({ ...s, data: open(s.data, null) })), ohlc: open(spec.ohlc, '-'), low: open(spec.low, null), high: open(spec.high, null) }
}

/**
 * 按形态出图。spec：{ kind: 'line'|'lines'|'kline'|'count'|'band', labels, series: [{name, data}], ohlc, low, high }
 * 返回 ECharts 的 option。
 */
export function option(spec) {
  spec = spaced(spec)
  const o = base(spec.labels)
  if (spec.kind === 'kline') {
    const up = token('--up', '#f0645f'), down = token('--down', '#3fb37a')
    o.xAxis.boundaryGap = true
    Object.assign(o.xAxis.axisLabel, { alignMinLabel: null, alignMaxLabel: null })   // 同按日计数的柱：首尾日期就在那一根正下方，不和旁边的叠在一起
    o.series = [{
      type: 'candlestick', name: spec.series[0].name, data: spec.ohlc, large: true,
      itemStyle: { color: up, color0: down, borderColor: up, borderColor0: down },
    }]
    return o
  }
  if (spec.kind === 'count') {
    o.xAxis.boundaryGap = true
    Object.assign(o.xAxis.axisLabel, { alignMinLabel: null, alignMaxLabel: null })   // 柱子两边留着空，首尾日期就在柱子正下方
    o.yAxis.minInterval = 1
    o.yAxis.scale = false
    o.series = [{
      type: 'bar', name: spec.series[0].name, data: spec.series[0].data, barMaxWidth: 28,
      itemStyle: { color: token('--have', '#7fd4ff') },
    }]
    return o
  }
  if (spec.kind === 'band') {   // 带子是两条看不见的线叠出来的：下边那条，加上中间差多少；有负数时也照叠（stackStrategy）
    const have = token('--have', '#7fd4ff'), hide = { type: 'line', stack: 'mid', stackStrategy: 'all', symbol: 'none', lineStyle: { opacity: 0 }, silent: true }, s = spec.series[0], say = spec.say ?? String
    o.tooltip.formatter = list => { const i = list[0].dataIndex; return s.data[i] === null ? '没有数' : [spec.labels[i], `${s.name} <b>${say(s.data[i])}</b>`, `中间一半 ${say(spec.low[i])} ～ ${say(spec.high[i])}`].join('<br>') }
    o.series = [{ ...hide, name: '低', data: spec.low }, { ...hide, name: '高', data: spec.high.map((v, i) => (v === null ? null : v - spec.low[i])), areaStyle: { color: alpha(have, 0.13) } },
      { type: 'line', name: s.name, data: s.data, showSymbol: spec.labels.length <= 40, symbolSize: 6, z: 3, lineStyle: { color: have, width: 2 }, itemStyle: { color: have } }]
    return o
  }
  if (spec.kind === 'lines') {
    o.series = spec.series.map((s, i) => ({
      type: 'line', name: s.name, data: s.data, showSymbol: false, sampling: 'lttb', connectNulls: false,
      lineStyle: { color: seriesColor(i), width: 2, type: DASHES[i] }, itemStyle: { color: seriesColor(i) },
      endLabel: { show: spec.series.length <= 4, formatter: s.name, color: token('--ink-2', '#a9c3d6'), fontSize: 11 },
      labelLayout: { moveOverlap: 'shiftY' },   // 线尾挨得近时名字上下错开
      emphasis: { focus: 'series' },
    }))
    o.grid.right = 96
    return o
  }
  o.series = [{
    type: 'line', name: spec.series[0].name, data: spec.series[0].data, showSymbol: spec.labels.length <= 40,
    symbolSize: 6, sampling: 'lttb', connectNulls: false,
    lineStyle: { color: token('--have', '#7fd4ff'), width: 2 },
    itemStyle: { color: token('--have', '#7fd4ff') },
    areaStyle: { color: alpha(token('--have', '#7fd4ff'), 0.1), origin: 'start' },
  }]
  return o
}

const live = new Set()

/**
 * 释放已经不在页面上的图（重画、换页后换下来的那张）。ECharts 实例登记在它自己的全局表里，
 * 不 dispose 就连同画布和 ResizeObserver 一直占着内存，在详情页里来回换字段、换代码会越积越多。
 */
export function sweep() {
  for (const item of live) {
    if (item.box.isConnected) continue
    item.ro.disconnect()
    item.chart.dispose()
    live.delete(item)
  }
}

/** 在 box 里画（或重画）一张图；box 是上一次画过的就沿用原来的实例，只换数据。返回 { chart, reset }。 */
export async function draw(box, spec) {
  const echarts = await loadECharts()
  await nextFrame()   // 先让按下的按钮、换好的控件显示出来再画（画图放在点击里时，响应要 200 多毫秒）
  if (!box.isConnected) return { chart: null, reset: () => {} }   // 这一帧里已经换了页
  sweep()
  let chart = echarts.getInstanceByDom(box)
  if (!chart) {
    chart = echarts.init(box, null, { renderer: 'canvas' })
    const ro = new ResizeObserver(() => chart.resize())
    ro.observe(box)
    live.add({ box, chart, ro })
  }
  chart.setOption(option(spec), true)
  return { chart, reset: () => chart.dispatchAction({ type: 'dataZoom', start: 0, end: 100 }) }
}
