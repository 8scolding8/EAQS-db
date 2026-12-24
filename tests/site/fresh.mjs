// test_fresh.py 的 Node 一侧：什么时候换、什么时候只提醒。时钟是假的，不用网络；打印成 JSON。
import { createFresh, stampOf, EVERY, UNTOUCHED } from '../../site/js/fresh.js'

const out = {}
async function run(steps, { was = 'A', fail = false } = {}) {
  let t = 0, stamp = 'A', asks = 0
  const said = []
  const f = createFresh({ was, now: () => t, swap: () => said.push(`${t / 6e4} 换上`), offer: () => said.push(`${t / 6e4} 提醒`),
    look: async () => { asks++; if (fail) throw new Error('断网'); return { generated_from: { status_utc: stamp } } } })
  for (const [minutes, what] of steps) {
    t = minutes * 6e4
    if (what === '更新') stamp = 'B'
    if (what === '动') f.touch()
    if (what === '到点') await f.look(true)
    if (what === '切回来') await f.look()
  }
  return { said, asks }
}
out.when = {
  没更新: await run([[10, '到点'], [20, '到点']]),
  没人用: await run([[5, '更新'], [10, '到点']]),
  有人用: await run([[5, '更新'], [9, '动'], [10, '到点'], [15, '动'], [20, '到点'], [30, '到点']]),
  切回来: await run([[2, '更新'], [2, '动'], [3, '切回来']]),
  来回切: await run([[1, '切回来'], [1.2, '切回来'], [1.5, '切回来']]),
  断网: await run([[5, '更新'], [10, '到点']], { fail: true }),
  旧站点: await run([[5, '更新'], [10, '到点']], { was: null }),
}
out.every = [EVERY / 6e4, UNTOUCHED / 6e4]
out.stamp = [stampOf(null), stampOf({}), stampOf({ generated_from: { status_utc: 'x' } })]
console.log(JSON.stringify(out))
