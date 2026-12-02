/**
 * 对比度审计：遍历页面上每个有文字的可见元素，按它真实的
 * 前景色 / 最近不透明背景色算 WCAG 对比度，列出不达标的。
 *
 * 比手算可靠：能覆盖悬停态之外的所有真实组合，也能抓到「文字压在线路色块上」这类。
 * 用法：node scripts/audit-contrast.mjs [--ask]
 *   --ask  额外测一次「知识库问答有回答」那一屏（会真实调模型，约 45 秒）。
 *          助手气泡、代码块、引用角标、证据链面板只在那一屏才出现，
 *          不加这个参数就等于那些从没验过。
 *
 * 用本机 Edge（puppeteer-core 不带浏览器，所以指定路径）。
 *
 * 本机 Edge 的 headless 被挡住了（进程静默退出、Code: 0、空 stderr），
 * 跑不了时可以在仓库外找一份 Playwright 版：逻辑与此逐字相同，
 * 只换了开浏览器那几行。改逻辑时两边要一起改。
 */
import puppeteer from 'puppeteer-core'

// 反斜杠**必须转义**。写单反斜杠的话 JS 会把 `\P` 当成 `P`，路径变成
// `C:Program Files (x86)MicrosoftEdgeApplicationmsedge.exe`，puppeteer 报
// "Browser was not found at the configured executablePath"——报的是"找不到
// 浏览器"，很容易被误判成"headless 被挡了"，其实是路径写坏了。
const EDGE = 'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe'

const b = await puppeteer.launch({ executablePath: EDGE, headless: 'new', args: ['--no-sandbox'] })
const p = await b.newPage()
await p.setViewport({ width: 1440, height: 900 })
await p.goto('http://127.0.0.1:8000/', { waitUntil: 'networkidle2' })
await new Promise(r => setTimeout(r, 900))

// 换主题走真实点击，不直接改 dataset.theme：那是绕过 Vue 的。
// 只改 DOM 的话 Vue 里的 theme 还是旧值，侧栏那个「浅色/深色模式」标签和
// aria-label 都不跟着变（截图脚本原来就是这么干的，深色图上写着「浅色模式」）。
// 对比度量的是颜色、本身不受影响，但这份脚本的截图一旦被人拿去核对，
// 上面就是错的标签。只在当前态和目标不一致时点，调多少次结果都一样。
const setTheme = async t => {
  if ((await p.evaluate(() => document.documentElement.dataset.theme)) === t) return
  await p.click('.theme-toggle')
  await new Promise(r => setTimeout(r, 600))
  const now = await p.evaluate(() => document.documentElement.dataset.theme)
  // 切失败就停：接着测等于把一套主题的结论挂在另一套的截图上。
  if (now !== t) throw new Error(`切主题失败：想要 ${t}，实际 ${now}`)
}

async function audit(label) {
  const bad = await p.evaluate(() => {
    const parse = s => {
      const m = s.match(/rgba?\(([^)]+)\)/)
      if (!m) return null
      const v = m[1].split(',').map(x => parseFloat(x))
      return { r: v[0], g: v[1], b: v[2], a: v.length > 3 ? v[3] : 1 }
    }
    const lin = c => { c /= 255; return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4) }
    const L = c => 0.2126 * lin(c.r) + 0.7152 * lin(c.g) + 0.0722 * lin(c.b)
    const ratio = (a, c) => { const l1 = L(a), l2 = L(c); const hi = Math.max(l1, l2), lo = Math.min(l1, l2); return (hi + 0.05) / (lo + 0.05) }
    const over = (fg, bg) => ({
      r: fg.r * fg.a + bg.r * (1 - fg.a),
      g: fg.g * fg.a + bg.g * (1 - fg.a),
      b: fg.b * fg.a + bg.b * (1 - fg.a), a: 1,
    })
    // 渐变背景：getComputedStyle().backgroundColor 对渐变元素返回 transparent，
    // 直接跳过的话，选中项那种「深墨字压渐变」会被拿去和深色底比，
    // 算出 1.14:1 这种假阳性。这里把渐变里的不透明色标取出来当底色。
    //
    // 取的是**最靠前那个**色标，不是所有色标的平均值。原因是有多层的元素：
    // 置信环是 radial 挖个洞、底下 conic 画环，文字压在洞里。求平均等于
    // 拿「洞 + 环」的混色去比，深色下量出 4.35:1；实际是 14.7:1。
    // 按源码顺序，第一层画在最上面，它的第一个色标更接近文字真正压的东西。
    const gradBg = cs => {
      const img = cs.backgroundImage
      if (!img || !img.includes('gradient')) return null
      const first = [...img.matchAll(/rgba?\([^)]+\)/g)]
        .map(m => parse(m[0]))
        .find(c => c && c.a > 0.9)
      return first || null
    }

    // 从元素往上找第一个不透明背景（先看渐变，再看不透明底色）
    const bgOf = el => {
      let n = el
      while (n && n !== document.documentElement) {
        const cs = getComputedStyle(n)
        const grad = gradBg(cs)
        if (grad) return { ...grad, el: '梯度:' + n.tagName.toLowerCase() + (n.className ? '.' + String(n.className).split(' ')[0] : '') }
        const c = parse(cs.backgroundColor)
        if (c && c.a > 0.92) return { ...c, el: n.tagName.toLowerCase() + (n.className ? '.' + String(n.className).split(' ')[0] : '') }
        n = n.parentElement
      }
      return { r: 12, g: 14, b: 24, a: 1, el: '兜底' }
    }

    const out = []
    for (const el of document.querySelectorAll('*')) {
      const txt = [...el.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent.trim()).join('')
      if (!txt) continue
      const cs = getComputedStyle(el)
      if (cs.visibility === 'hidden' || cs.display === 'none') continue
      // 无障碍隐藏（clip: rect(0 0 0 0)）：它 1×1 的尺寸躲得过下面的宽高检查，
      // 但视觉上根本不存在，算它的对比度没有意义。
      if (cs.clip && cs.clip !== 'auto') continue
      // 折叠着的 <details> 里的东西同理。而且这里还会**量错**：
      // 里面的元素停在切换主题前的那套取值上（实测：深色下量出
      // li.source-item 的底还是浅色的 rgb(248,243,242)，1.02:1 这种
      // 假阳性就是这么来的），而它根本没显示在屏幕上。
      if (el.closest('details:not([open])')) continue
      const r = el.getBoundingClientRect()
      if (r.width === 0 || r.height === 0) continue

      let fg = parse(cs.color)
      if (!fg) continue
      const bg = bgOf(el)
      if (fg.a < 1) fg = over(fg, bg)

      const cr = ratio(fg, bg)
      const size = parseFloat(cs.fontSize)
      const weight = parseInt(cs.fontWeight) || 400
      const large = size >= 24 || (size >= 18.66 && weight >= 700)
      const need = large ? 3 : 4.5
      if (cr < need) {
        // 把量到的两个颜色一起带上：只报比值的话，看的人只能猜
        // 「是字太浅还是底不对」，而这两种情况的修法完全相反。
        out.push({
          sel: el.tagName.toLowerCase() + (el.className ? '.' + String(el.className).split(' ').slice(0, 2).join('.') : ''),
          text: txt.slice(0, 22),
          ratio: +cr.toFixed(2),
          need,
          size,
          fg: `rgb(${[fg.r, fg.g, fg.b].map(Math.round).join(',')})`,
          bg: `rgb(${[bg.r, bg.g, bg.b].map(Math.round).join(',')})`,
          bgFrom: bg.el,
        })
      }
    }
    // 去重
    const seen = new Set()
    return out.filter(x => { const k = x.sel + x.ratio; if (seen.has(k)) return false; seen.add(k); return true })
  })

  console.log(`\n=== ${label} ===`)
  if (!bad.length) console.log('✓ 没有不达标的文字')
  else bad.slice(0, 12).forEach(x => console.log(`✗ ${x.ratio}:1 (需 ${x.need}) ${x.size}px  ${x.sel}  「${x.text}」
     字 ${x.fg} / 底 ${x.bg}（取自 ${x.bgFrom}）`))
}

// 两套主题都要测：深浅两套的配色是**两套不同的取值**，
// 只测默认那套等于有一半没验过。实测浅色更容易不达标——
// 亮底的容错空间比暗底小得多。
for (const theme of ['dark', 'light']) {
  await setTheme(theme)

  // 按侧栏的实际顺序来（知识库问答 0 / 对话 1 / Agent 2 / 历史记录 3 /
  // 检索调试 4 / 文档库 5）。顺序跟界面对不上时会点到别的视图，
  // 结果仍然「没有不达标」——测了个空。
  for (const name of ['知识库问答', '对话', 'Agent', '历史记录', '检索调试', '文档库']) {
    const ok = await p.evaluate(l => {
      const b = [...document.querySelectorAll('.sidebar-nav .nav-btn')].find(
        x => x.textContent?.includes(l),
      )
      if (!b) return false
      b.click()
      return true
    }, name)
    if (!ok) {
      console.error(`⚠️ 侧栏里找不到「${name}」，这个视图没测到`)
      continue
    }
    await new Promise(r => setTimeout(r, 500))
    await audit(`${theme === 'dark' ? '深色' : '浅色'} · ${name}`)
  }
}

// --ask：把「知识库问答有回答」那一屏也测一遍。
// 空状态测不到的东西全在这儿——助手气泡、代码块、引用角标、
// 证据链面板（置信环、引用来源卡片）。那些只有真问一次才会出现。
// 代价是一次真实调用（检索 + 生成），大约 45 秒。
if (process.argv.includes('--ask')) {
  await setTheme('light')
  await p.evaluate(() => {
    const b = [...document.querySelectorAll('.sidebar-nav .nav-btn')].find(
      x => x.textContent?.includes('知识库问答'),
    )
    b?.click()
  })
  await new Promise(r => setTimeout(r, 600))
  await p.fill('.chat-input-textarea', 'STM32F103 的 CAN 波特率怎么配置？')
  await p.keyboard.press('Enter')
  console.log('已提交，等待回答（约 45 秒）…')
  await new Promise(r => setTimeout(r, 45000))
  const st = await p.evaluate(() => ({
    err: document.querySelectorAll('.message-error').length,
    len:
      document
        .querySelector('.message.bot-message .message-content:not(.thinking-content)')
        ?.textContent.trim().length ?? 0,
    src: document.querySelectorAll('.references-list .source-item').length,
  }))
  console.log('回答态：', JSON.stringify(st))
  if (!st.err && st.len >= 40) {
    await audit('浅色 · 知识库问答（有回答）')
    // 同一屏再测深色：不用重新提问，回答还在。深浅两套配色是两套取值，
    // 只测一套等于另一半没验过。
    await setTheme('dark')
    // 量之前先把「现在到底是什么状态」记下来。审计只报比值，
    // 一旦比值看着不对，得先能分清是配色错了还是量错了。
    console.log(
      '  量之前的状态：',
      JSON.stringify(
        await p.evaluate(() => {
          const root = getComputedStyle(document.documentElement)
          return {
            theme: document.documentElement.dataset.theme,
            surface: root.getPropertyValue('--surface').trim(),
            text: root.getPropertyValue('--text').trim(),
            // 只取看得见的：折叠着的 <details> 里那几个停在切主题前的取值上，
            // 打出来会和紧接着的「✓ 没有不达标」互相打脸——审计那边是跳过的，
            // 这里也跳过，两处口径才一致。
            items: [...document.querySelectorAll('.source-item')]
              .filter(e => !e.closest('details:not([open])'))
              .slice(0, 3)
              .map(e => ({
              bg: getComputedStyle(e).backgroundColor,
              color: getComputedStyle(e).color,
              inPanel: e.parentElement?.className || '',
            })),
          }
        }),
      ),
    )
    await audit('深色 · 知识库问答（有回答）')
  } else {
    console.error('⚠️ 回答没出来，这一屏没测到')
  }
}

await b.close()
