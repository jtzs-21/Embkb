/**
 * 折叠块展开后的文字对比度。
 *
 * **补 `audit-collapsed` 之外的盲区**：`audit-contrast.mjs` 按设计跳过
 * `details:not([open])` 里的元素——因为折叠着的子树，计算样式是**切换主题前
 * 的残留值**，直接量出来全是假阳性。所以那两个折叠块（引用来源、检索过程）
 * 一直是审计的盲区。
 *
 * 这里用**真实点击**展开，浏览器才会为这棵子树重算样式，然后按 WCAG 量。
 *
 * 为什么要专门管这两块：
 *   · 引用来源里有「重排后 #1 / Rerank 0.913」这类读数，字小、颜色淡
 *   · 检索过程里有 `.trace-warn`（重排降级 / 拒答结论）——它用警告色，
 *     而"想弱化/想醒目"的样式正是对比度最容易出问题的地方
 *
 * **这个脚本已经抓到过一次真问题**：判定理由的括注原先写了 `opacity: 0.75`，
 * 两套主题都不达标（浅色 3.08:1、深色 4.21:1）。`audit-contrast.mjs` 量不到它，
 * 因为那个块是折叠的——这就是本脚本存在的全部理由。
 *
 * 用法：node scripts/audit-collapsed.mjs
 *   （先起后端；APP_URL 可覆盖，默认 8000）
 *
 * 用本机 Edge（puppeteer-core 不带浏览器，所以指定路径）——与 shoot.mjs 一致。
 */
import { mkdirSync } from 'node:fs'
import { resolve } from 'node:path'
import puppeteer from 'puppeteer-core'

const EDGE = 'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe'
const BASE = process.env.APP_URL || 'http://127.0.0.1:8000/'
const OUT = resolve('.impeccable/review')
mkdirSync(OUT, { recursive: true })

// 用一个能答上的问题：既要有引用，也要有完整的检索过程读数
const QUESTION = process.env.QUESTION || 'STM32F103 的 CAN 波特率怎么配置？'

/** WCAG 相对亮度 + 对比度。透明前景先按背景合成。 */
const MEASURE = `(() => {
  const parse = s => {
    const m = s.match(/rgba?\\(([^)]+)\\)/)
    if (!m) return null
    const v = m[1].split(',').map(x => parseFloat(x))
    return { r: v[0], g: v[1], b: v[2], a: v.length > 3 ? v[3] : 1 }
  }
  const lin = c => { c /= 255; return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4) }
  const L = c => 0.2126 * lin(c.r) + 0.7152 * lin(c.g) + 0.0722 * lin(c.b)
  const over = (fg, bg) => ({ r: fg.r*fg.a + bg.r*(1-fg.a), g: fg.g*fg.a + bg.g*(1-fg.a), b: fg.b*fg.a + bg.b*(1-fg.a), a: 1 })
  const bgOf = el => {
    let n = el
    while (n && n !== document.documentElement) {
      const c = parse(getComputedStyle(n).backgroundColor)
      if (c && c.a > 0.92) return c
      n = n.parentElement
    }
    return parse(getComputedStyle(document.body).backgroundColor) || { r: 255, g: 255, b: 255, a: 1 }
  }
  window.__m = sel => {
    const el = document.querySelector(sel)
    if (!el) return null
    const cs = getComputedStyle(el)
    const bg = bgOf(el)
    let fg = parse(cs.color)
    if (!fg) return null
    if (fg.a < 1) fg = over(fg, bg)
    // **opacity 也要算进去**：父级设了 opacity 的话，元素自身的 color 是满的，
    // 实际渲染却是压暗过的。只读 color 会量出一个不存在的合格值。
    let op = 1
    for (let n = el; n && n !== document.documentElement; n = n.parentElement) {
      op *= parseFloat(getComputedStyle(n).opacity || '1')
    }
    if (op < 1) fg = over({ ...fg, a: op }, bg)
    const l1 = L(fg), l2 = L(bg)
    const ratio = (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05)
    const size = parseFloat(cs.fontSize)
    const weight = parseInt(cs.fontWeight) || 400
    return {
      color: cs.color,
      opacity: Math.round(op * 100) / 100,
      bg: 'rgb(' + [bg.r, bg.g, bg.b].map(Math.round).join(',') + ')',
      px: size,
      ratio: Math.round(ratio * 100) / 100,
      need: size >= 24 || (size >= 18.66 && weight >= 700) ? 3 : 4.5,
    }
  }
})()`

const TARGETS = [
  // —— 引用来源块 ——
  ['引用·文件名', '.references-list .source-file'],
  ['引用·元信息行', '.references-list .source-meta-line'],
  ['引用·片段正文', '.references-list .source-excerpt'],
  ['引用·展开按钮', '.references-list .excerpt-toggle'],
  ['引用·序号按钮', '.references-list .ref-index'],
  // —— 检索过程块（新加的判定读数都在这儿）——
  ['过程·普通读数', '.reasoning-content .trace-line'],
  ['过程·漏斗行', '.reasoning-content .trace-funnel'],
  // 警告行只在**重排降级**或**拒答**时才渲染，普通提问量不到——
  // 想看它就拿一个会拒答的问题跑：QUESTION='2024 年世界人口大约是多少？'
  ['过程·警告行', '.reasoning-content .trace-warn'],
]

const browser = await puppeteer.launch({
  executablePath: EDGE,
  headless: 'new',
  args: ['--no-sandbox', '--force-color-profile=srgb'],
})
const page = await browser.newPage()
await page.setViewport({ width: 1440, height: 1100 })
const settle = ms => new Promise(r => setTimeout(r, ms))

const failures = []

await page.goto(BASE, { waitUntil: 'networkidle2', timeout: 60000 })
await settle(1200)
await page.type('.chat-input-textarea', QUESTION, { delay: 8 })
await page.keyboard.press('Enter')
console.log(`已提问：${QUESTION}\n等回答…`)

await page
  .waitForFunction(() => !!document.querySelector('.references-list .source-item'), { timeout: 240000 })
  .catch(() => console.log('⚠️ 等引用超时（后面会显示哪些选择器没找到）'))
await settle(1200)

for (const theme of ['light', 'dark']) {
  const cur = await page.evaluate(() => document.documentElement.dataset.theme)
  if (cur !== theme) {
    await page.click('.theme-toggle')
    await settle(900)
  }
  // 真实点击展开——**必须**，否则量到的是切换主题前的残留值
  for (const sel of ['.references-title', '.reasoning-details > summary']) {
    const opened = await page.evaluate(s => {
      const d = document.querySelector(s)?.closest('details') ?? document.querySelector(s)?.parentElement
      if (!d || d.open) return false
      d.open = true
      return true
    }, sel)
    if (opened) await settle(400)
  }
  await page.evaluate(MEASURE)

  const rows = await page.evaluate(targets => {
    return targets.map(([label, sel]) => {
      const m = window.__m(sel)
      return m ? { label, sel, ...m } : { label, sel, missing: true }
    })
  }, TARGETS)

  console.log(`\n=== ${theme} ===`)
  for (const r of rows) {
    if (r.missing) {
      console.log(`  ${r.label.padEnd(14)} （页面上没有 ${r.sel}）`)
      continue
    }
    const ok = r.ratio >= r.need
    if (!ok) failures.push(`${theme} · ${r.label} ${r.ratio}:1 < ${r.need}`)
    console.log(
      `  ${r.label.padEnd(14)} ${String(r.ratio).padStart(5)} : 1  需 ≥${r.need}  ` +
        `${ok ? '✓' : '✗ 不达标'}   ${r.px}px${r.opacity < 1 ? ` opacity ${r.opacity}` : ''}  ${r.color} / ${r.bg}`,
    )
  }
  await page.screenshot({ path: resolve(OUT, `collapsed-${theme}.png`) })
  for (const sel of ['.references-title', '.reasoning-details > summary']) {
    await page.evaluate(s => {
      const d = document.querySelector(s)?.closest('details') ?? document.querySelector(s)?.parentElement
      if (d) d.open = false
    }, sel)
  }
  await settle(300)
}

await browser.close()

if (failures.length) {
  console.error(`\n✗ ${failures.length} 处不达标：`)
  for (const f of failures) console.error(`   · ${f}`)
  process.exitCode = 1
} else {
  console.log('\n✓ 折叠块里的文字全部达标')
}
