/**
 * 拒答路径 + 复杂度分支的界面回归。
 *
 * 为什么单独一个脚本：`verify-answer.mjs` 验的是"正常答上"那条路。
 * **拒答是 `rag/grading.py` 接进来之后才有的界面状态**，它的判据和正常路
 * 正好相反（该有的没有、该没的没有），塞进原来那个脚本里会互相干扰。
 *
 * 守住三件事（都是"改了后端、界面静默坏掉"的类型，不报错、只是不对）：
 *   ① 时间线以 ⛔ 收尾，且**没有**「回答完成」那一步——两句挨着读是自相矛盾
 *   ② 消息还在。拒答若只推 result 帧不推 content 帧，`stores/chat.ts` 那句
 *      `if (!bot.text)` 会把整条消息删掉，用户什么都看不到
 *   ③ 引用区为空，但「召回 20 条」的检索读数还在——拒答不是崩溃
 *
 * 用法：node scripts/verify-refusal.mjs
 *   （先起好后端；APP_URL 可覆盖，默认 8000）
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

// 校准报告（eval/grading_calibration.py）里判 relevance=none 的那条：
// 3 条命中全是跑题的 → 走硬拒答
const REFUSE_Q = '2024 年世界人口大约是多少？'
// 判 complex → 转 agentic 多轮检索
const COMPLEX_Q = '对比 CAN 和 RS485 在多主场景下的取舍，该选哪个？'
// 正常答得上的简单题。**这是上面"拒答时引用为空"的对照组**：
// 不摆一条真的该有引用的，那个判据就是空的——选择器写错、引用区整个坏掉，
// 它都会照样通过。
const SIMPLE_Q = 'STM32F103 的 CAN 波特率怎么配置？'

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

/** 当前最后一条 bot 消息的状态。选择器跟着当前界面走，换界面要一起改。 */
const state = () =>
  page.evaluate(() => {
    const bots = [...document.querySelectorAll('.message.bot-message')]
    const last = bots[bots.length - 1]
    const txt = el => el?.textContent?.replace(/\s+/g, ' ').trim() ?? ''
    return {
      bots: bots.length,
      // **全局查 `.run-steps`，不从消息里查**：思考轨迹不在 `.message.bot-message`
      // 内部（那条消息的子元素只有 message-avatar / message-column），
      // 它挂在旁边那个面板上。从消息里查永远是空的。
      steps: [...document.querySelectorAll('.run-steps li')].map(li => ({
        // 类名跟着 KnowledgeContextPanel 的「检索步骤」走——**不是**
        // ThinkingTrace 的 `.thinking-trace-*`，那是消息里那条，两处不一样。
        // 写错了不会报错，只是每一列都读到空字符串。
        icon: txt(li.querySelector('.run-step-icon')),
        label: txt(li.querySelector('.run-step-label')),
        detail: txt(li.querySelector('.run-step-detail')),
        time: txt(li.querySelector('.run-step-time')),
      })),
      body: txt(last?.querySelector('.message-content:not(.thinking-content)')),
      // 引用条目的类名是 `source-item`（References.vue），**不是** reference-item。
      // 写错的话这里恒为 0，"拒答时引用为空"那条判据就永远通过——
      // 一个不可能失败的检查比没有检查更糟。
      refs: document.querySelectorAll('.references-list .source-item').length,
      refsSection: !!document.querySelector('.references-section'),
      trace: txt(last?.querySelector('.reasoning-content')),
      // 诊断用：区分「后端没给 trace」和「选择器没找到」
      hasMeta: !!last?.querySelector('.message-meta'),
      htmlLen: last?.innerHTML.length ?? 0,
      // 这条消息的直接子元素都是什么类。hasMeta=false 时靠它看
      // 到底是「没渲染」还是「渲染在别处了」
      kids: [...(last?.children ?? [])].map(el => el.className || el.tagName),
    }
  })

/**
 * 提问 → **边跑边采样** → 返回跑完后的状态（steps 取见过的最长那份）。
 *
 * 必须边跑边采：思考轨迹在 `isThinking` 变 false 之后就不渲染了，
 * 答案出来时它被正文替代。跑完再看，时间线永远是空的。
 *
 * **每次都先刷新页面**：`.run-steps` 是全局的，不刷新的话上一题的步骤会
 * 混进来；而且每题一份干净状态，出问题时不用猜是不是上一题留下的。
 */
async function askAndWait(text) {
  await page.goto(BASE, { waitUntil: 'networkidle2', timeout: 60000 })
  await settle(1200)
  await page.type('.chat-input-textarea', text, { delay: 8 })
  await page.keyboard.press('Enter')

  const busy = () => page.evaluate(() => !!document.querySelector('.stop-btn'))
  let best = []
  const sample = async () => {
    const st = await state()
    if (st.steps.length > best.length) best = st.steps
  }

  // ① 先等请求真的发出去。`.stop-btn` 是 `v-if="isViewingStreamingThread"`
  //    （= busy），所以它出现 = 在跑。
  let started = false
  for (let i = 0; i < 60; i++) {
    if (await busy()) { started = true; break }
    await settle(100)
  }

  // ② 再等它真的结束（`.stop-btn` 消失）。
  //    **不能拿"正文出现 + 步骤不再增长"当完成信号**：复杂路的正文是
  //    `ask_agentic_events` 一次性推过来的（一帧 content 装整段回答），
  //    推完之后还要再评一次证据（2~3 秒）才给收尾帧。用正文判完成会在
  //    半路就返回，最后几个步骤和 result 帧全丢——看起来就像"没渲染 trace"。
  for (let i = 0; i < 900; i++) {
    await sample()
    if (started && !(await busy())) break
    await settle(200)
  }
  // 收尾帧到达后再采一次，把最后那几步捞上
  await settle(600)
  await sample()
  return { ...(await state()), steps: best, started }
}

/** 断言行。收齐失败项，最后统一决定退出码——不要第一条就 return 掉后面的。 */
const failures = []
function check(ok, desc) {
  console.log(`  [${ok ? '✓' : '✗'}] ${desc}`)
  if (!ok) failures.push(desc)
}

// ============ 0. 对照组：正常答上的路必须**有**引用 ============
// 没有这一组，下面"拒答时引用为空"就是在真空里断言。
console.log(`\n===== 对照组（正常答上）：${SIMPLE_Q} =====`)
const s = await askAndWait(SIMPLE_Q)
console.log(`引用条数: ${s.refs}   引用区: ${s.refsSection}`)
console.log(`正文    : ${s.body.slice(0, 70)}`)
console.log('\n—— 判据 ——')
check(s.refs > 0, `⓪ 正常答上时有引用条目（${s.refs} 条）——这条成立，下面"拒答无引用"才有意义`)
check(s.refsSection, '⓪ 引用区渲染出来了')

// —— 时间线自身的两件事。都曾静默缺失，靠这条看住 ——
// ① 图标：后端的 emoji 一路推到了前端，但侧栏模板原先根本没渲染它
// ② 耗时：同上。少了它，"哪一步慢"就看不出来——而那是这条时间线的一半意义
check(
  s.steps.every(x => x.icon),
  `⓪ 每条步骤都有图标（${s.steps.filter(x => x.icon).length}/${s.steps.length}）`,
)
check(
  s.steps.some(x => x.time),
  `⓪ 步骤带耗时（${s.steps.filter(x => x.time).length}/${s.steps.length} 条有）`,
)
// ③ 「回答完成」只能有一条。后端推了一条、finishSteps 又补一条的话会是两条，
//    而且补的那条没有耗时——同一个事实说两遍，其中一遍是假的
const answerSteps = s.steps.filter(x => x.label === '回答完成')
check(answerSteps.length === 1, `⓪ 「回答完成」只出现一次（实际 ${answerSteps.length} 次）`)

// ============ 1. 硬拒答路径 ============
console.log(`\n===== 拒答路径：${REFUSE_Q} =====`)
const r = await askAndWait(REFUSE_Q)

console.log('步骤时间线：')
for (const s of r.steps) console.log(`  ${s.icon} ${s.label}  |  ${s.detail}  |  ${s.time}`)
console.log(`\n正文    : ${r.body}`)
console.log(`引用条数: ${r.refs}`)
console.log(`trace   : ${r.trace.slice(0, 140)}`)

console.log('\n—— 可证伪判据 ——')
check(r.bots === 1, `① 消息还在（bots=${r.bots}，没被空文本规则删掉）`)
check(r.body.includes('未找到'), '② 正文是拒答文案')
check(r.steps.some(s => s.label.includes('未找到可用证据')), '③ 时间线以 ⛔ 拒答收尾')
check(!r.steps.some(s => s.label.includes('回答完成')), '④ 没有「回答完成」那一步')
check(r.refs === 0 && !r.refsSection, '⑤ 引用区为空（对照组已证明这个选择器抓得到引用）')
check(/召回|简单/.test(r.trace), '⑥ 检索读数还在（拒答不等于崩溃）')

await page.screenshot({ path: resolve(OUT, 'refusal.png') })
await page.evaluate(() => {
  const d = [...document.querySelectorAll('details.reasoning-details')].pop()
  if (d) d.open = true
})
await settle(500)
await page.screenshot({ path: resolve(OUT, 'refusal-trace-open.png') })

// ============ 2. 复杂度分支 ============
console.log(`\n===== 复杂度分支：${COMPLEX_Q} =====`)
const c = await askAndWait(COMPLEX_Q)

console.log('步骤时间线：')
for (const s of c.steps) console.log(`  ${s.icon} ${s.label}  |  ${s.detail}  |  ${s.time}`)
console.log(`\n正文       : ${c.body.slice(0, 80)}`)
console.log(`引用条数   : ${c.refs}`)
console.log(`trace      : ${c.trace.slice(0, 140)}`)
console.log(`诊断       : hasMeta=${c.hasMeta} htmlLen=${c.htmlLen}`)
console.log(`子元素     : ${c.kids.join(' | ')}`)
console.log(
  `全局 .run-steps li : ${await page.evaluate(() => document.querySelectorAll('.run-steps li').length)}`,
)
console.log(
  `全局 .message-meta : ${await page.evaluate(() => document.querySelectorAll('.message-meta').length)}`,
)

console.log('\n—— 可证伪判据 ——')
check(c.steps.some(s => s.label.includes('转多轮检索')), '① 时间线里出现「复杂问题 → 转多轮检索」')
check(c.bots === 1, '② 复杂路也留下了一条完整消息（content 帧推到了）')
check(c.body.length > 30, `③ 复杂路有正文（${c.body.length} 字）`)
check(/复杂/.test(c.trace), '④ trace 里记着 complexity=complex')

await page.screenshot({ path: resolve(OUT, 'complex.png') })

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
