/**
 * 快速预览：给当前界面拍几张图，用来肉眼验收视觉改动。
 *
 * 和 shoot.mjs 的区别：shoot 是「证据采集」，会对每个视图都拍、还带断言；
 * 这个是「看一眼」，只拍默认视图的深浅两套 + 窄屏，快。
 *
 * 用法：node scripts/peek.mjs [输出目录]
 */
import { mkdirSync, existsSync } from 'node:fs'
import { resolve } from 'node:path'
import puppeteer from 'puppeteer-core'

const EDGE = 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'
const BASE = process.env.APP_URL || 'http://127.0.0.1:8000/'
const OUT = resolve(process.argv[2] || '.impeccable/peek')

if (!existsSync(EDGE)) {
  console.error(`找不到浏览器：${EDGE}`)
  process.exit(1)
}
mkdirSync(OUT, { recursive: true })

const browser = await puppeteer.launch({ executablePath: EDGE, headless: 'new' })
const page = await browser.newPage()
page.on('console', (m) => m.type() === 'error' && console.log('  [console]', m.text()))
page.on('pageerror', (e) => console.log('  [pageerror]', e.message))

async function shot(name, w, h) {
  await page.setViewport({ width: w, height: h, deviceScaleFactor: 1 })
  await new Promise((r) => setTimeout(r, 700))
  await page.screenshot({ path: `${OUT}/${name}.png` })
  console.log(`  ${name}.png  ${w}×${h}`)
}

await page.goto(BASE, { waitUntil: 'networkidle2' })
await new Promise((r) => setTimeout(r, 900))

console.log('拍图：')
await shot('01-dark-desktop', 1440, 900)
await shot('02-dark-mobile', 390, 844)
await shot('03-dark-tablet', 800, 900)

// 切浅色
await page.setViewport({ width: 1440, height: 900 })
await page.evaluate(() => {
  document.querySelector('.theme-toggle')?.click()
})
await new Promise((r) => setTimeout(r, 600))
const theme = await page.evaluate(() => document.documentElement.dataset.theme)
console.log(`  主题已切到：${theme}`)
await shot('04-light-desktop', 1440, 900)
await shot('05-light-mobile', 390, 844)

// 回深色，逐个视图拍一遍（五个入口按侧栏顺序）
await page.setViewport({ width: 1440, height: 900 })
await page.evaluate(() => document.querySelector('.theme-toggle')?.click())
await new Promise((r) => setTimeout(r, 400))

const VIEW_NAMES = ['kb', 'chat', 'agent', 'debug', 'documents']
for (const [i, name] of VIEW_NAMES.entries()) {
  await page.evaluate((x) => document.querySelectorAll('nav button')[x]?.click(), i)
  await new Promise((r) => setTimeout(r, 700))
  await shot(`1${i}-view-${name}`, 1440, 900)
}

await browser.close()
console.log(`\n输出目录：${OUT}`)
