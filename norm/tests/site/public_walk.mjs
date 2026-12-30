// 一级证明（第二版计划 6.3）：用浏览器把看板网站走一遍，照来的人的用法：
// 首页（全市场怎样、数据库什么时候更新和检查的、摊开的数）→ 搜「茅台市盈率」→ 回车进这个数 → 复制代码、试运行、下载 → 首页点一个数进去看全部股票（下载、点一段）→ 全部数据表 → 单张表（不填代码就是全部、选区间试运行、导出、看图、复制提示词）→ 数据质量（搜、点开、下载）。
// 先起看板（python board.py --no-browser），再对它跑。
// 用法：node tests/site/public_walk.mjs <网站地址> <输出目录> [浏览器…]（默认 chromium firefox）
//   浏览器自动化库：先找 playwright（GitHub 上装的，带浏览器），再找 playwright-core；位置用 EAQS_PLAYWRIGHT_DIR 指定
//   （那个目录下的 node_modules 里有它）。本机用系统里的 Chromium 时设 EAQS_CHROMIUM=<可执行文件>。
// 判过的条件：每一步都走通；搜到的最新值和进去以后的大数字、试运行取回的最后一个数是同一个；三张表（个股每天一行的、一行好几列的、放在一个大文件里分段读的）试运行有行，导出的 CSV 行数、列数与
// 结果相同；图画出来了；复制 Python、SQL 的按钮显示「已复制」（Chromium 还读回剪贴板，与页面上的逐字相同）；控制台没有报错；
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

// 走哪几张表、哪几个数，从看板自己的清单里现取：表换了名字、并了表，这里不用改
const list = async f => { const r = await fetch(new URL(`data/_site/${f}.json`, base)); if (!r.ok) throw new Error(`读不到 ${f}.json：HTTP ${r.status}`); return r.json() }
const { items } = await list('finder'), index = await list('index')
const need = (what, x) => { if (!x) throw new Error(`看板的清单里没有：${what}`); return x }
const item = name => need(name, items.find(i => i.name === name && i.has))
const pe = item('市盈率（近12个月）'), up = item('涨跌幅'), limit = item('涨停股票'), only = Object.entries(limit.only)[0], sorts = [...new Set(items.map(i => i.theme))].length
const PE = `${pe.table}.${pe.field}`, UP = `${up.table}.${up.field}`, ready = index.tables.filter(t => t.rows && t.layer !== '贴源层')
// codes 为 '*'：取页面代码框下「写法像 …」的那个代码（样例里有的代码）
const TABLES = [
  { id: pe.table, codes: '600519.SH', main: true, kind: '面板（个股，每天全部股票）' },
  { id: need('一行好几列数的表', ready.find(t => t.kind === 'wide')).id, codes: null, kind: '宽表曲线' },
  { id: need('放在一个文件里的大表', ready.filter(t => t.kind === 'panel' && t.files === 1 && t.id !== pe.table).sort((a, b) => b.bytes - a.bytes)[0]).id, codes: '*', kind: '面板（一个大文件，分段读）' },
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
    // 1 首页：一打开就是数
    await page.goto(base + '#/', { waitUntil: 'networkidle' })
    await page.waitForSelector('.wall .row .v b', { timeout: 60000 })
    const seen = await page.$$eval('.wall .row', t => t.length), themes = await page.$$eval('#cats a', t => t.length)
    step('首页摊开常用的数', seen > 100 && themes >= sorts, `${seen} 个，${themes} 类`)
    // 最上面是全市场和数据库的样子，不是某一只股票：涨跌平加起来就是全部；更新、检查各写着什么时候
    const n = x => Number(x.replace(/[^\d]/g, '')), split = (await page.$$eval('.ov-n dd', x => x.map(d => d.textContent))).map(n), stocks = n(await page.textContent('.ov-m h2 .go')), piles = (await page.$$eval('.ov-b li b', x => x.map(b => b.textContent))).map(n)
    const sum = l => l.reduce((a, b) => a + b, 0), db = (await page.innerText('.ov-q')).replace(/\s+/g, ' ')
    step('首页最上面是全市场', stocks > 1000 && sum(split) === stocks && sum(piles) === stocks, `涨跌平 ${split.join('、')}，一共 ${stocks} 只`)
    // 鼠标停在「没到」的张数上，说得出是哪几张（全都到了的那天没有这一格）
    const late = page.locator('.ov-t tr.no td.has').last()
    if (await late.count()) {
      await late.scrollIntoViewIfNeeded(); await late.hover()
      const said = await page.waitForSelector('#peek:not([hidden])', { timeout: 5000 }).then(x => x.innerText(), () => '')
      step('停在「没到」上，写着是哪几张', /该到没到的 \d+ 张/.test(said) && said.length > 12, said.replace(/\s+/g, ' ').slice(0, 80)); await page.mouse.move(2, 2)
    }
    step('首页写着数据库什么时候更新、检查的', /最近更新 ?\d{4}-\d\d-\d\d/.test(db) && /最近检查 ?\d{4}-\d\d-\d\d/.test(db), db.slice(0, 120))
    const named = await page.evaluate(() => /贵州茅台|600519/.test(document.querySelector('main').innerText))
    step('首页没有替人挑一只股票', !named && !(await page.$('#who')))
    await shot('1-首页.png')
    // 2 搜索：认得股票名，答案直接放大
    await page.fill('#q', '茅台市盈率')
    await page.waitForSelector('.ans .hit .big b', { timeout: 30000 })
    await page.waitForFunction(() => document.querySelector('.ans .mine')?.textContent === '贵州茅台', null, { timeout: 15000 }).catch(() => {})
    const found = (await page.textContent('.ans .hit .big b')).trim(), whose = await page.textContent('.ans .ttl')
    step('搜「茅台市盈率」直接出数', whose.includes('贵州茅台') && whose.includes('市盈率') && Number(found) > 0, `${whose}：${found}`)
    await shot('2-搜索.png')
    // 3 回车进这个数：大数字没变；复制代码、试运行、下载
    await page.press('#q', 'Enter')
    await page.waitForSelector('.one .take pre code:not(:empty)', { timeout: 60000 })
    const large = (await page.textContent('.one .big b')).trim()
    step('回车进这个数，还是同一个数', large === found, large)
    const python = await page.textContent('.take pre')
    await page.click('.take [data-focus="copy"]')
    const done = await page.waitForFunction(() => document.querySelector('.take [data-focus="copy"] .lbl')?.textContent === '已复制', null, { timeout: 5000 }).then(() => true).catch(() => false)
    const clip = name === 'chromium' ? await page.evaluate(() => navigator.clipboard.readText()).catch(() => null) : python
    step('复制取数代码', done && clip === python && python.includes('600519.SH') && python.includes(pe.field), done ? '已复制，和页面上的逐字相同' : '按钮没有变')
    await page.locator('.take .btn', { hasText: '试运行' }).click()
    await page.waitForFunction(() => /取到|没取到/.test(document.querySelector('.take .ran')?.textContent ?? ''), null, { timeout: 60000 }).catch(() => {})
    const said = (await page.textContent('.take .ran')).trim(), got = Number(/取到 ([\d,]+) 个数/.exec(said)?.[1]?.replace(/,/g, '') ?? 0), last = Number((await page.textContent('.take .ran b').catch(() => 'NaN')).replace(/,/g, ''))
    step('在页面上试运行，最后一个数对得上', got > 0 && Math.abs(last - Number(found)) < .006, said)
    const [csv] = await Promise.all([page.waitForEvent('download', { timeout: 60000 }), page.locator('.take .btn', { hasText: '下载 CSV' }).click()])
    await csv.saveAs(join(dir, '3-茅台市盈率.csv'))
    const kept = readFileSync(join(dir, '3-茅台市盈率.csv'), 'utf8').split(/\r?\n/).filter(Boolean).length - 1
    step('下载 CSV', kept === got, `${kept} 行`)
    await shot('3-一个数.png')
    // 4 按 Esc 退回刚才的搜索
    await page.keyboard.press('Escape')
    const back = await page.waitForFunction(() => location.hash.startsWith('#/?q=') && document.querySelector('.ans .hit'), null, { timeout: 10000 }).then(() => true).catch(() => false)
    step('按 Esc 退回刚才的搜索', back)
    // 说了哪天的，给那天的数（和刚下载的 CSV 对），页面上不许一句说有新的、一句说只到这天
    const [day, was] = readFileSync(join(dir, '3-茅台市盈率.csv'), 'utf8').split(/\r?\n/).filter(Boolean).at(-3).split(','), md = `${+day.slice(5, 7)}月${+day.slice(8)}日`
    await page.fill('#q', `茅台${md}市盈率`)
    await page.waitForFunction(d => document.querySelector('.ans .chgs time')?.textContent.startsWith(d), day, { timeout: 15000 }).catch(() => {})
    const that = Number((await page.textContent('.ans .hit .big b')).replace(/,/g, '')), words = await page.textContent('.ans')
    step(`搜「茅台${md}市盈率」给的是那天的`, Math.abs(that - Number(was)) < .006 && words.includes('最近一天是') && !words.includes('目前只到这天'), `${that}，CSV 里 ${was}`)
    // 只要一部分行的表：去掉筛选用的那一列再运行，还是只有那一部分
    await page.goto(base + `#/t/${limit.table}?f=${limit.field}`)
    const ran = n => page.waitForFunction(n => { const f = document.querySelector('form[data-runs]'); return f?.dataset.state === 'done' && f.dataset.runs !== n }, n, { timeout: 60000 }).then(() => page.textContent('.rfacts > span'))
    const full = await ran('')
    await page.locator(`fieldset.fields input[value="${only[0]}"]`).uncheck({ force: true })
    const runs = await page.getAttribute('form[data-runs]', 'data-runs')
    await page.click('form[data-runs] button[type=submit]')
    const less = await ran(runs), py = await page.textContent('#tab-panel-python code')
    step('涨停股票去掉「涨停还是跌停」那一列，筛选还在', less === full && /只有「涨停股票」/.test(less) && py.includes(`df["${only[0]}"] == "${only[1]}"`), less)
    // 5 全部股票：从首页点一个数进去就是全部，不用先选一只；说的几只、下载的几行、代码取的是同一批；里面茅台那一行就是前面看到的数
    await page.goto(base + '#/', { waitUntil: 'networkidle' })
    await page.locator(`.wall a[href="#/i/${PE}/all"]`).first().click()
    await page.waitForSelector('.grid.all tbody tr', { timeout: 60000 })
    const heading = (await page.textContent('h1')).trim()
    step('首页点「市盈率」，进去就是全部股票', page.url().endsWith('/all') && heading.startsWith('全部股票'), heading)
    await page.goto(base + `#/i/${PE}/600519.SH`, { waitUntil: 'networkidle' })
    await page.locator('.which a', { hasText: '全部股票' }).click()
    await page.waitForSelector('.grid.all tbody tr', { timeout: 60000 })
    const market = Number(/([\d,]+) 行/.exec(await page.textContent('.take .size'))?.[1]?.replace(/,/g, '') ?? 0), first = await page.textContent('.gist .g1')
    step('一个数看全部股票', market > 1000 && first.includes(market.toLocaleString('en-US')), first)
    const [every] = await Promise.all([page.waitForEvent('download', { timeout: 60000 }), page.locator('.take .btn', { hasText: '下载表格' }).click()])
    await every.saveAs(join(dir, '4-全部股票市盈率.csv'))
    const lines = readFileSync(join(dir, '4-全部股票市盈率.csv'), 'utf8').split(/\r?\n/).filter(Boolean), mine = lines.find(x => x.includes('600519.SH')) ?? ''
    step('全部股票下载成表格', lines.length - 1 === market && mine.split(',').some(v => Math.abs(Number(v) - Number(found)) < .006), `${lines.length - 1} 行；${mine}`)
    // 右边只填一天、又不是左边正在看的那天：下载的必须是填的那天，不能拿左边的数顶上
    const days = await page.$$eval('.many-tools select option, .left select option, main select option', x => x.map(o => o.value).filter(v => /^\d{8}$/.test(v)))
    const past = days.sort()[0], typed = past?.replace(/(....)(..)(..)/, '$1-$2-$3')
    for (const i of [0, 1]) { const box = page.locator('.take .range input').nth(i); await box.fill(typed); await box.dispatchEvent('change') }
    const [one] = await Promise.all([page.waitForEvent('download', { timeout: 60000 }), page.locator('.take .btn', { hasText: '下载表格' }).click()])
    await one.saveAs(join(dir, '4-另一天市盈率.csv'))
    const old = readFileSync(join(dir, '4-另一天市盈率.csv'), 'utf8').split(/\r?\n/).filter(Boolean).slice(1), code = await page.textContent('.take pre')
    step('右边换成另一天，拿走的就是那一天', old.length > 1000 && old.every(x => x.startsWith(typed)) && code.includes(past), `${typed}：${old.length} 行`)
    const shown = await page.evaluate(() => document.querySelector('.take .size').textContent)
    step('写明左边不是这一天', shown.includes('左边是'), shown)
    for (const i of [0, 1]) { const box = page.locator('.take .range input').nth(i); await box.fill(days.at(-1).replace(/(....)(..)(..)/, '$1-$2-$3')); await box.dispatchEvent('change') }
    const bar = page.locator('.bands button').nth(1)
    await bar.click()
    await page.waitForFunction(n => Number(/([\d,]+) 行/.exec(document.querySelector('.take .size')?.textContent ?? '')?.[1]?.replace(/,/g, '') ?? n) < n, market, { timeout: 15000 }).catch(() => {})
    const part = await page.textContent('.take .size')
    step('点一根柱子，只剩那一段', Number(/([\d,]+) 行/.exec(part)?.[1]?.replace(/,/g, '')) < market, part)
    step('地址跟着变，发给别人打开还是这一段', /[?&]b=\d/.test(page.url()), page.url().split('#')[1])
    await shot('4-全部股票.png')
    // 换了日子还没读完又换回来：晚回来的旧数不能盖在新日子上。把第二个数的文件拖慢，让先选的那天后到
    await page.goto(base + `#/i/${PE}/all?w=${UP}`, { waitUntil: 'networkidle' })
    const maotai = async () => { const seek = page.locator('.mbar input[type="text"]').first(); await seek.fill('600519'); await page.waitForTimeout(300); const v = (await page.textContent('table.all tbody tr')).replace(/\s+/g, ' '); await seek.fill(''); return v }
    const today = await maotai(), slow = new RegExp(`/${up.table}/.*parquet`), choose = page.locator('.mbar select').first()
    await page.route(slow, async r => { await new Promise(f => setTimeout(f, 1200)); await r.continue().catch(() => {}) })
    await choose.selectOption(past)
    await page.waitForTimeout(300)
    await choose.selectOption(days.at(-1))
    await page.waitForTimeout(4500)
    await page.unroute(slow)
    const again = await maotai(), says = await page.textContent('.gist .g1')
    step('连着换两次日子，数和日子对得上', again === today && says.startsWith(days.at(-1).replace(/(....)(..)(..)/, '$1-$2-$3')), `${says.slice(0, 10)}：${again}`)
    for (const t of TABLES) {
      // 6 全部数据表 → 单张表
      await page.goto(base + '#/tables', { waitUntil: 'networkidle' })
      await page.waitForSelector('.t-list a.tname', { timeout: 60000 })
      await page.fill('.filter input[type="search"], .filter .search input', t.id)
      const link = page.locator(`.t-list a.tname[href="#/t/${t.id}"]`).first()
      await link.waitFor({ timeout: 15000 })
      await link.click()
      await page.waitForSelector('form.trial', { timeout: 60000 })
      await page.waitForSelector('.duo .sheet tbody tr', { timeout: 60000 })
      const top = await page.$$eval('.duo .sheet tbody tr', x => x.length), told = await page.$$eval('.duo .slip dl > div', x => x.length)
      step(`最新一期列出来了：${t.id}`, top > 0 && told > 1, `${top} 行，右边写了 ${told} 列是什么`)
      await page.waitForFunction(() => ['done', 'error'].includes(document.querySelector('form.trial')?.dataset.state), null, { timeout: 90000 }).catch(() => {})
      const title = (await page.textContent('h1'))?.trim()
      step(`详情页打开：${t.id}`, Boolean(title), title)
      // 不填代码就是全部：打开时已经取回最近一天的全部股票，表里没有哪一行被挑出来，图是全部股票的，下载一行不少
      if (t.main) {
        const said = await page.textContent('.result .rfacts > span'), n = Number(/共\s*([\d,]+)\s*行/.exec(said)?.[1]?.replace(/,/g, '') ?? 0), py = await page.textContent('#tab-panel-python code')
        const chosen = await page.$$eval('.duo .sheet tr[aria-selected="true"]', x => x.length), box = await page.inputValue('#t-codes'), plot = (await page.innerText('#s-chart')).replace(/\s+/g, ' ')
        const [all] = await Promise.all([page.waitForEvent('download', { timeout: 60000 }), page.click('.result [data-focus="export"]')])
        await all.saveAs(join(dir, '3-全部股票.csv'))
        const got = readFileSync(join(dir, '3-全部股票.csv'), 'utf8').split(/\r?\n/).filter(Boolean).length - 1
        step('点进一张表，默认就是全部股票', n > 1000 && got === n && box === '' && !chosen && !/codes\s*=/.test(py) && !/贵州茅台|600519/.test(plot), `${said.trim()}；下载 ${got} 行`)
      }
      // 选区间试运行：填了代码才只取那一只 + 区间按钮「全部」
      if (t.codes) {
        const hint = (await page.textContent('#t-codes-hint').catch(() => '')) ?? ''
        const code = t.codes === '*' ? /写法像\s*(\S+)/.exec(hint)?.[1] : t.codes
        if (!code) throw new Error(`${t.id} 的代码框下没有例子`)
        await page.fill('#t-codes', code)
        await page.dispatchEvent('#t-codes', 'change')
      }
      // 填一只、直接点「运行」：日期自己换成近一年，出来的是它每一天的数和线，不是最新一天那一行
      if (t.main) {
        const before = await page.getAttribute('form.trial', 'data-runs')
        await page.click('form.trial button[type=submit]')
        await page.waitForFunction(n => { const f = document.querySelector('form.trial'); return f.dataset.runs !== n && f.dataset.state === 'done' && !/正在读/.test(document.querySelector('.chart-box').textContent) }, before, { timeout: 90000 })
        const said = await page.textContent('.result .rfacts > span'), n = Number(/共\s*([\d,]+)\s*行/.exec(said)?.[1]?.replace(/,/g, '') ?? 0)
        step('单张表填一只代码，直接运行就有走势', n > 3 && await page.waitForSelector('.chart-box .chart canvas, .chart-box .chart svg', { timeout: 20000 }).then(() => true, () => false), `${said.trim()}，${await page.inputValue('#t-start')} 至 ${await page.inputValue('#t-end')}`)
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
      // 导出 CSV：行数、列数与结果相同
      const headers = await page.$$eval('.result table thead th', ths => ths.length)
      const [download] = await Promise.all([page.waitForEvent('download', { timeout: 30000 }),
        page.click('.result [data-focus="export"]')])
      const file = join(dir, `3-${t.id}.csv`)
      await download.saveAs(file)
      const text = readFileSync(file, 'utf8').replace(/^﻿/, '')
      const lines = text.split(/\r?\n/).filter(Boolean)
      const columns = lines[0]?.split(',').length ?? 0
      step(`导出 CSV：${t.id}`, lines.length - 1 === total && columns === headers,
        `${lines.length - 1} 行 × ${columns} 列（结果 ${total} 行 × ${headers} 列）`)
      // 看图
      await page.evaluate(() => document.querySelector('#s-chart')?.scrollIntoView({ block: 'start' }))
      const drawn = await page.waitForFunction(() => {
        const c = document.querySelector('#s-chart .chart canvas, #s-chart .chart svg')
        return c && c.getBoundingClientRect().width > 100
      }, null, { timeout: 30000 }).then(() => true).catch(() => false)
      step(`图表画出来了：${t.id}`, drawn)
      await page.waitForTimeout(500)
      await shot(`4-${t.id}-图表.png`)
      // 复制代码：Python、SQL 两种写法，剪贴板里的和页面上的逐字相同
      await page.evaluate(() => document.querySelector('#s-trial')?.scrollIntoView({ block: 'start' }))
      for (const k of ['python', 'sql']) {
        await page.click(`#tab-${k}`)
        const code = await page.textContent(`#tab-panel-${k} pre`)
        await page.click(`[data-focus="copy-${k}"]`)
        const label = await page.waitForFunction(k => { const x = document.querySelector(`[data-focus="copy-${k}"] .lbl`)?.textContent; return x?.startsWith('已复制') && x }, k, { timeout: 5000 }).then(h => h.jsonValue()).catch(() => '（没变）')
        const same = name === 'chromium' ? (await page.evaluate(() => navigator.clipboard.readText()).catch(() => null)) === code : null
        step(`复制 ${k}：${t.id}`, label === '已复制' && same !== false && code.includes(t.id), `按钮显示「${label}」` + (same === null ? '' : same ? '，剪贴板与页面上的逐字相同' : '，剪贴板与页面不同'))
      }
    }
    // 一个月有很多行的表：列最近一个月的全部，不当成一期一行，也不挑一家券商
    await page.goto(base + '#/t/broker_recommend', { waitUntil: 'networkidle' })
    await page.waitForSelector('.duo .sheet tbody tr', { timeout: 60000 })
    const cap = (await page.textContent('.duo .sheet .cap')).trim(), card = (await page.textContent('.duo .slip')).trim()
    step('券商每月荐股列的是最近一个月的全部', /^\d{4}-\d\d，[\d,]+ 条/.test(cap) && card.startsWith('全部') && !(await page.$('.duo .sheet tr[aria-selected="true"]')), cap.slice(0, 30))
    // 7 数据质量：搜一个数找到它那张表，点开看最近去取，下载的就是列出来的那几行
    await page.goto(base + '#/quality', { waitUntil: 'networkidle' })
    await page.waitForSelector('.dq:not([aria-busy]) .dq-row', { timeout: 60000 })
    const whole = await page.$$eval('.dq-row', x => x.length)
    await page.fill('#dq-q', '市盈率')
    const hit = page.locator(`.dq-row[data-id="${pe.table}"]`)
    await page.waitForFunction(n => document.querySelectorAll('.dq-row').length < n, whole, { timeout: 15000 })
    step('数据质量：搜「市盈率」找到它那张表', await hit.isVisible() && page.url().includes('#/quality?q='), `${whole} 张里列出 ${await page.$$eval('.dq-row', x => x.length)} 张`)
    await hit.locator('.dq-open').press('Enter')
    await page.waitForSelector('.dq-in:not([aria-busy]) .dq-visits', { timeout: 30000 })
    step('数据质量：点开一行', (await page.$$eval('.dq-checks li', x => x.length)) > 0, (await hit.locator('.dq-fetched').innerText()).replace(/\s+/g, ' '))
    await shot('5-数据质量.png')
    const listed = await page.$$eval('.dq-row', x => x.length)
    const [total] = await Promise.all([page.waitForEvent('download', { timeout: 30000 }), page.click('.dq-end .btn')])
    await total.saveAs(join(dir, '5-数据质量.csv'))
    const kept2 = readFileSync(join(dir, '5-数据质量.csv'), 'utf8').split(/\r?\n/).filter(Boolean).length - 1
    step('数据质量：下载的就是列出来的', kept2 === listed, `${kept2} 行`)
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
