// 一级证明（第二版计划 6.3）：用浏览器把看板网站走一遍——数据目录 → 详情 → 选区间试运行 → 导出 CSV → 看图 → 复制提示词。
// GitHub 上发布公开网站以后由「公开网站」流程自动跑（Chromium、Firefox 各一遍），本机也能对 eaqs serve 跑。
// 用法：node tests/site/public_walk.mjs <网站地址> <输出目录> [浏览器…]（默认 chromium firefox）
//   浏览器自动化库：先找 playwright（GitHub 上装的，带浏览器），再找 playwright-core；位置用 EAQS_PLAYWRIGHT_DIR 指定
//   （那个目录下的 node_modules 里有它）。本机用系统里的 Chromium 时设 EAQS_CHROMIUM=<可执行文件>。
// 判过的条件：每一步都走通；两张表（个股日线：大文件、分段读；Shibor：单条时间序列）试运行有行，导出的 CSV 行数、列数与
// 结果相同；图画出来了；复制提示词按钮显示「已复制」（Chromium 还读回剪贴板，与页面上的提示词逐字相同）；控制台没有报错；
// 对外请求 0 次（只请求这个网站自己）。输出 walk.json 和每种浏览器的截图；有一项不过退出码 1。
// 输出里不写网站地址本身，只写路径。
import { createRequire } from 'node:module'
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { join, resolve } from 'node:path'

const [site, outDir, ...names] = process.argv.slice(2)
if (!site || !outDir) {
  console.error('用法：node public_walk.mjs <网站地址> <输出目录> [chromium] [firefox]')
  process.exit(2)
}
const base = site.endsWith('/') ? site : site + '/'
const origin = new URL(base).origin
const browsers = names.length ? names : ['chromium', 'firefox']
const require = createRequire(resolve(process.env.EAQS_PLAYWRIGHT_DIR || process.cwd(), 'package.json'))
let pw
try { pw = require('playwright') } catch { pw = require('playwright-core') }

// codes 为 '*'：取页面代码框下「例如 …」的第一个代码（样例里有的代码）
const TABLES = [
  { id: 'daily', codes: '600519.SH', kind: '面板（个股日线）' },
  { id: 'shibor', codes: null, kind: '宽表曲线（各期限）' },
  { id: 'idx_factor_pro', codes: '*', kind: '面板（单个文件 13 MB 以上，分段读）' },
]
const path = url => (url.startsWith(base) ? '/' + url.slice(base.length) : url.startsWith(origin) ? url.slice(origin.length) : '（外部）')

async function walk(name) {
  const dir = join(outDir, name)
  mkdirSync(dir, { recursive: true })
  const launch = { headless: true }
  if (name === 'chromium' && process.env.EAQS_CHROMIUM) Object.assign(launch, { executablePath: process.env.EAQS_CHROMIUM, args: ['--no-sandbox'] })
  const browser = await pw[name].launch(launch)
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, acceptDownloads: true })
  if (name === 'chromium') await context.grantPermissions(['clipboard-read', 'clipboard-write'], { origin })
  const page = await context.newPage()
  const r = { browser: name, version: browser.version(), steps: [], errors: [], outside: [], data: {} }
  page.on('console', m => { if (m.type() === 'error') r.errors.push(m.text().slice(0, 300)) })
  page.on('pageerror', e => r.errors.push(String(e.message).slice(0, 300)))
  page.on('request', q => {
    const u = q.url()
    if (!u.startsWith(origin) && !u.startsWith('data:') && !u.startsWith('blob:')) r.outside.push(u)
  })
  page.on('response', res => {
    const p = path(res.url())
    if (/\.parquet$/.test(p)) (r.data[p] ??= []).push(res.status())
  })
  const step = (what, ok, detail = '') => { r.steps.push({ what, ok: Boolean(ok), detail }); return ok }
  const shot = async file => page.screenshot({ path: join(dir, file), fullPage: false })
  try {
    // 1 数据目录
    await page.goto(base + '#/', { waitUntil: 'networkidle' })
    await page.waitForSelector('table.cat tbody tr', { timeout: 60000 })
    const rows = await page.$$eval('table.cat tbody tr', t => t.length)
    step('数据目录打开，列出数据集', rows > 0, `${rows} 行`)
    await page.fill('#q', '市盈率')
    await page.waitForFunction(() => document.querySelector('.count')?.textContent.includes('张'), null, { timeout: 15000 }).catch(() => {})
    await page.waitForTimeout(600)
    const hits = await page.$$eval('table.cat tbody tr', t => t.length)
    step('搜索「市盈率」有结果', hits > 0, `${hits} 行`)
    await shot('1-数据目录.png')
    for (const t of TABLES) {
      // 2 详情（从目录点进去）
      await page.goto(base + '#/', { waitUntil: 'networkidle' })
      await page.waitForSelector('table.cat tbody tr', { timeout: 60000 })
      await page.fill('#q', t.id)
      await page.waitForTimeout(600)
      const link = page.locator(`table.cat tbody tr:has(.tid:text-is("${t.id}")) a.tname`).first()
      await link.click()
      await page.waitForSelector('form.trial', { timeout: 60000 })
      const title = (await page.textContent('h1'))?.trim()
      step(`详情页打开：${t.id}`, Boolean(title), title)
      // 3 选区间试运行：代码（面板表）+ 区间按钮「全部」
      if (t.codes) {
        const hint = (await page.textContent('#t-codes-hint').catch(() => '')) ?? ''
        const code = t.codes === '*' ? /例如\s*([^、\s]+)/.exec(hint)?.[1] : t.codes
        if (!code) throw new Error(`${t.id} 的代码框下没有例子`)
        await page.fill('#t-codes', code)
        await page.dispatchEvent('#t-codes', 'change')
      }
      const runs = await page.getAttribute('form.trial', 'data-runs')
      const all = page.locator('.presets button', { hasText: '全部' })
      if (await all.count()) await all.first().click()
      else await page.click('form.trial button[type=submit]')
      await page.waitForFunction(n => {
        const f = document.querySelector('form.trial')
        return f && f.dataset.runs !== n && ['done', 'error'].includes(f.dataset.state)
      }, runs, { timeout: 90000 })
      const state = await page.getAttribute('form.trial', 'data-state')
      const facts = await page.$$eval('.result .rfacts > span', s => s.map(x => x.textContent.replace(/\s+/g, ' ').trim()).join(' · '))
        .catch(() => '')
      const total = Number(/共\s*([\d,]+)\s*行/.exec(facts ?? '')?.[1]?.replace(/,/g, '') ?? 0)
      step(`试运行有结果：${t.id}（${t.kind}）`, state === 'done' && total > 0, facts)
      await page.evaluate(() => document.querySelector('#s-trial')?.scrollIntoView({ block: 'start' }))
      await page.waitForTimeout(400)
      await shot(`2-${t.id}-试运行.png`)
      // 4 导出 CSV：行数、列数与结果相同
      const headers = await page.$$eval('.result table thead th', ths => ths.length)
      const [download] = await Promise.all([page.waitForEvent('download', { timeout: 30000 }),
        page.click('.result [data-focus="export"]')])
      const file = join(dir, `3-${t.id}.csv`)
      await download.saveAs(file)
      const text = readFileSync(file, 'utf8').replace(/^﻿/, '')
      const lines = text.split(/\r?\n/).filter(Boolean)
      const columns = lines[0]?.split(',').length ?? 0
      step(`导出 CSV：${t.id}`, lines.length - 1 === Math.min(total, 20000) && columns === headers,
        `${lines.length - 1} 行 × ${columns} 列（结果 ${total} 行 × ${headers} 列）`)
      // 5 看图
      await page.evaluate(() => document.querySelector('#s-chart')?.scrollIntoView({ block: 'start' }))
      const drawn = await page.waitForFunction(() => {
        const c = document.querySelector('#s-chart .chart canvas, #s-chart .chart svg')
        return c && c.getBoundingClientRect().width > 100
      }, null, { timeout: 30000 }).then(() => true).catch(() => false)
      step(`图表画出来了：${t.id}`, drawn)
      await page.waitForTimeout(500)
      await shot(`4-${t.id}-图表.png`)
      // 6 复制提示词
      await page.evaluate(() => document.querySelector('#s-trial')?.scrollIntoView({ block: 'start' }))
      await page.click('#tab-prompt')
      const prompt = await page.textContent('#tab-panel-prompt pre')
      await page.click('[data-focus="copy-prompt"]')
      const label = await page.waitForFunction(() => document.querySelector('[data-focus="copy-prompt"] .lbl')?.textContent !== '复制',
        null, { timeout: 5000 }).then(h => h.evaluate(() => document.querySelector('[data-focus="copy-prompt"] .lbl').textContent))
        .catch(() => '（没变）')
      let same = null
      if (name === 'chromium') same = (await page.evaluate(() => navigator.clipboard.readText()).catch(() => null)) === prompt
      step(`复制提示词：${t.id}`, label === '已复制' && same !== false,
        `按钮显示「${label}」` + (same === null ? '' : same ? '，剪贴板与页面上的提示词逐字相同' : '，剪贴板与页面不同'))
    }
  } catch (err) {
    step('走查中断', false, String(err?.message ?? err).split('\n')[0].slice(0, 300))
    await shot('中断.png').catch(() => {})
  }
  step('控制台没有报错', r.errors.length === 0, r.errors.slice(0, 3).join(' | '))
  step('对外请求 0 次', r.outside.length === 0, r.outside.slice(0, 3).join(' | '))
  await browser.close()
  return r
}

mkdirSync(outDir, { recursive: true })
const results = []
for (const name of browsers) results.push(await walk(name))
const ok = results.every(r => r.steps.every(s => s.ok))
writeFileSync(join(outDir, 'walk.json'), JSON.stringify({ ok, results }, null, 1))
for (const r of results) {
  console.log(`== ${r.browser} ${r.version}`)
  for (const s of r.steps) console.log(`${s.ok ? '通过' : '不过'}  ${s.what}${s.detail ? '：' + s.detail : ''}`)
  for (const [p, statuses] of Object.entries(r.data)) console.log(`   数据文件 ${p}：HTTP ${[...new Set(statuses)].join('、')}（${statuses.length} 次）`)
}
console.log(ok ? `WALK OK ${browsers.join("、")} 全部通过` : "WALK FAIL 有步骤没通过（见上）")
process.exit(ok ? 0 : 1)
