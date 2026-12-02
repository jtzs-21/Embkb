/**
 * 功能验收：真提一个问题，看回答、引用、面板三者是不是都对。
 *
 * 用法：node scripts/verify-answer.mjs ["问题"] [输出png]
 */
import { mkdirSync } from 'node:fs'
import { dirname } from 'node:path'
import puppeteer from 'puppeteer-core'

const EDGE = 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'
const BASE = process.env.APP_URL || 'http://127.0.0.1:8000/'
const QUESTION = process.argv[2] || 'STM32F103 的 CAN 波特率怎么配置？'
const OUT = process.argv[3] || '.impeccable/peek/answered.png'
const WAIT_MS = Number(process.env.WAIT_MS || 45000)

mkdirSync(dirname(OUT), { recursive: true })

const browser = await puppeteer.launch({ executablePath: EDGE, headless: 'new' })
const page = await browser.newPage()
await page.setViewport({ width: 1440, height: 1000 })
page.on('pageerror', (e) => console.log('  [pageerror]', e.message))

await page.goto(BASE, { waitUntil: 'networkidle2' })
await new Promise((r) => setTimeout(r, 900))

await page.type('textarea', QUESTION)
await page.keyboard.press('Enter')
console.log(`已提问：${QUESTION}\n等待回答（最多 ${WAIT_MS / 1000}s）…`)

// 生成中先看一眼：思考轨迹应该在
await new Promise((r) => setTimeout(r, 2500))
const during = await page.evaluate(() => ({
  thinking: !!document.querySelector('.thinking'),
  dots: document.querySelectorAll('.thinking .dots i').length,
  traceLines: [...document.querySelectorAll('.thinking .line .name')].map(e => e.textContent.trim()),
}))
console.log(`\n生成中：思考轨迹=${during.thinking}  跳点=${during.dots} 个  已列步骤=${during.traceLines.join(' → ') || '（还没有）'}`)

await new Promise((r) => setTimeout(r, WAIT_MS))

const r = await page.evaluate(() => ({
  errors: [...document.querySelectorAll('.err')].map(e => e.textContent.trim()),
  answer: document.querySelector('.body')?.textContent.trim() || '',
  citations: [...document.querySelectorAll('.refs .source')].map(s => ({
    file: s.querySelector('.file')?.textContent.trim() || '',
    score: s.querySelector('.score')?.textContent.trim() || '',
  })),
  panel: {
    steps: [...document.querySelectorAll('.panel .steps .name')].map(e => e.textContent.trim()),
    readouts: [...document.querySelectorAll('.panel .steps .readout')].map(e => e.textContent.trim()),
    confidence: document.querySelector('.panel .ring strong')?.textContent.trim() || '',
    confLabel: document.querySelector('.panel .conf-copy p')?.textContent.trim() || '',
    sources: [...document.querySelectorAll('.panel .src strong')].map(e => e.textContent.trim()),
  },
}))

console.log('\n──────── 结果 ────────')
console.log(`错误      : ${r.errors.length ? r.errors.join(' / ') : '无'}`)
console.log(`回答长度  : ${r.answer.length} 字`)
console.log(`回答开头  : ${r.answer.slice(0, 70)}…`)
console.log(`\n引用 ${r.citations.length} 条：`)
r.citations.forEach(c => console.log(`   ${c.score.padStart(14)}  ${c.file}`))
console.log(`\n右侧面板：`)
console.log(`   步骤     : ${r.panel.steps.join(' → ')}`)
console.log(`   读数     : ${r.panel.readouts.join(' | ')}`)
console.log(`   置信度   : ${r.panel.confidence}  （${r.panel.confLabel}）`)
console.log(`   来源     : ${r.panel.sources.join(', ')}`)

const ok = r.errors.length === 0 && r.answer.length >= 40
console.log(`\n判定：${ok ? '✓ 回答有效' : '✗ 无效，不存图'}`)
if (ok) await page.screenshot({ path: OUT })

await browser.close()
process.exit(ok ? 0 : 1)
