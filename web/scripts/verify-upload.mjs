/**
 * 功能验收：走界面传一份文件，看异步上传链路是不是完整。
 *
 * 要验的是三件事：提交后立刻返回（不阻塞）、"后台入库中"那块出现、
 * 跑完之后文档列表里真的多了这一份。
 *
 * 用法：node scripts/verify-upload.mjs
 */
import puppeteer from 'puppeteer-core'
import { writeFileSync } from 'node:fs'

const EDGE = 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'
const BASE = process.env.APP_URL || 'http://127.0.0.1:8000/'
const TMP = 'C:/Users/彭先生/AppData/Local/Temp/upload-check.md'

writeFileSync(TMP, `# 异步入库验收文档

## 第1章

ADXL345 是一款三轴加速度计，通过 SPI 或 I2C 接口读取数据，
量程可选 ±2g 到 ±16g，内置 FIFO 可以缓解主控的读取压力。

## 第2章

本段专为验证异步上传链路而生成，包含 ADXL345 这个专有名词。
`, 'utf-8')

const b = await puppeteer.launch({ executablePath: EDGE, headless: 'new' })
const p = await b.newPage()
await p.setViewport({ width: 1440, height: 1000 })
p.on('pageerror', e => console.log('  [pageerror]', e.message))
await p.goto(BASE, { waitUntil: 'networkidle2' })
await new Promise(r => setTimeout(r, 900))

// 切到文档库（侧栏第 5 项）
await p.evaluate(() => document.querySelectorAll('nav button')[4].click())
await new Promise(r => setTimeout(r, 600))

const before = await p.evaluate(() => document.querySelectorAll('.doc').length)
console.log(`上传前列表里可见文档: ${before} 条`)

const input = await p.$('input[type=file]')
await input.uploadFile(TMP)

// 提交后应立刻出现提示；不等入库完成
await new Promise(r => setTimeout(r, 2500))
const early = await p.evaluate(() => ({
  notice: document.querySelector('.notice')?.textContent.trim() || '',
  jobsTitle: document.querySelector('.jobs h2')?.textContent.trim() || '',
  jobNames: [...document.querySelectorAll('.jobs .jname')].map(x => x.textContent.trim()),
}))
console.log(`\n提交后（2.5s）：`)
console.log(`  提示     : ${early.notice}`)
console.log(`  后台任务 : ${early.jobsTitle || '（无）'}`)
console.log(`  任务文件 : ${early.jobNames.join(', ') || '（无）'}`)

// 等它跑完
console.log('\n等 worker 处理…')
await new Promise(r => setTimeout(r, 40000))
const late = await p.evaluate(() => ({
  notice: document.querySelector('.notice')?.textContent.trim() || '',
  jobsTitle: document.querySelector('.jobs h2')?.textContent.trim() || '',
  stats: [...document.querySelectorAll('.stats span')].map(x => x.textContent.trim()),
  first: document.querySelector('.doc .name')?.textContent.trim() || '',
}))
console.log(`\n跑完：`)
console.log(`  提示     : ${late.notice}`)
console.log(`  后台任务 : ${late.jobsTitle || '（已清空 ✓）'}`)
console.log(`  统计     : ${late.stats.join(' / ')}`)
console.log(`  列表首条 : ${late.first}`)

await p.screenshot({ path: '.impeccable/peek/08-upload.png' })
await b.close()
