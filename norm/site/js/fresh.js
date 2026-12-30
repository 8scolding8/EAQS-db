// 页面一直开着，数据库在后面更新了：自己发现，自己换上，不用人去刷新。
// 只比总目录里「这份站点数据是照哪次状态生成的」（generated_from.status_utc）；总目录是重建看板的最后一步才写的，它变了就是全换好了。

export const EVERY = 10 * 60e3      // 多久去看一次；切回这个标签页也看一次
export const UNTOUCHED = 10 * 60e3  // 这么久没人动过这一页，就直接换；有人在用就只提醒，不打断
const SOON = 60e3                   // 两次之间最少隔这么久

export const stampOf = index => index?.generated_from?.status_utc ?? null

/**
 * @param {{ look: () => Promise<object>, was: string|null, offer: (index: object) => void, swap: () => void, now?: () => number }} o
 *   look 去读最新的总目录；was 是这一页打开时的那份；offer 有新的了、有人在用，告诉他；swap 换上（刷新）。
 * 返回 { look, touch }：look 是到点了或切回来时叫的，touch 是人动了一下。
 */
export function createFresh({ look, was, offer, swap, now = Date.now }) {
  let touched = now(), asked = now(), found = null
  const settle = () => { if (found) now() - touched >= UNTOUCHED ? swap() : offer(found) }
  return {
    touch() { touched = now() },
    async look(force = false) {
      if (found) return settle()
      if (!was || !force && now() - asked < SOON) return
      asked = now()
      // 读不到（服务在重启、断网）就等下一次，不吵人
      const index = await look().catch(() => null), stamp = stampOf(index)
      if (stamp && stamp !== was) { found = index; settle() }
    },
  }
}
