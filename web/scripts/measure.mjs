/**
 * 量化检查：把「看起来对不对」变成「读出来的数」。
 * 用法：node scripts/measure.mjs
 */
import puppeteer from 'puppeteer-core'

const EDGE = 'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe'
const BASE = process.env.APP_URL || 'http://127.0.0.1:8000/'

const browser = await puppeteer.launch({ executablePath: EDGE, headless: 'new', args: ['--no-sandbox'] })
const page = await browser.newPage()
await page.goto(BASE, { waitUntil: 'networkidle2', timeout: 60000 })
await page.evaluate(() => document.fonts.ready)
await new Promise(r => setTimeout(r, 800))

async function probe(w, h) {
  await page.setViewport({ width: w, height: h })
  await new Promise(r => setTimeout(r, 400))
  return page.evaluate(() => {
    const out = { overflowX: null, offenders: [], fonts: null, measure: null, contrast: [] }

    // 横向溢出：整页
    out.overflowX = document.documentElement.scrollWidth - document.documentElement.clientWidth
    for (const el of document.querySelectorAll('*')) {
      // 装饰元素（光晕那类）本来就**故意**部分移出视口，用来做"从边缘渗进来"的效果，
      // 容器又是 overflow:hidden，它不造成任何可滚动的溢出。
      // aria-hidden="true" 正是"这东西对用户没有语义"的标记，拿它来排除最准。
      if (el.getAttribute('aria-hidden') === 'true') continue
      const r = el.getBoundingClientRect()
      if (r.width > 0 && r.right > window.innerWidth + 1) {
        out.offenders.push(`${el.tagName}.${el.className}`.slice(0, 70))
      }
    }
    out.offenders = [...new Set(out.offenders)].slice(0, 8)

    // 字体**是不是真的在渲染**。
    //
    // 这里前后试错过两次，都值得记下来：
    //  ① 原先只读 body.fontFamily 的第一项——那是 CSS 里的**声明**，
    //     不是实际用的字体。声明写着 Inter、字体根本没装也照样报「Inter」，
    //     于是它永远发现不了"静默回落"这件它声称要查的事。
    //  ② 改用 document.fonts.check() 也不行——**它对不存在的字体名同样返回 true**
    //     （该 API 只追踪 @font-face 声明过的字体，系统字体和不存在的一律算"可用"）。
    //
    // 真正可靠的办法是量：同一段文字，用「目标字体 + 回落字体」和「只用回落字体」
    // 各渲染一次，宽度不一样才说明目标字体真的在起作用。
    const rendersActually = (family, fallback) => {
      const span = document.createElement('span')
      span.style.cssText =
        'position:absolute;visibility:hidden;white-space:nowrap;font-size:48px'
      span.textContent = 'mmmmmmmmmmlliWWWWiiii'
      document.body.appendChild(span)
      span.style.fontFamily = fallback
      const a = span.offsetWidth
      span.style.fontFamily = `"${family}", ${fallback}`
      const b = span.offsetWidth
      span.remove()
      return a !== b
    }

    const body = getComputedStyle(document.body)
    const declared = body.fontFamily.split(',')[0].replace(/["']/g, '').trim()
    out.fonts = {
      family: declared,
      size: body.fontSize,
      loaded: rendersActually(declared, 'monospace'),
    }

    // 正文行宽
    const lead = document.querySelector('.lead') || document.querySelector('.body')
    if (lead) {
      const r = lead.getBoundingClientRect()
      out.measure = { w: Math.round(r.width), fs: getComputedStyle(lead).fontSize }
    }
    return out
  })
}

for (const [w, h] of [[1440, 900], [1280, 800], [390, 844]]) {
  const r = await probe(w, h)
  console.log(`\n=== ${w}×${h} ===`)
  console.log('横向溢出:', r.overflowX === 0 ? '无' : r.overflowX + 'px')
  if (r.offenders.length) console.log('越界元素:', r.offenders.join(' | '))
  console.log(
    '正文字体:',
    r.fonts.family,
    r.fonts.size,
    r.fonts.loaded ? '（已加载 ✓）' : '（⚠ 未加载，实际在回落系统字体）',
  )
  if (r.measure) console.log('正文行宽:', r.measure.w + 'px @', r.measure.fs)
}

await browser.close()
