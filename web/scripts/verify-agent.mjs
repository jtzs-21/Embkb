/**
 * Agent 视图的步骤时间线。
 *
 * Agent 那条路原先**一条步骤帧都不推**——模型在调工具、调了几次、查到了什么，
 * 用户全看不见，只看到字慢慢往外冒。现在它和知识库问答共用同一套时间线。
 *
 * 守三件事：
 *   ① 时间线里出现「调用…」「…完成」这些 Agent 特有的步骤（不是只有"回答"）
 *   ② 每条步骤都有图标和耗时（后端给的，不是前端猜的）
 *   ③ 「回答完成」只出现一次 —— 后端推了一条、`finishSteps` 又补一条的话
 *      会是两条，而且补的那条没有耗时
 *
 * 用法：node scripts/verify-agent.mjs
 */
import { mkdirSync } from 'node:fs'
import { resolve } from 'node:path'
import puppeteer from 'puppeteer-core'

const EDGE = 'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe'
const BASE = process.env.APP_URL || 'http://127.0.0.1:8000/'
const OUT = resolve('.impeccable/review')
mkdirSync(OUT, { recursive: true })

const QUESTION = 'STM32F103 的 CAN 波特率怎么配置？'

const browser = await puppeteer.launch({
  executablePath: EDGE,
  headless: 'new',
  args: ['--no-sandbox', '--force-color-profile=srgb'],
})
const page = await browser.newPage()
await page.setViewport({ width: 1440, height: 1000 })

const errors = []
page.on('console', m => m.type() === 'error' && errors.push(m.text()))
page.on('pageerror', e => errors.push(e.message))

const settle = ms => new Promise(r => setTimeout(r, ms))

/**
 * Agent 视图的步骤**不在侧栏那个面板里**（`.run-steps` 是知识库视图的
 * 「知识脉络」侧栏，Agent 视图不渲染它）。它在消息里的思考轨迹
 * `.thinking-trace-line`。所以这里两个都抓，谁有算谁——顺带能看出
 * 到底哪个容器是活的。
 */
const state = () =>
  page.evaluate(() => {
    const txt = el => el?.textContent?.replace(/\s+/g, ' ').trim() ?? ''
    const bots = [...document.querySelectorAll('.message.bot-message')]
    const fromSidebar = [...document.querySelectorAll('.run-steps li')].map(li => ({
      icon: txt(li.querySelector('.run-step-icon')),
      label: txt(li.querySelector('.run-step-label')),
      detail: txt(li.querySelector('.run-step-detail')),
      time: txt(li.querySelector('.run-step-time')),
    }))
    const fromMessage = [...document.querySelectorAll('.thinking-trace-line')].map(li => ({
      icon: txt(li.querySelector('.thinking-trace-icon')),
      label: txt(li.querySelector('.thinking-trace-label')),
      detail: txt(li.querySelector('.thinking-trace-detail')),
      time: txt(li.querySelector('.thinking-trace-time')),
    }))
    return {
      bots: bots.length,
      steps: fromMessage.length ? fromMessage : fromSidebar,
      which: fromMessage.length ? 'message' : fromSidebar.length ? 'sidebar' : 'none',
      body: txt(bots[bots.length - 1]?.querySelector('.message-content:not(.thinking-content)')),
      // Agent 的回答原先一个引用都没有——工具命中的片段从没带出图。
      // 现在带回来了，这一栏该有东西。
      refs: document.querySelectorAll('.references-list .source-item').length,
      refsSection: !!document.querySelector('.references-section'),
      // 「检索过程」折叠块里的文字。要看它有没有把"字段缺失"说成"没触发"。
      trace: txt(document.querySelector('.reasoning-content')),
      // 引用列表当前呈现的顺序（用来验它有没有按重排分降序排）
      scores: [...document.querySelectorAll('.references-list .source-item')]
        .map(li => txt(li.querySelector('.source-meta-line')))
        .map(s => {
          const m = s.match(/0\.\d+|1\.0/)
          return m ? parseFloat(m[0]) : null
        }),
    }
  })

const failures = []
const check = (ok, desc) => {
  console.log(`  [${ok ? '✓' : '✗'}] ${desc}`)
  if (!ok) failures.push(desc)
}

await page.goto(BASE, { waitUntil: 'networkidle2', timeout: 60000 })
await settle(1500)

// 切到 Agent 视图
const switched = await page.evaluate(() => {
  const b = [...document.querySelectorAll('.sidebar-nav .nav-btn')].find(x =>
    x.textContent?.includes('Agent'),
  )
  if (!b) return false
  b.click()
  return true
})
if (!switched) console.error('⚠️ 侧栏里找不到「Agent」入口')
await settle(800)

await page.type('.chat-input-textarea', QUESTION, { delay: 8 })
await page.keyboard.press('Enter')

// 边跑边采样：思考轨迹在答案出来之后就不渲染了，跑完再看会永远是空的
const busy = () => page.evaluate(() => !!document.querySelector('.stop-btn'))
let best = []
let started = false
for (let i = 0; i < 60; i++) {
  if (await busy()) { started = true; break }
  await settle(100)
}
for (let i = 0; i < 1200; i++) {
  const st = await state()
  if (st.steps.length > best.length) best = st.steps
  if (started && !(await busy())) break
  await settle(200)
}
await settle(800)
const final = await state()

console.log(`步骤时间线（来自 ${final.which}）：`)
for (const s of best) console.log(`  ${s.icon} ${s.label}  |  ${s.detail}  |  ${s.time}`)
console.log(`\n正文: ${final.body.slice(0, 80)}`)
console.log(
  `DOM 诊断: run-steps=${await page.evaluate(() => document.querySelectorAll('.run-steps li').length)}` +
    ` thinking-trace-line=${await page.evaluate(() => document.querySelectorAll('.thinking-trace-line').length)}` +
    ` 侧栏面板=${await page.evaluate(() => document.querySelectorAll('.context-card').length)}`,
)

console.log('\n—— 判据 ——')
check(final.bots === 1, `① 留下了一条消息（bots=${final.bots}）`)
check(final.body.length > 30, `② 有正文（${final.body.length} 字）`)
check(best.length > 0, `③ 有步骤时间线（${best.length} 条）`)
check(
  best.some(s => s.label.includes('调用') || s.label.includes('思考')),
  '④ 报了 Agent 特有的步骤（思考 / 调用工具）',
)
check(
  best.some(s => s.label.includes('完成') && !s.label.includes('回答')),
  '⑤ 报了工具完成',
)
check(
  best.every(s => s.icon),
  `⑥ 每条步骤都有图标（${best.filter(s => s.icon).length}/${best.length}）`,
)
check(
  best.some(s => s.time),
  `⑦ 步骤带耗时（${best.filter(s => s.time).length}/${best.length} 条有）`,
)
check(
  best.filter(s => s.label === '回答完成').length === 1,
  `⑧ 「回答完成」只出现一次（实际 ${best.filter(s => s.label === '回答完成').length} 次）`,
)
// 引用：Agent 调知识库工具命中的片段要回填到消息里。
// **没有对照组就不要断言"引用为空"**——这里断言它"有"，而"有"是骗不了人的。
check(final.refsSection, '⑨ 消息里渲染出了「引用来源」')
check(final.refs > 0, `⑩ 引用条目非空（${final.refs} 条）——Agent 的回答现在可溯源了`)
// ⑪ 模型调工具前那句"我先去查一下知识库"不能出现在正文里。
// 它是英文的（模型的自言自语），而且更要命的是它一到就把 `isThinking`
// 打成 false，消息里的时间线当场消失——工具那几步全在这之后，等于看不到。
// 判据用"正文开头有没有英文句子"：回答是中文的，出现英文短句基本就是它。
const head = final.body.slice(0, 120)
check(
  !/^\s*(I'|I |Let me|Sure|Okay)/i.test(head),
  `⑪ 正文开头不是模型的英文自言自语（${JSON.stringify(head.slice(0, 40))}）`,
)
// ⑫ 「检索过程」块里必须有**检索读数**，不能只剩引用列表。
//
// 原先这里断言的是"过程块不许和步骤栏矛盾"，但那条**不成立**：模型会并发发
// 多个检索，trace 存的是最后一轮的读数，而步骤栏是所有轮的合集——某一轮
// 合并了、另一轮没合并时，两边说法不同是**事实**，不是 bug。写成断言会时红时绿。
//
// 真正要守的是那个真出过的问题：Agent 那条路压根没把 trace 带出来，于是
// 组件里 `v-else` 的兜底凭空写了一句"合并：本轮没有触发"。现在只要过程块里
// 出现"合并"字样，就说明字段**在**（无论它渲染的是"合并轮次：N"还是那句兜底）
// ——而字段不在时，两句话都不会出现。
check(
  /召回|合并|重排/.test(final.trace),
  `⑫ 「检索过程」块里有检索读数（${final.trace.slice(0, 60) || '空'}）`,
)
// ⑬ 引用按重排分降序。多轮检索的命中是首尾相接拼起来的，第 1 轮的第 1 名
// 会排在第 2 轮的第 1 名前面 —— 不全局排序的话，列表里就会出现
// 0.707 排在 0.959 上面这种读起来像坏了的顺序。
const sc = final.scores.filter(x => x != null)
const sorted = sc.every((v, i) => i === 0 || sc[i - 1] >= v)
check(
  sc.length < 2 || sorted,
  `⑬ 引用按重排分降序（${sc.join(' ≥ ')}）`,
)

await page.screenshot({ path: resolve(OUT, 'agent-steps.png') })
await browser.close()

if (errors.length) {
  console.error(`\n⚠️ 控制台报错 ${errors.length} 条：`, errors.slice(0, 5))
  failures.push('控制台报错')
} else {
  console.log('\n✓ 无控制台报错')
}
if (failures.length) {
  console.error(`\n✗ ${failures.length} 条判据没过：`)
  for (const f of failures) console.error(`   · ${f}`)
  process.exitCode = 1
} else {
  console.log('\n✓ 全部判据通过')
}
