/**
 * 截图脚本：给完成度审阅产出证据。
 *
 * 用法：node scripts/shoot.mjs [--out <dir>] [--ask]
 *   --ask  额外发起一次真实提问并截图（会真实调用模型与检索，慢）
 *
 * 用本机 Edge（puppeteer-core 不带浏览器，所以指定路径）。
 *
 * 选择器跟着当前这套界面（照 SuperMew 裁剪来的）走：
 *   导航 = .sidebar-nav .nav-btn（**不是** <nav> 里任意 button）
 *   提问框 = .chat-input-textarea
 *   回答正文 = .message.bot-message .message-content
 *   报错行 = .message-error
 * 换界面时这几处要一起改，否则脚本会拍出一堆空图还以为成功。
 */
import { mkdirSync, existsSync } from 'node:fs'
import { resolve } from 'node:path'
import puppeteer from 'puppeteer-core'

const EDGE = 'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe'
const BASE = process.env.APP_URL || 'http://127.0.0.1:8000/'

const args = process.argv.slice(2)
const outIdx = args.indexOf('--out')
const OUT = resolve(outIdx !== -1 ? args[outIdx + 1] : '.impeccable/review')
const ASK = args.includes('--ask')

if (!existsSync(EDGE)) {
  console.error('找不到 Edge：' + EDGE)
  process.exit(1)
}
mkdirSync(OUT, { recursive: true })

const browser = await puppeteer.launch({
  executablePath: EDGE,
  headless: 'new',
  args: ['--no-sandbox', '--force-color-profile=srgb', '--font-render-hinting=none'],
})

const page = await browser.newPage()
const consoleErrors = []
page.on('console', m => {
  if (m.type() === 'error') {
    consoleErrors.push(m.text())
    console.log('[console error]', m.text())
  }
})
page.on('pageerror', e => {
  consoleErrors.push(e.message)
  console.log('[page error]', e.message)
})

/** 等字体就绪并让入场动画落定——带入场动画的截图会把元素拍成「缺失」 */
async function settle(ms = 700) {
  await page.evaluate(() => document.fonts.ready)
  await new Promise(r => setTimeout(r, ms))
}

async function shot(name, w, h, fullPage = false) {
  await page.setViewport({ width: w, height: h, deviceScaleFactor: 1 })
  await settle()
  const path = resolve(OUT, name)
  await page.screenshot({ path, fullPage })
  const t = await page.evaluate(() => {
    const e = document.querySelector('.chat-input-textarea')
    return e ? `${Math.round(e.getBoundingClientRect().height)}px` : '—'
  })
  console.log('✓', name, ` textarea=${t}`)
}

// 桌面：写死 1440，审阅时与 DESIGN 的栅格对照
await page.goto(BASE, { waitUntil: 'networkidle2', timeout: 60000 })
await settle(1000)

await shot('desktop.png', 1440, 900)
await shot('mobile.png', 390, 844)

/** 点侧栏某个入口。返回是否真点到了——点不到就得当场知道 */
const nav = async (label) => {
  const ok = await page.evaluate(l => {
    const btns = [...document.querySelectorAll('.sidebar-nav .nav-btn')]
    const b = btns.find(x => x.textContent?.includes(l))
    if (!b) return false
    b.click()
    return true
  }, label)
  if (!ok) console.error(`⚠️ 侧栏里找不到「${label}」这个入口`)
  await settle(500)
  return ok
}

await page.setViewport({ width: 1440, height: 900 })
for (const [file, label] of [
  ['view-kb.png', '知识库问答'],
  ['view-chat.png', '对话'],
  ['view-agent.png', 'Agent'],
  ['view-debug.png', '检索调试'],
  ['view-documents.png', '文档库'],
]) {
  if (await nav(label)) await shot(file, 1440, 900)
}

// 检索调试：必须带命中，否则分数带和排名在截图里根本看不见。
// 这一步只走检索、不调大模型，很快。
if (await nav('检索调试')) {
  await page.type('input[type=text]', 'STM32F103 CAN 波特率', { delay: 10 })
  await page.keyboard.press('Enter')
  await new Promise(r => setTimeout(r, 12000))
  await shot('view-debug-hits.png', 1440, 1100)
}

// 真实提问：拿到回答 + 引用卡片 + 知识面板点亮后的样子
if (ASK) {
  await nav('知识库问答')
  await page.type('.chat-input-textarea', 'STM32F103 的 CAN 波特率怎么配置？', { delay: 12 })
  await page.keyboard.press('Enter')
  console.log('已提交，等待回答…')
  // 热态实测约 12s（检索 + 重排 + 生成）。但服务刚起时第一次调用要加载
  // 嵌入/重排模型，会明显更慢，所以这里按冷启动留量，别按热态卡。
  await new Promise(r => setTimeout(r, 45000))

  // 截图只有在它是有效证据时才算数：把报错态或「还在转圈」存成「回答」，
  // 后面所有基于它的评审都会立在一个坏证据上。所以先验证再拍。
  //
  // 这里必须排除 .thinking-content：ThinkingTrace 的根节点也叫 .message-content，
  // 不排除的话「正在思考中…已等待 30 秒」那行会被当成正文量出 48 字，
  // 校验通过、拍下张还在加载的图——校验器本身就成了假证据的来源。
  const state = await page.evaluate(() => ({
    errors: document.querySelectorAll('.message-error').length,
    thinking: document.querySelectorAll('.thinking-content').length,
    len:
      document
        .querySelector('.message.bot-message .message-content:not(.thinking-content)')
        ?.textContent.trim().length ?? 0,
    sources: document.querySelectorAll('.references-list .source-item').length,
    steps: document.querySelectorAll('.run-steps li').length,
  }))
  console.log('  回答态：', JSON.stringify(state))
  if (state.errors > 0 || state.thinking > 0 || state.len < 40) {
    console.error(
      `⚠️ 回答态无效（报错 ${state.errors}、仍在思考 ${state.thinking}、正文 ${state.len} 字）。`,
    )
    console.error('   常见原因：模型侧出错（例如余额不足），或 30 秒还没跑完。跳过 answer 截图。')
  } else {
    await shot('answer.png', 1440, 1100)
    await shot('answer-mobile.png', 390, 900)
  }
}

await browser.close()
if (consoleErrors.length) {
  console.error(`\n⚠️ 控制台报错 ${consoleErrors.length} 条（见上）`)
}
console.log('完成 →', OUT)
