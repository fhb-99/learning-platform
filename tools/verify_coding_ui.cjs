// 在全新的本机预览中做浏览器回归，不接收外部地址或已有账号。
// 准备方式见 docs/项目实战/在线代码编辑与学习工作台.md。
const assert = require('node:assert/strict')
const { spawn } = require('node:child_process')
const { randomBytes } = require('node:crypto')
const { once } = require('node:events')
const { mkdirSync } = require('node:fs')
const path = require('node:path')
const { createInterface } = require('node:readline')
const { chromium } = require('../build/verify-ui/node_modules/playwright-core')

const project = path.resolve(__dirname, '..')
const tmp = path.join(project, 'build/verify-ui/tmp')
const url = 'http://127.0.0.1:16563/'
const user = 'coding_ui_check'
const password = randomBytes(24).toString('hex')
const action = (p, name) => p.locator('[data-action="' + name + '"]:visible')
const panel = (p, name) => p.locator('[data-panel="' + name + '"]:visible')
const state = (p, label) => p.locator('[data-testid="save-state"]').filter({ hasText: label }).waitFor()
const file = (p, name) => p.locator('[data-file="' + name + '"]').click()

async function start(p) {
  await p.goto(url)
  await p.locator('#auth-username').fill(user)
  await p.locator('#auth-password').fill(password)
  await p.locator('.auth-submit').click()
  await p.getByRole('button', { name: '项目实战', exact: true }).click()
  await p.locator('[data-task="HT-B001"] h3 button').click()
  await checkGuide(p, 'B', 3)
  await p.keyboard.press('Escape')
  await p.locator('dialog').waitFor({ state: 'detached' })
  await p.locator('[data-task="HT-C001"] [data-action="open"]').click()
  await p.locator('.cm-content').waitFor()
  await checkGuide(p, 'C', 1)
}

async function checkGuide(p, task, reads) {
  const guide = p.locator('.guide')
  await guide.locator('.brief').waitFor()
  // 必须在滚动或自动聚焦之前检查首屏，防止点击时自动滚动掩盖遮挡。
  assert(await guide.evaluate(node => {
    const area = node.parentElement.getBoundingClientRect()
    const brief = node.querySelector('.brief').getBoundingClientRect()
    const sample = node.querySelector('.sample').getBoundingClientRect()
    return brief.top >= area.top && brief.bottom <= area.bottom && sample.top >= brief.bottom
      && node.lastElementChild.matches('.acceptance') && node.scrollWidth <= node.clientWidth
  }))
  assert.equal(await guide.locator('[data-goal]').count(), task === 'C' ? 4 : 5)
  assert.equal(await guide.locator('.sample tbody tr').count(), reads)
  await guide.locator('.sample summary').click()
  const text = await guide.locator('.sample details pre').innerText()
  const rows = text.trim().split('\n').map(line => JSON.parse(line))
  assert.equal(rows.length, reads)
  for (const [index, row] of rows.entries()) {
    const cells = await guide.locator('.sample tbody tr').nth(index).locator('td').allInnerTexts()
    assert.deepEqual(cells, [row.cache, row.recorder].map(frames => frames.map(f => f[1]).join(', ')))
  }
  await guide.getByRole('button', { name: '查看验收' }).press('Enter')
  assert(await guide.locator('.acceptance:focus').count())
  await guide.getByRole('button', { name: '返回题面' }).press('Enter')
  assert(await guide.locator('.brief').evaluate(node => node.getBoundingClientRect().bottom <= innerHeight))
}

async function checkDraft(p) {
  const editor = p.locator('.cm-content')
  const other = await p.context().newPage()
  await other.goto(p.url())
  await other.locator('.cm-content').waitFor()
  await editor.click()
  await p.keyboard.press('Control+Home')
  await p.keyboard.insertText('// 本地浏览器回归\n')
  await state(p, '有未保存更改')
  await p.keyboard.press('Control+s')
  await state(p, '已保存')
  await p.reload()
  await editor.getByText('本地浏览器回归', { exact: false }).waitFor()

  // 另一个标签页没有编辑，也不能把已过时的草稿拿去试跑。
  await action(other, 'run').click()
  await state(other, '版本冲突')
  await action(other, 'use-remote').click()
  await action(other, 'confirm').click()
  await state(other, '已保存')
  assert.match(await other.locator('.cm-content').innerText(), /本地浏览器回归/)
  await other.close()

  await panel(p, 'files').click()
  await file(p, 'include/FrameCache.h')
  assert.equal(await editor.getAttribute('contenteditable'), 'false')
  await file(p, 'src/FrameCache.cpp')
  const source = await editor.innerText()
  await p.keyboard.press('Control+Enter')
  const report = p.locator('[data-testid=report]')
  await report.locator('.checks .failed').first().waitFor({ timeout: 120000 })
  assert.equal(await editor.innerText(), source)
  assert.match(await report.innerText(), /公开试跑/)
  const lastCheck = report.getByTitle('查看 C4 验收要求')
  assert.match(await lastCheck.innerText(), /核对容量为一/)
  await lastCheck.click()
  assert(await p.locator('[data-goal="C4"]:focus .failed').count())
  await action(p, 'history').click()
  await p.getByText('还没有正式提交').waitFor()
  await action(p, 'back').click()
}

async function checkNarrow(p) {
  await p.setViewportSize({width: 390, height: 720})
  await p.locator('[data-task="HT-F001"] [data-action="open"]').click()
  await checkGuide(p, 'F', 2)
  await panel(p, 'editor').click()
  await p.locator('.cm-content').click()
  await p.keyboard.press('Control+End')
  const scroll = documentSelector => document.querySelector(documentSelector).scrollTop
  await p.waitForFunction(() => document.querySelector('.cm-scroller').scrollTop > 0)
  const position = await p.evaluate(scroll, '.cm-scroller')
  for (const name of ['include/FrameCache.h', 'src/FrameCache.cpp']) {
    await panel(p, 'files').click()
    await file(p, name)
    await p.locator('.cm-content').waitFor()
  }
  await p.waitForFunction(y => Math.abs(document.querySelector('.cm-scroller').scrollTop - y) < 2, position)
  assert(await p.evaluate(() => {
    const last = document.querySelector('.cm-line:last-child').getBoundingClientRect()
    const bar = document.querySelector('.editor-bottom').getBoundingClientRect()
    return last.bottom <= bar.top + 1 && document.documentElement.scrollWidth <= innerWidth
  }))
  await action(p, 'logout').click()
  await p.locator('#auth-username').waitFor()
  assert.equal(await p.locator('.cm-content').count(), 0)
}

async function main() {
  assert(process.argv.length === 3, '参数为后端虚拟环境的 python.exe 路径')
  mkdirSync(tmp, { recursive: true })
  process.env.TEMP = process.env.TMP = process.env.TMPDIR = tmp
  const server = spawn(path.resolve(process.argv[2]), [
    '-B', 'tools/preview_coding.py', '--port', '16563', '--username', user, '--pipe',
  ], { cwd: project, windowsHide: true, stdio: ['pipe', 'pipe', 'inherit'] })
  const stopped = once(server, 'close')
  const lines = createInterface({ input: server.stdout })
  let browser
  try {
    server.stdin.write(password + '\n')
    let ready = false
    for await (const line of lines) {
      if (line.startsWith('READY ' + url + ' ')) { ready = true; break }
    }
    assert(ready, '未启动新的临时预览，拒绝访问其他服务')
    browser = await chromium.launch({ channel: 'chrome', headless: true })
    const context = await browser.newContext({ viewport: { width: 1366, height: 800 } })
    const page = await context.newPage()
    page.setDefaultTimeout(15000)
    const errors = []
    page.on('pageerror', e => errors.push(e.message))
    await start(page)
    await checkDraft(page)
    await checkNarrow(page)
    assert.deepEqual(errors, [])
  } finally {
    server.stdin.end()
    await browser?.close()
    const [exit] = await stopped
    assert.equal(exit, 0, '临时预览未能正常回收')
  }
  console.log('三题导读、样例对照、验收定位、桌面保存、跨页冲突、只读限制、真实试跑、窄屏切换和退出清理均通过。')
}

main().catch(error => {
  console.error(String(error.stack ?? error).replaceAll(password, '[已隐藏]'))
  process.exitCode = 1
})
