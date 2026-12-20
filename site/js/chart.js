// 详情页的图表（ECharts 5.6.0，同源加载，进到图表区才加载）。
// 规则（dataviz skill + DESIGN.md）：
// - 单条线：冰白线芯，线下一块冰蓝渐隐面积；不放图例（标题写明是哪个字段）。
// - 多条线（宽表）：同时最多 4 条，配色是 dataviz 校验器在面板色 #0a1a28 上全部两两通过的四色
//   （青 #0aa5c8、橙 #e06d1f、紫 #9b5de5、洋红 #c0397d，按这个顺序分给字段，不随筛选重排），
//   另用实线、虚线、点线、点划线区分，有图例，线尾直接写名字。
// - K 线：红涨绿跌（A 股习惯，涨红 #f0645f、跌绿 #3fb37a，读令牌）。
// - 事件：按日计数的细柱。
// - 一根纵轴，不做双轴；网格和坐标轴退后；提示框是抬升底、冰蓝细边；下方可拖的缩放条，另有「重置」。
// - 少于 4 个点不画线，改写读数（ui-ux-pro-max 的规则）。图下的结果表就是这张图的表格视图。

import { nextFrame } from './ui.js'

let loading = null

export function loadECharts() {
  if (globalThis.echarts) return Promise.resolve(globalThis.echarts)
  loading ??= new Promise((resolve, reject) => {
    const s = document.createElement('script')
    s.src = new URL('../vendor/echarts/echarts.min.js', import.meta.url).href
    s.onload = () => resolve(globalThis.echarts)
    s.onerror = () => { loading = null; reject(new Error('图表库没有加载成功（vendor/echarts/echarts.min.js）')) }
    document.head.append(s)
  })
  return loading
}

function token(name, fallback) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback
}

function alpha(hex, a) {
  const h = hex.replace('#', '')
  const n = parseInt(h.length === 3 ? h.split('').map(c => c + c).join('') : h, 16)
  return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${a})`
}

export const SERIES = ['#0aa5c8', '#e06d1f', '#9b5de5', '#c0397d']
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
    axisLabel: { color: ink3, fontSize: 11, fontFamily: 'Oxanium, system-ui, sans-serif', hideOverlap: true },
    splitLine: { lineStyle: { color: line, type: 'dashed' } },
  }
}

function base(labels) {
  const main = token('--main', '#38bdf8')
  const ink = token('--ink', '#e0f2fe')
  const raised = token('--raised', '#0f2233')
  const ax = axisStyle()
  return {
    animation: false,
    textStyle: { fontFamily: 'Oxanium, system-ui, "PingFang SC", "Microsoft YaHei", sans-serif' },
    grid: { left: 8, right: 56, top: 28, bottom: 64, containLabel: true },
    tooltip: {
      trigger: 'axis', confine: true,
      backgroundColor: raised, borderColor: alpha(main, 0.45), borderWidth: 1,
      textStyle: { color: ink, fontSize: 12 },
      extraCssText: `box-shadow: 0 0 0 1px ${alpha(main, 0.15)}, 0 8px 24px rgba(0,0,0,.55); border-radius: 6px;`,
      axisPointer: { type: 'line', lineStyle: { color: alpha(main, 0.6), width: 1 } },
    },
    xAxis: { type: 'category', data: labels, boundaryGap: false, ...ax, splitLine: { show: false } },
    yAxis: { type: 'value', scale: true, ...ax },
    dataZoom: [
      { type: 'inside', minValueSpan: 3 },
      {
        type: 'slider', height: 22, bottom: 12, borderColor: token('--line-2', '#22425f'),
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
 * 按形态出图。spec：{ kind: 'line'|'lines'|'kline'|'count', labels, series: [{name, data}], ohlc }
 * 返回 ECharts 的 option。
 */
export function option(spec) {
  const o = base(spec.labels)
  const ink = token('--ink', '#e0f2fe')
  const main = token('--main', '#38bdf8')
  if (spec.kind === 'kline') {
    const up = token('--up', '#f0645f'), down = token('--down', '#3fb37a')
    o.xAxis.boundaryGap = true
    o.series = [{
      type: 'candlestick', name: spec.series[0].name, data: spec.ohlc, large: true,
      itemStyle: { color: up, color0: down, borderColor: up, borderColor0: down },
    }]
    return o
  }
  if (spec.kind === 'count') {
    o.xAxis.boundaryGap = true
    o.yAxis.minInterval = 1
    o.yAxis.scale = false
    o.series = [{
      type: 'bar', name: spec.series[0].name, data: spec.series[0].data, barMaxWidth: 10,
      itemStyle: { color: token('--ink-2', '#a9c3d6'), borderRadius: [2, 2, 0, 0] },
    }]
    return o
  }
  if (spec.kind === 'lines') {
    o.legend = { top: 0, left: 0, textStyle: { color: token('--ink-2', '#a9c3d6'), fontSize: 12 }, itemWidth: 22, itemHeight: 2 }
    o.grid.top = 36
    o.series = spec.series.map((s, i) => ({
      type: 'line', name: s.name, data: s.data, showSymbol: false, sampling: 'lttb', connectNulls: false,
      lineStyle: { color: SERIES[i], width: 2, type: DASHES[i] }, itemStyle: { color: SERIES[i] },
      endLabel: { show: spec.series.length <= 4, formatter: s.name, color: token('--ink-2', '#a9c3d6'), fontSize: 11 },
      emphasis: { focus: 'series' },
    }))
    o.grid.right = 96
    return o
  }
  o.series = [{
    type: 'line', name: spec.series[0].name, data: spec.series[0].data, showSymbol: spec.labels.length <= 40,
    symbolSize: 6, sampling: 'lttb', connectNulls: false,
    lineStyle: { color: ink, width: 2, shadowColor: alpha(main, 0.6), shadowBlur: 8 },
    itemStyle: { color: ink },
    areaStyle: { color: { type: 'linear', x: 0, y: 0, x2: 0, y2: 1,
      colorStops: [{ offset: 0, color: alpha(main, 0.18) }, { offset: 1, color: alpha(main, 0) }] } },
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
