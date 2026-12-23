// 鼠标在一行数上停住半秒，或者键盘走到这一行，浮出一句说明：这个数是什么、哪天的、和上一次比。
import { el } from './ui.js'
import { hintOf } from './pieces.js'

const mouse = matchMedia('(hover: hover) and (pointer: fine)')

export function createHints() {
  const box = el('div', { class: 'peek', id: 'peek', role: 'tooltip', hidden: true })
  document.body.append(box)
  let at = null, timer = 0
  const hide = () => {
    clearTimeout(timer)
    at?.removeAttribute('aria-describedby')
    at = null
    box.classList.remove('on')
    box.hidden = true
  }
  const show = node => {
    const say = node.isConnected ? hintOf(node) : null
    if (!say) return hide()
    const [title, ...rest] = say
    box.replaceChildren(el('b', {}, title), ...rest.filter(Boolean).map(x => el('span', {}, x)))
    box.hidden = false
    // 放在这一行的旁边：往下接着看的几行不能被盖住。右边放不下放左边，两边都放不下才放上面或下面
    const r = node.getBoundingClientRect(), w = box.offsetWidth, h = box.offsetHeight, wide = document.documentElement.clientWidth
    const side = r.right + 12 + w <= wide - 8 ? r.right + 12 : r.left - 12 - w >= 8 ? r.left - 12 - w : null
    box.style.left = `${side ?? Math.max(8, Math.min(r.left, wide - w - 8))}px`
    box.style.top = `${side !== null ? Math.max(8, Math.min(r.top - 6, innerHeight - h - 8)) : r.bottom + 8 + h > innerHeight ? r.top - h - 6 : r.bottom + 6}px`
    node.setAttribute('aria-describedby', 'peek')
    requestAnimationFrame(() => box.classList.add('on'))
  }
  const want = (node, wait) => {
    if (node === at) return
    // 每一行都要停够半秒才说：鼠标扫过去的时候，不许有东西一路跟着跳出来
    hide()
    if (!node) return
    at = node
    timer = setTimeout(() => show(node), wait)
  }
  document.addEventListener('pointerover', e => { if (e.pointerType === 'mouse' && mouse.matches) want(e.target.closest?.('a.row, [data-hint]') ?? null, 520) })
  document.addEventListener('focusin', e => want(e.target.matches?.('a.row:focus-visible') ? e.target : null, 200))
  document.addEventListener('pointerdown', hide)
  document.addEventListener('keydown', e => { if (e.key === 'Escape') hide() })
  addEventListener('scroll', hide, { passive: true })
  addEventListener('hashchange', hide)
}
