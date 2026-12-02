/**
 * 历史记录：列出来、刷新还在、点开能接着聊。
 *
 * 这个是**这次要修的那个问题本身**的判据。原先后端一直有持久化会话记忆
 * （Redis，7 天，实测在跑），但前端从来不读它——消息只活在 Pinia 里，
 * 「明明有持久化记忆，重启服务进前端却看不到历史」说的就是这件事。
 *
 * 守六件事：
 *   ① 侧栏有「历史记录」这一项，点进去是一张真的列表
 *   ② 问了一句之后，那一句出现在列表里（标题取的是**最近**那轮提问）
 *   ③ **整页刷新**之后列表还在，而且原来那条路的消息**自己回来了**
 *      ← 核心验收点。少了这条，前面所有持久化对用户依然不可见
 *   ④ 点「打开」：切到它所属的那条路，屏幕上是那段旧对话
 *   ⑤ 打开之后发的下一句，**打的是同一个 session id**（接着聊，
 *      不是另起一段）。顺带用后端接口核对那条会话的消息数确实涨了
 *   ⑥ 切走再切回来，恢复进来的 session id 没被冲掉
 *      （`switchMode` 每次都重算 threadId —— 不先落 localStorage 就会被冲掉）
 *
 * 用法：node scripts/verify-history.mjs
 *   需要后端在跑（前端要 `npm run build` 过，8000 上托管的是 dist）。
 *   会真的调一次 DeepSeek 问两句话。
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
/**
 * `GET /api/chat/sessions/{id}` 的 404 **是正常结果**，不算报错。
 *
 * 它有两个正当来源：这条会话还没说过话、或者已经过期（7 天 TTL）。
 * 浏览器不管哪种，都会把失败响应打成一条控制台 error——那是浏览器在报
 * "这次请求不成功"，不是我们的代码出错了。真正的信号是**后端有没有 500**
 * 和**页面上有没有错误气泡**，那两条下面单独判。
 */
const expected404 = /Failed to load resource.*404/
page.on('console', m => {
  const t = m.text()
  if (m.type() === 'error' && !expected404.test(t)) errors.push(t)
})
page.on('pageerror', e => errors.push(e.message))

/**
 * 抓对话请求的 session_id。
 *
 * **必须从请求体里抓，不能读 localStorage**：要验的正是"发出去的是不是同一段
 * 会话"，而 localStorage 里的值恰好就是被怀疑会出错的那个东西——拿它当判据
 * 等于自己证明自己。
 */
let lastChat = null
page.on('request', r => {
  if (r.url().includes('/api/chat/stream') && r.method() === 'POST') {
    try {
      lastChat = JSON.parse(r.postData() ?? '{}')
    } catch {
      lastChat = null
    }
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

const navLabels = () =>
  page.evaluate(() =>
    [...document.querySelectorAll('.sidebar-nav .nav-btn')].map(x =>
      x.textContent?.replace(/\s+/g, ' ').trim(),
    ),
  )

const rows = () =>
  page.evaluate(() =>
    [...document.querySelectorAll('.stream .row')].map(r => ({
      title: r.querySelector('.title')?.textContent?.replace(/\s+/g, ' ').trim() ?? '',
      sub: r.querySelector('.sub')?.textContent?.replace(/\s+/g, ' ').trim() ?? '',
    })),
  )

const sessionIds = () =>
  page.evaluate(() => {
    const out = {}
    for (const k of ['kb', 'chat', 'agent-local', 'agent-dify']) {
      const v = localStorage.getItem(`embkb.session.${k}`)
      if (v) out[k] = v
    }
    return out
  })

const screen = () =>
  page.evaluate(() => {
    const txt = el => el?.textContent?.replace(/\s+/g, ' ').trim() ?? ''
    return {
      nav: txt(document.querySelector('.sidebar-nav .nav-btn.active')),
      users: [...document.querySelectorAll('.message.user-message')].map(txt),
      bots: [...document.querySelectorAll('.message.bot-message')].map(m =>
        txt(m.querySelector('.message-content')),
      ),
      errs: [...document.querySelectorAll('.message-error-body')].map(txt),
      // 历史页顶部那句常驻说明（"只保存问答文本"）
      note: txt(document.querySelector('.stream .note')),
      empty: txt(document.querySelector('.stream .empty')),
    }
  })

/** 问一句并等这一轮真的结束（判据同 verify-agent-switch：看 .stop-btn） */
async function ask(q, budget = 300) {
  await page.type('.chat-input-textarea', q, { delay: 6 })
  await page.keyboard.press('Enter')
  const busy = () => page.evaluate(() => !!document.querySelector('.stop-btn'))
  let started = false
  for (let i = 0; i < budget; i++) {
    const b = await busy()
    if (!started) {
      if (b) started = true
    } else if (!b) {
      break
    }
    await settle(200)
  }
  await settle(900)
  return screen()
}

const api = async path => {
  const r = await fetch(new URL(path, BASE).toString())
  return { status: r.status, body: await r.json().catch(() => null) }
}

// 每次从干净的一页开始：不带旧 localStorage，免得上一轮的会话混进来
await page.goto(BASE, { waitUntil: 'domcontentloaded' })
await page.evaluate(() => localStorage.clear())
await page.reload({ waitUntil: 'networkidle2', timeout: 60000 })
await settle(1500)

console.log('===== ① 侧栏那一项 =====')
const labels = await navLabels()
console.log(`  导航: ${labels.join(' | ')}`)
check(labels.some(l => l.includes('历史记录')), '侧栏有「历史记录」')

await nav('历史记录')
await settle(900)
const first = await screen()
const firstRows = await rows()
// **这里不假设库是空的**：清 localStorage 清掉的只是浏览器这头的会话 id，
// 后端 Redis 里那份历史是共用的、一直在。所以一条都没有和有很多条都正常，
// 要守的是"这一页渲染出来了（列表或空态），不是白屏"。
console.log(`  首次进来: ${firstRows.length} 条 / 空态「${first.empty}」`)
check(
  firstRows.length > 0 || first.empty.includes('还没有历史'),
  `①b 这一页渲染出来了（${firstRows.length} 条列表 或 空态文案）`,
)
await page.screenshot({ path: resolve(OUT, 'history-first.png') })

console.log('\n===== ② 问一句，它该出现在列表里 =====')
const Q1 = '用一句话说说 STM32F103 的内核是什么'
await nav('对话')
await settle(600)
await ask(Q1)
const answered = await screen()
if (!answered.bots.length || !answered.bots[0].length) {
  console.log(`  错误: ${answered.errs.join(' / ') || '(无)'}`)
}
check(answered.bots[0]?.length > 0, `对话那条路答上了（${answered.bots[0]?.length ?? 0} 字）`)
const sid1 = (await sessionIds()).chat
console.log(`  会话 id: ${sid1}`)
check(!!sid1 && sid1.startsWith('chat-'), `拿到的会话 id 属于「对话」这条路（${sid1}）`)

await nav('历史记录')
await settle(900)
const listed = await rows()
console.log(`  列表: ${listed.map(r => `「${r.title}」`).join(' | ') || '(空)'}`)
check(listed.length >= 1, `列表里有 ${listed.length} 条`)
const mine = listed.find(r => r.title.includes('STM32F103'))
check(!!mine, `标题是刚问的那句（「${listed[0]?.title ?? ''}」）`)
check(
  listed[0] === mine,
  `刚说话的那条排在最前（列表顺序 = 最近活跃优先，不是按创建时间）`,
)
check(mine?.sub.includes('对话'), `标着它属于哪条路（${mine?.sub ?? ''}）`)
await page.screenshot({ path: resolve(OUT, 'history-list.png') })

console.log('\n===== ③ 整页刷新（核心验收点）=====')
await page.reload({ waitUntil: 'networkidle2', timeout: 60000 })
await settle(1800)
// 刷新后默认落回「知识库问答」，先去「对话」看消息有没有自己回来
await nav('对话')
await settle(1500)
const afterReload = await screen()
console.log(`  屏幕上恢复了 ${afterReload.users.length} 问 / ${afterReload.bots.length} 答`)
check(
  afterReload.users.some(t => t.includes('STM32F103')),
  '③a 刷新后「对话」里那句提问自己回来了（不必点任何东西）',
)
await nav('历史记录')
await settle(1200)
const reloadedRows = await rows()
check(reloadedRows.length >= 1, `③b 刷新后历史列表里还有 ${reloadedRows.length} 条`)
check(
  reloadedRows.some(r => r.title.includes('STM32F103')),
  '③b 还是那一条（没有被清成空库）',
)
const note = (await screen()).note
console.log(`  常驻说明: ${note.slice(0, 60)}…`)
check(note.includes('只保存问答文本'), '③c 顶部常驻写着"只保存问答文本"（不假装完整还原）')

console.log('\n===== ④ 点开一条：切到那条路 + 旧对话回来 =====')
// 先换一段会话，确保"打开"真的换了东西，而不是屏幕上本来就有的那段
await nav('对话')
await settle(400)
await page.evaluate(() => localStorage.setItem('embkb.session.chat', 'chat-verify-scratch'))
await page.reload({ waitUntil: 'networkidle2', timeout: 60000 })
await settle(1500)
await nav('历史记录')
await settle(1200)

await page.evaluate(() => {
  const r = [...document.querySelectorAll('.stream .row')].find(x =>
    x.querySelector('.title')?.textContent?.includes('STM32F103'),
  )
  r?.querySelector('.open')?.click()
})
await settle(1600)
const opened = await screen()
console.log(`  落在: ${opened.nav}`)
console.log(`  屏幕: ${opened.users.length} 问 / ${opened.bots.length} 答`)
check(opened.nav.includes('对话'), `④a 切到了它所属的那条路（「${opened.nav}」）`)
check(opened.users.some(t => t.includes('STM32F103')), '④b 屏幕上是那段旧对话')
const sidAfterOpen = (await sessionIds()).chat
check(sidAfterOpen === sid1, `④c 会话 id 接回去了（${sidAfterOpen} == ${sid1}）`)
await page.screenshot({ path: resolve(OUT, 'history-opened.png') })

console.log('\n===== ⑤ 接着聊：下一句打的是同一个会话 =====')
const before = await api(`/api/chat/sessions/${sid1}`)
await ask('刚才问的那个内核是哪家公司的？')
console.log(`  请求体: ${JSON.stringify(lastChat)}`)
check(
  lastChat?.session_id === sid1,
  `⑤a 发出去的 session_id 就是那一条（${lastChat?.session_id} == ${sid1}）`,
)
const after = await api(`/api/chat/sessions/${sid1}`)
const grew =
  after.body?.messages?.length > before.body?.messages?.length
console.log(
  `  后端那条会话: ${before.body?.messages?.length} 条 → ${after.body?.messages?.length} 条`,
)
check(grew, '⑤b 后端那条会话的消息数真的涨了（不是另起了一段）')

console.log('\n===== ⑥ 切走再切回来，id 不被冲掉 =====')
await nav('知识库问答')
await settle(1000)
await nav('对话')
await settle(1000)
const sidAfterSwitch = (await sessionIds()).chat
console.log(`  切回来之后: ${sidAfterSwitch}`)
check(
  sidAfterSwitch === sid1,
  `⑥ 来回切导航之后还是同一条会话（${sidAfterSwitch} == ${sid1}）`,
)

console.log('\n===== ⑦ 知识库问答那条路也要记（原先它一条都不记）=====')
// 这条守的是**前端有没有把 session_id 发给后端**。后端那半边由
// `embkb.eval.session_smoke` 验；前端漏发的话后端一切正常，只有这里空着。
await nav('知识库问答')
await settle(900)
const kbBefore = (await rows()).length
const Q_KB = 'STM32F103 用的是什么内核？'
await ask(Q_KB, 600) // 这条路要真检索 + 生成，预算给足
const kbNav = await screen()
check(kbNav.bots[0]?.length > 0, `知识库问答答上了（${kbNav.bots[0]?.length ?? 0} 字）`)
const kbSid = (await sessionIds()).kb
console.log(`  会话 id: ${kbSid}`)
await nav('历史记录')
await settle(1200)
const kbRows = await rows()
check(
  kbRows.some(r => r.title.includes('STM32F103') && r.sub.includes('知识库问答')),
  `⑦ 这条问答进了历史（标着「知识库问答」）· 从 ${kbBefore} 条涨到 ${kbRows.length} 条`,
)
// ④ 那条链路的另一半：点开它要能落回「知识库问答」
await page.evaluate(() => {
  const r = [...document.querySelectorAll('.stream .row')].find(
    x =>
      x.querySelector('.sub')?.textContent?.includes('知识库问答') &&
      x.querySelector('.title')?.textContent?.includes('STM32F103'),
  )
  r?.querySelector('.open')?.click()
})
await settle(1500)
const backKb = await screen()
check(backKb.nav.includes('知识库问答'), `点开后落在「${backKb.nav}」`)
check(backKb.users.some(t => t.includes('STM32F103')), '屏幕上是刚才那条问答')
check((await sessionIds()).kb === kbSid, `会话 id 接回去了（${kbSid}）`)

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
