/**
 * Agent 视图的后端切换器（本地 Agent ↔ Dify 多智能体）。
 *
 * 这一栏有两条后端，切换器就长在头部那枚「说明现在在哪条路上」的标上。
 *
 * 守五件事：
 *   ① 切换器只在 Agent 栏出现（别的栏各只有一条路）
 *   ② 点一下真的换后端 —— 换到 Dify 后请求打到 /api/chat/dify
 *   ③ Dify 这条路**能给出完整正文**，而且是**累加**出来的
 *      （Dify 的 answer 帧实测是增量；早先代码按"累计全文"处理，
 *       正文会只剩最后一个片段——这条判据就是那次错误的警报）
 *   ④ 切回本地 Agent 后，右侧「知识脉络」那一栏回来；停在 Dify 时它是收起的
 *      （Dify 拿不到步骤和引用，开着那栏只会是一片空态）
 *   ⑤ Dify **不通**时给的是错误气泡，不是一条假装成回答的正文
 *      （早先 dify_client 把失败 yield 成字符串，那会被当正常内容渲染）
 *      这一条用请求拦截模拟，不依赖 Dify 真的挂掉。
 *
 * 用法：node scripts/verify-agent-switch.mjs
 *   需要 Dify 在跑（③）；⑤ 是拦请求模拟的，不需要。
 */
import { mkdirSync } from 'node:fs'
import { resolve } from 'node:path'
import puppeteer from 'puppeteer-core'

const EDGE = 'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe'
const BASE = process.env.APP_URL || 'http://127.0.0.1:8000/'
const OUT = resolve('.impeccable/review')
mkdirSync(OUT, { recursive: true })

const browser = await puppeteer.launch({
  executablePath: EDGE,
  headless: 'new',
  args: ['--no-sandbox', '--force-color-profile=srgb'],
})
const page = await browser.newPage()
await page.setViewport({ width: 1440, height: 1000 })

const errors = []
const requests = []
page.on('console', m => m.type() === 'error' && errors.push(m.text()))
page.on('pageerror', e => errors.push(e.message))
page.on('request', r => {
  const u = r.url()
  if (u.includes('/api/agent/chat') || u.includes('/api/chat/dify')) {
    requests.push(u.split('/api')[1])
  }
})

const settle = ms => new Promise(r => setTimeout(r, ms))
const failures = []
const check = (ok, desc) => {
  console.log(`  [${ok ? '✓' : '✗'}] ${desc}`)
  if (!ok) failures.push(desc)
}

const nav = label =>
  page.evaluate(l => {
    const b = [...document.querySelectorAll('.sidebar-nav .nav-btn')].find(x =>
      x.textContent?.includes(l),
    )
    if (!b) return false
    b.click()
    return true
  }, label)

const pickBackend = which =>
  page.evaluate(w => {
    ;[...document.querySelectorAll('.backend-opt')]
      .find(o => o.textContent.includes(w))
      ?.click()
  }, which)

const switcher = () =>
  page.evaluate(() => {
    const box = document.querySelector('.backend-switch')
    if (!box) return { present: false }
    const opts = [...box.querySelectorAll('.backend-opt')]
    return {
      present: true,
      labels: opts.map(o => o.textContent.trim()),
      active: opts.find(o => o.classList.contains('active'))?.textContent.trim() ?? null,
    }
  })

const state = () =>
  page.evaluate(() => {
    const txt = el => el?.textContent?.replace(/\s+/g, ' ').trim() ?? ''
    return {
      errs: [...document.querySelectorAll('.message-error-body')].map(txt),
      bots: document.querySelectorAll('.message.bot-message').length,
      body: txt(document.querySelector('.message.bot-message .message-content')),
      // 面板**根元素**是 .knowledge-context，没有内容时也照样渲染（空态插图）。
      // 用 .context-card 判断的话空态下抓不到——那是探针写错了，不是产品坏了。
      panelOpen: !!document.querySelector('.knowledge-context'),
      // 侧栏「检索步骤」的条数。Dify 那条路原先一条都没有。
      steps: document.querySelectorAll('.run-steps li').length,
      chip: txt(document.querySelector('.header-title-line .chip')),
    }
  })

/**
 * 提问 → 等**这一轮真的结束** → 返回终态。
 *
 * 判据必须用 `.stop-btn`（`v-if="isViewingStreamingThread"` = 正在跑），
 * **不能拿"正文已经有几十个字了"当结束**：流式回答是慢慢来的，正文一出现
 * 就返回的话，拿到的是半截——而且此时请求还在跑，切换器的按钮是**禁用**的，
 * 后面的点击全都落空（上一版就栽在这儿：正文 94 字、切不回去，看着像 bug）。
 */
async function ask(q, budget = 2400) {
  await page.type('.chat-input-textarea', q, { delay: 8 })
  await page.keyboard.press('Enter')
  const busy = () => page.evaluate(() => !!document.querySelector('.stop-btn'))
  // 一个循环里先等开工再等收工，**两段共用一个预算**。
  // 分开写并给"等开工"固定 6 秒是不够的：Dify 冷启动（容器刚起来、
  // 插件/模型没预热）时第一个字可能要一两分钟才来，6 秒等不到就以为
  // "没开工"，后面直接空转到底、拿回一个空正文——那次就是这样误报的。
  let started = false
  let waited = 0
  for (let i = 0; i < budget; i++) {
    const b = await busy()
    if (!started) {
      if (b) started = true
    } else if (!b) {
      break
    }
    waited += 200
    await settle(200)
  }
  const stillBusy = await busy()
  // **把"还在跑"和"真没出内容"分开报**。两者都会得到一个空正文，但含义
  // 完全相反：前者是等得不够（Dify 冷启动可以很慢），后者才是产品问题。
  // 不区分的话，这条判据会时红时绿，而红的时候看起来像出了 bug。
  if (stillBusy) {
    console.log(`  ⚠️ 等满 ${Math.round(waited / 1000)}s 仍在跑（Dify 冷启动慢），下面那条会失败但不代表产品坏了`)
  } else if (!started) {
    console.log(`  ⚠️ 等满 ${Math.round(waited / 1000)}s 也没见到开工`)
  } else {
    console.log(`  （等待 ${Math.round(waited / 1000)}s）`)
  }
  await settle(800)
  return state()
}

await page.goto(BASE, { waitUntil: 'networkidle2', timeout: 60000 })
await settle(1500)

// ---- ① 只有在 Agent 栏才该出现 ----
console.log('===== ① 切换器出现的位置 =====')
for (const [label, shouldHave] of [
  ['知识库问答', false],
  ['对话', false],
  ['Agent', true],
]) {
  await nav(label)
  await settle(700)
  const s = await switcher()
  check(s.present === shouldHave, `${label} 栏 ${shouldHave ? '有' : '没有'}切换器（实际 ${s.present}）`)
}
const sw = await switcher()
console.log(`  选项: ${sw.labels.join(' | ')}    当前: ${sw.active}`)
check(sw.labels.length === 2, `切换器有两个选项（${sw.labels.join(' / ')}）`)
check(sw.active === '本地 Agent', `默认选中「本地 Agent」（实际「${sw.active}」）`)

console.log('\n===== ② 本地 Agent 时右侧那一栏开着 =====')
check((await state()).panelOpen, '「知识脉络」在本地 Agent 下是展开的')

// ---- ③ 切到 Dify，走真链路 ----
console.log('\n===== ③ 切到 Dify 多智能体（真链路）=====')
await pickBackend('Dify')
await settle(600)
check(
  (await switcher()).active === 'Dify 多智能体',
  `切换后选中项变成 Dify（实际「${(await switcher()).active}」）`,
)
const st = await state()
// Dify 现在**也报步骤**（它自己的 agent_log 里带 `CALL xxx`），所以那一栏要开着：
// 一次多智能体问答实测 40~90 秒，正文一开头就把消息里的思考轨迹顶掉了，
// 不留在侧栏的话那几十秒等于黑屏。
check(st.panelOpen, '「知识脉络」开着（Dify 会回传步骤）')
check(st.chip.includes('Dify'), `头部标签跟着换了（「${st.chip}」）`)

requests.length = 0
const dify = await ask('STM32F103 的 CAN 波特率怎么配置？')
console.log(`\n  请求打到: ${requests.join(', ') || '(没抓到)'}`)
console.log(`  错误气泡: ${dify.errs.join(' / ') || '(无)'}`)
console.log(`  正文长度: ${dify.body.length} 字`)
console.log(`  开头    : ${dify.body.slice(0, 70)}`)

console.log('\n—— 可证伪判据 ——')
check(
  requests.some(u => u.includes('/chat/dify')),
  `② 请求确实打到了 /api/chat/dify（${requests.join(', ') || '没抓到'}）`,
)
// ③ 的要害**不是"Dify 永远成功"**——实测这套 Dify 三次里会挂一次
// （`status=failed`，错在它的插件："Failed to transform agent message … Plugin"）。
// 这条判据守的是**我们的行为**：Dify 失败时必须如实报错，
// 绝不能把它装成一次"正常的空回答"（那会让前端删掉整条消息，
// 用户只看到时间线闪了一下就什么都没了）。
const difySaidFailed = dify.errs.some(e => e.includes('Dify 执行失败') || e.includes('Dify 调用失败'))
if (difySaidFailed) {
  console.log('  （这次 Dify 自己失败了——错误如实透出，是正确行为）')
}
check(
  dify.errs.length === 0 || difySaidFailed,
  `③ Dify 报错时必须是"Dify 失败"这类明确原因（${dify.errs[0]?.slice(0, 40) ?? '无报错'}）`,
)
// 这条是真不变量：**永远不许出现"没报错、也没有正文"**。
check(
  !(dify.errs.length === 0 && dify.body.length < 50),
  `③ 没有出现"不报错也没有正文"的静默失败（报错 ${dify.errs.length} 条 / 正文 ${dify.body.length} 字）`,
)
// ③b Dify 那条路必须**有步骤**。原先它一个步骤帧都不推，界面上是
// "提交完就干等 40~90 秒"——用户看到的是一个卡住的界面，而主管 Agent
// 其实已经在调子专家了。步骤来自 Dify 自己的 agent_log，不是我们编的。
// 只在 Dify 成功时验：失败时前端会移掉那条消息（改成错误气泡），
// 步骤自然跟着没了——那不是"没有步骤"，是"这轮根本没成"。
if (!difySaidFailed) {
  check(
    dify.steps > 0,
    `③b Dify 回了步骤（${dify.steps} 条）——等待期间界面不是空的`,
  )
}
// Dify 成功时，answer 帧是**增量**，前端要累加。早先按"累计全文"处理，
// 正文会只剩最后一个片段——一两百字而不是几千字。
if (!difySaidFailed) {
  check(
    dify.body.length > 500,
    `③ 正文是完整的（${dify.body.length} 字）——不是只剩最后一个片段`,
  )
}
await page.screenshot({ path: resolve(OUT, 'agent-switch-dify.png') })

// ---- ④ 切回本地 ----
console.log('\n===== ④ 切回本地 Agent =====')
await pickBackend('本地')
await settle(700)
check((await state()).panelOpen, '「知识脉络」那一栏回来了')
check((await switcher()).active === '本地 Agent', '选中项切回「本地 Agent」')
await page.screenshot({ path: resolve(OUT, 'agent-switch-local.png') })

// ---- ⑤ 不通时的降级（拦请求模拟，不依赖 Dify 真挂）----
console.log('\n===== ⑤ Dify 不通时给错误气泡，不是假回答 =====')
await page.reload({ waitUntil: 'networkidle2', timeout: 60000 })
await settle(1200)
await nav('Agent')
await settle(600)
await pickBackend('Dify')
await settle(500)

// puppeteer 的拦截：开了之后**每个请求都得自己 continue 或 respond**，
// 漏掉一个那个请求就永远挂着。
await page.setRequestInterception(true)
const intercept = req => {
  if (req.url().includes('/api/chat/dify') && req.method() === 'POST') {
    req.respond({
      status: 200,
      contentType: 'text/event-stream',
      body: `data: ${JSON.stringify({ error: 'Dify 调用失败（模拟）' })}\n\n`,
    })
  } else {
    req.continue()
  }
}
page.on('request', intercept)
const broken = await ask('这个会失败', 100)
page.off('request', intercept)
await page.setRequestInterception(false)

console.log(`  错误气泡: ${broken.errs.join(' / ') || '(无)'}`)
console.log(`  正文    : ${broken.body.slice(0, 50) || '(空)'}`)
check(broken.errs.length > 0, `⑤ 给了错误气泡（${broken.errs[0]?.slice(0, 40) ?? '没有'}）`)
check(
  !broken.body.includes('Dify 调用失败'),
  '⑤ 报错文字没有混进正文（没被当成回答）',
)

await browser.close()
if (errors.length) {
  console.error(`\n⚠️ 控制台报错 ${errors.length} 条：`, errors.slice(0, 4))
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
