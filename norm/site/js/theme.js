// 深色 / 浅色：在样式生效前定下来，免得先闪一下另一种颜色（所以是普通脚本，放在 head 里）。
// 默认深色，与姊妹网站（A 股市场状态看板）一致；浅色给投影、打印和亮的办公室用，选了记在本机。
(function () {
  var v = null
  try { v = localStorage.getItem('eaqs-theme') } catch (e) { /* 存不了就每次用默认 */ }
  document.documentElement.dataset.theme = v === 'day' ? 'day' : 'night'
})()
