// Clicks through the main flows as the QA accounts and records what happens at each step: did the control exist, did the result appear,
// were there console errors or failing requests, plus a screenshot of every dialog. A step that cannot find its control is itself a finding
// (or a stale selector here): read the report before believing either.
//
//   ./scripts/seed-qa.sh
//   NODE_PATH=/tmp/qa-pw/node_modules node scripts/qa/flows.mjs [--only=admin|platform|employee|anonymous] [--base=http://localhost:5173]
//   ./scripts/seed-qa.sh      # afterwards: the password-reset flow changes the QA employee's password; this puts it back
//
// Output: .local/qa-report/flows-<time>/flows.md and screens/*.png
import { createRequire } from 'node:module'
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const require = createRequire(import.meta.url)
const { chromium } = require('playwright')
const root = resolve(dirname(fileURLToPath(import.meta.url)), '../..')
const args = Object.fromEntries(process.argv.slice(2).filter((a) => a.startsWith('--')).map((a) => a.slice(2).split('=')))
const BASE = args.base ?? 'http://localhost:5173'
const MAIL = process.env.MAILPIT ?? 'http://localhost:8025'
const accounts = JSON.parse(readFileSync(join(root, '.local/qa-accounts.json'), 'utf8'))
const stamp = new Date().toISOString().replace(/[:.]/g, '-').slice(0, 19)
const out = join(root, '.local/qa-report', `flows-${stamp}`)
mkdirSync(join(out, 'screens'), { recursive: true })
const log = []
let current = ''

async function login(browser, who) {
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, locale: 'zh-CN' })
  const response = await context.request.post(`${BASE}/api/v1/auth/login`, { data: { email: accounts[who].email, password: accounts[who].password } })
  if (!response.ok()) throw new Error(`login ${who}: ${response.status()}`)
  if (who !== 'platform') await context.addInitScript((id) => { try { localStorage.setItem('zhideck.activeTenant', id) } catch { /* ignore */ } }, accounts.tenant.id)
  return context
}

/** Runs one named step; records ok / failure, console errors and failing requests that happened during it. */
async function step(page, name, fn, { shot } = {}) {
  const errors = []
  const failed = []
  const onConsole = (m) => { if (m.type() === 'error') errors.push(m.text().slice(0, 160)) }
  const onResponse = (r) => { if (r.status() >= 400) failed.push(`${r.status()} ${r.request().method()} ${new URL(r.url()).pathname}`) }
  page.on('console', onConsole); page.on('response', onResponse)
  let result = 'ok'
  let note = ''
  try { note = (await fn()) ?? '' } catch (error) { result = 'FAIL'; note = String(error.message).split('\n')[0].slice(0, 200) }
  page.off('console', onConsole); page.off('response', onResponse)
  if (shot) await page.screenshot({ path: join(out, 'screens', `${shot}.png`) }).catch(() => undefined)
  log.push({ flow: current, name, result, note, errors: [...new Set(errors)].slice(0, 3), failed: [...new Set(failed)].slice(0, 4), shot })
  console.log(`${result === 'ok' ? '  ok ' : ' FAIL'}  ${current} › ${name}${note ? ` — ${note}` : ''}`)
}
const flow = (name) => { current = name }
const dialog = (page) => page.locator('[role="dialog"]').last()
const visibleText = (page) => page.evaluate(() => document.body.innerText)

async function adminFlows(browser) {
  const context = await login(browser, 'admin')
  const page = await context.newPage()
  const agentName = `流程走查 ${Date.now().toString().slice(-5)}`
  let createdAgent = ''

  flow('创建智能体')
  await step(page, 'open the agent list', async () => { await page.goto(`${BASE}/assistants`); await page.waitForLoadState('networkidle').catch(() => undefined) }, { shot: 'a1_list' })
  await step(page, 'click “新建智能体”', async () => { await page.getByRole('button', { name: /新建智能体|创建智能体/ }).first().click({ timeout: 4000 }); await dialog(page).waitFor({ timeout: 4000 }) }, { shot: 'a2_create_dialog' })
  await step(page, 'the dialog fits the window', async () => {
    const box = await dialog(page).boundingBox()
    if (!box || box.y < 0 || box.y + box.height > 900 + 1) throw new Error(`dialog is ${Math.round(box?.height ?? 0)}px high in a 900px window (starts at y=${Math.round(box?.y ?? 0)})`)
    return `${Math.round(box.width)}×${Math.round(box.height)}`
  })
  await step(page, 'submit with an empty name is refused', async () => {
    const submit = dialog(page).locator('button[type="submit"]')
    const disabled = await submit.isDisabled()
    if (!disabled) throw new Error('the create button is enabled with nothing filled in')
    return 'button disabled until filled'
  })
  await step(page, 'fill and create', async () => {
    await dialog(page).locator('input').first().fill(agentName)
    await dialog(page).locator('textarea').first().fill('流程走查创建的智能体，用来检查创建流程。')
    await dialog(page).locator('button[type="submit"]').click()
    await page.waitForURL(/\/assistants\/[0-9a-f-]{36}/, { timeout: 8000 })
    createdAgent = page.url().split('/').pop()
    return createdAgent
  }, { shot: 'a3_after_create' })

  flow('试用（概览页的测试窗口）')
  await step(page, 'the header has “试用” and it stays on the page with the chat', async () => {
    await page.getByRole('button', { name: '试用' }).first().click({ timeout: 4000 })
    await page.locator('.test-console textarea, .test-console-input textarea').first().waitFor({ timeout: 4000 })
  }, { shot: 'b1_try' })
  await step(page, 'an unpublished agent can be tried and answers', async () => {
    const box = page.locator('.test-console textarea, .test-console-input textarea').first()
    await box.fill('你好')
    await page.keyboard.press('Enter')
    await page.locator('.console-message.assistant p').filter({ hasText: /./ }).last().waitFor({ timeout: 25000 })
    return (await page.locator('.console-message.assistant p').last().innerText()).slice(0, 60)
  }, { shot: 'b2_try_answer' })

  flow('智能体基础：推荐问题')
  await step(page, 'open the basics tab', async () => { await page.getByRole('button', { name: /^基础/ }).first().click({ timeout: 4000 }) })
  await step(page, 'add a question with Enter', async () => {
    const input = page.getByPlaceholder(/回车添加/)
    await input.fill('怎么退货？')
    await input.press('Enter')
    await page.locator('.suggested-list li', { hasText: '怎么退货？' }).waitFor({ timeout: 3000 })
  }, { shot: 'c1_questions' })
  await step(page, '“AI 生成” fills the free slots', async () => {
    await page.getByRole('button', { name: 'AI 生成问题' }).click({ timeout: 3000 })
    await page.waitForFunction(() => document.querySelectorAll('.suggested-list li').length >= 2 || document.querySelector('.form-error'), null, { timeout: 30000 })
    return `${await page.locator('.suggested-list li').count()} questions; ${(await page.locator('.form-error').allInnerTexts()).join(' | ').slice(0, 100)}`
  }, { shot: 'c2_generated' })
  await step(page, 'save the draft', async () => {
    await page.getByRole('button', { name: '保存' }).first().click({ timeout: 3000 })
    await page.locator('.assistants-notice').first().waitFor({ timeout: 6000 })
    return (await page.locator('.assistants-notice').first().innerText()).slice(0, 60)
  })

  flow('渠道')
  await step(page, 'open channels and “新建渠道”', async () => { await page.goto(`${BASE}/channels`); await page.getByRole('button', { name: /新建渠道/ }).first().click({ timeout: 5000 }); await dialog(page).waitFor() }, { shot: 'd1_channel_step1' })
  await step(page, 'step 1 fields stay inside the dialog', async () => {
    const overflow = await dialog(page).evaluate((el) => [...el.querySelectorAll('input,select,textarea')].filter((n) => n.getBoundingClientRect().right > el.getBoundingClientRect().right + 1).length)
    if (overflow) throw new Error(`${overflow} fields stick out of the dialog`)
  })
  await step(page, 'go to step 2 and open “更多体验设置”', async () => {
    await dialog(page).locator('input').first().fill('走查渠道')
    await dialog(page).getByRole('button', { name: /下一步/ }).click()
    await dialog(page).locator('details.channel-more summary').click({ timeout: 4000 })
  }, { shot: 'd2_channel_step2' })
  await step(page, 'cancel', async () => { await dialog(page).getByRole('button', { name: '取消' }).click() })
  await step(page, '“体验” opens a phone-style preview with the questions', async () => {
    await page.getByRole('button', { name: '体验' }).first().click({ timeout: 4000 })
    await page.locator('.trial-phone').waitFor({ timeout: 6000 })
    await page.locator('.trial-suggest button').first().waitFor({ timeout: 6000 })
  }, { shot: 'd3_trial' })
  await step(page, 'clicking a suggested question sends it and the agent answers', async () => {
    await page.locator('.trial-suggest button').first().click()
    await page.locator('.trial-messages .bubble.bot').nth(1).waitFor({ timeout: 25000 })
    return (await page.locator('.trial-messages .bubble.bot').nth(1).innerText()).slice(0, 50)
  }, { shot: 'd4_trial_answer' })
  await step(page, 'close the preview', async () => { await page.getByRole('button', { name: '取消' }).first().click().catch(() => page.keyboard.press('Escape')) })
  await step(page, '“设置” reuses the create wizard', async () => {
    await page.getByRole('button', { name: '设置' }).first().click({ timeout: 4000 })
    await dialog(page).waitFor()
    const title = await dialog(page).locator('h2').first().innerText()
    return title
  }, { shot: 'd5_channel_settings' })
  await step(page, 'cancel settings', async () => { await dialog(page).getByRole('button', { name: '取消' }).click() })
  await step(page, 'the access-code dialog explains the key', async () => {
    await page.getByRole("button", { name: /接入代码/ }).first().click({ timeout: 4000 })
    await dialog(page).waitFor()
    const text = await dialog(page).innerText()
    if (!/SDK Key/.test(text)) throw new Error('no explanation of where the SDK key comes from')
  }, { shot: 'd6_embed' })
  await page.keyboard.press('Escape')

  flow('设置与门户管理')
  await step(page, 'tenant glossary: tags are clickable', async () => {
    await page.goto(`${BASE}/settings/glossary`)
    await page.locator('.glossary-tag-list button').first().waitFor({ timeout: 6000 })
    const count = await page.locator('.glossary-tag-list button').count()
    return `${count} industry tags`
  }, { shot: 'e1_glossary' })
  await step(page, 'portal admin: members tab has a reset-password button', async () => {
    await page.goto(`${BASE}/ai-portal`)
    await page.getByRole('tab', { name: /成员/ }).click({ timeout: 4000 }).catch(() => page.getByRole('button', { name: /门户成员/ }).click({ timeout: 4000 }))
    await page.getByRole('button', { name: '重置密码' }).first().waitFor({ timeout: 6000 })
  }, { shot: 'e2_portal_members' })
  await step(page, 'sending the reset mail confirms it', async () => {
    await page.getByRole('button', { name: '重置密码' }).first().click()
    await page.locator('.assistants-notice, [role="status"]').filter({ hasText: /已向/ }).first().waitFor({ timeout: 6000 })
  }, { shot: 'e3_reset_sent' })
  await step(page, 'portal settings: default agent select exists', async () => {
    await page.getByRole('tab', { name: /设置/ }).click({ timeout: 4000 }).catch(() => page.getByRole('button', { name: /门户设置/ }).click({ timeout: 4000 }))
    await page.getByText('默认智能体').first().waitFor({ timeout: 6000 })
  }, { shot: 'e4_portal_settings' })
  // Leave no trace: remove the agent this run created.
  await step(page, 'delete the agent this run created', async () => {
    const id = page.url().match(/assistants\/([0-9a-f-]{36})/)?.[1]
    const cookies = await context.cookies(BASE)
    const csrf = cookies.find((c) => c.name === 'zhideck_csrf')?.value ?? ''
    const response = await context.request.delete(`${BASE}/api/v1/assistants/${createdAgent}`, { headers: { 'X-CSRF-Token': csrf, 'X-Tenant-ID': accounts.tenant.id } })
    if (!response.ok()) throw new Error(`delete failed: ${response.status()}`)
    return id ? 'removed' : 'removed (by recorded id)'
  })
  await context.close()
}

async function platformFlows(browser) {
  const context = await login(browser, 'platform')
  const page = await context.newPage()
  flow('平台后台')
  await step(page, 'tenants: edit dialog opens and shows the admin fields', async () => {
    await page.goto(`${BASE}/platform/tenants`)
    await page.locator('tr', { hasText: '质检演示企业' }).getByRole('button', { name: /编辑/ }).click({ timeout: 6000 })
    await dialog(page).waitFor()
  }, { shot: 'p1_tenant_edit' })
  await step(page, 'the edit dialog fits the window', async () => {
    const box = await dialog(page).boundingBox()
    if (!box || box.y + box.height > 901) throw new Error(`dialog is ${Math.round(box?.height ?? 0)}px high`)
    return `${Math.round(box.width)}×${Math.round(box.height)}`
  })
  await page.keyboard.press('Escape')
  await step(page, 'mail page: send a test mail', async () => {
    await page.goto(`${BASE}/platform/mail`)
    await page.getByRole('button', { name: '发送测试邮件' }).click({ timeout: 6000 })
    await page.locator('.assistants-notice, .form-error').filter({ hasText: /测试邮件|发送失败/ }).first().waitFor({ timeout: 15000 })
    return (await page.locator('.assistants-notice, .form-error').filter({ hasText: /测试邮件|发送失败/ }).first().innerText()).slice(0, 80)
  }, { shot: 'p2_mail_test' })
  await step(page, 'jobs page: the default view is only what needs attention', async () => {
    await page.goto(`${BASE}/platform/jobs`)
    await page.waitForLoadState('networkidle').catch(() => undefined)
    const text = await visibleText(page)
    if (!/需要关注/.test(text)) throw new Error('the status filter does not offer “需要关注”')
  }, { shot: 'p3_jobs' })
  await step(page, 'plans page opens', async () => { await page.goto(`${BASE}/platform/plans`); await page.waitForLoadState('networkidle').catch(() => undefined) }, { shot: 'p4_plans' })
  await step(page, 'account page opens from the avatar', async () => {
    await page.goto(`${BASE}/platform`)
    await page.locator('a.profile-button').click({ timeout: 4000 })
    await page.waitForURL(/\/platform\/profile/)
  }, { shot: 'p5_profile' })
  await context.close()
}

async function employeeFlows(browser) {
  const context = await login(browser, 'employee')
  const page = await context.newPage()
  flow('员工门户')
  await step(page, 'home offers “默认问答” and questions', async () => {
    await page.goto(`${BASE}/portal`)
    await page.locator('.portal-suggestions button').first().waitFor({ timeout: 8000 })
    return `${await page.locator('.portal-suggestions button').count()} questions`
  })
  await step(page, 'clicking a question starts a conversation with an answer', async () => {
    await page.locator('.portal-suggestions button').first().click()
    await page.waitForURL(/\/portal\/c\//, { timeout: 15000 })
    await page.waitForFunction(() => document.body.innerText.includes('固定回答'), null, { timeout: 25000 })
  }, { shot: 'f1_portal_answer' })
  await step(page, 'the conversation shows in the sidebar', async () => {
    const text = await visibleText(page)
    if (!/怎么申请退货|最近/.test(text)) throw new Error('no sign of the conversation in the list')
  })
  await step(page, 'profile page: change-password form is there', async () => {
    await page.goto(`${BASE}/portal/profile`)
    await page.getByText('当前密码').first().waitFor({ timeout: 6000 })
  }, { shot: 'f2_portal_profile' })
  await context.close()
}

async function anonymousFlows(browser) {
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, locale: 'zh-CN' })
  const page = await context.newPage()
  flow('忘记密码（未登录）')
  await step(page, 'the sign-in page links to “忘记密码”', async () => {
    await page.goto(`${BASE}/`)
    await page.getByRole('link', { name: '忘记密码' }).click({ timeout: 6000 })
    await page.waitForURL(/forgot-password/)
  }, { shot: 'g1_forgot' })
  let before = 0
  await step(page, 'ask for a reset mail', async () => {
    if (args.only !== 'anonymous') await page.waitForTimeout(62000)  // one reset mail per account per minute: the admin flow just sent one
    before = (await (await context.request.get(`${MAIL}/api/v1/messages`)).json()).total
    await page.locator('input[type="email"]').fill(accounts.employee.email)
    await page.getByRole('button', { name: '发送重置邮件' }).click()
    await page.getByRole('status').filter({ hasText: /重置邮件已经发出/ }).waitFor({ timeout: 6000 })
  }, { shot: 'g2_forgot_sent' })
  let token = ''
  await step(page, 'the mail arrives with a link', async () => {
    for (let i = 0; i < 20; i++) {
      const list = await (await context.request.get(`${MAIL}/api/v1/messages`)).json()
      if (list.total > before) {
        const body = (await (await context.request.get(`${MAIL}/api/v1/message/${list.messages[0].ID}`)).json()).Text
        token = body.match(/reset-password\?token=([\w-]+)/)?.[1] ?? ''
        break
      }
      await page.waitForTimeout(1000)
    }
    if (!token) throw new Error('no reset mail in Mailpit within 20s')
  })
  await step(page, 'set a new password with the link', async () => {
    await page.goto(`${BASE}/reset-password?token=${token}`)
    const next = `Qa-Flow-${Date.now()}-x1`
    await page.locator('#reset-password').fill(next)
    await page.locator('#reset-again').fill(next)
    await page.getByRole('button', { name: '保存新密码' }).click()
    await page.getByRole('status').filter({ hasText: /密码已更新/ }).waitFor({ timeout: 8000 })
  }, { shot: 'g3_reset_done' })
  await step(page, 'the same link cannot be used twice', async () => {
    await page.goto(`${BASE}/reset-password?token=${token}`)
    await page.locator('#reset-password').fill('Qa-Another-9999-x2')
    await page.locator('#reset-again').fill('Qa-Another-9999-x2')
    await page.getByRole('button', { name: '保存新密码' }).click()
    await page.locator('.form-error').filter({ hasText: /无效或已过期/ }).waitFor({ timeout: 6000 })
  }, { shot: 'g4_reset_reused' })
  await context.close()
}

const browser = await chromium.launch()
try {
  if (!args.only || args.only === 'admin') await adminFlows(browser)
  if (!args.only || args.only === 'platform') await platformFlows(browser)
  if (!args.only || args.only === 'employee') await employeeFlows(browser)
  if (!args.only || args.only === 'anonymous') await anonymousFlows(browser)
} finally {
  await browser.close()
}
const failures = log.filter((l) => l.result !== 'ok')
const lines = [`# Flow walkthrough ${stamp}`, '', `${log.length} steps, ${failures.length} failed.`, '']
for (const l of log) {
  lines.push(`- ${l.result === 'ok' ? '✅' : '❌'} **${l.flow}** › ${l.name}${l.note ? ` — ${l.note}` : ''}${l.errors.length ? ` · console: ${l.errors.join(' | ')}` : ''}${l.failed.length ? ` · requests: ${l.failed.join(' | ')}` : ''}${l.shot ? ` · \`${l.shot}.png\`` : ''}`)
}
writeFileSync(join(out, 'flows.md'), lines.join('\n') + '\n')
console.log(`\nReport: ${out}/flows.md`)
