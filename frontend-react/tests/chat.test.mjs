import { before, after, test } from 'node:test'
import assert from 'node:assert/strict'
import { createServer } from 'vite'
import react from '@vitejs/plugin-react'
import tailwind from '@tailwindcss/vite'
import { chromium } from 'playwright-core'

let server, browser
before(async () => {
  // No backend proxy, even if a test forgets to mock a route.
  server = await createServer({ configFile: false, plugins: [react(), tailwind()],
    server: { host: '127.0.0.1', port: 5188, hmr: false }, logLevel: 'error' })
  await server.listen()
  browser = await chromium.launch({ channel: 'chrome', headless: true })
})
after(async () => { await browser?.close(); await server?.close() })

const session = { session_id: crypto.randomUUID(), session_token: 'test-only',
  display_name: 'Employee', profile: 'employee', demo: true }
const workflow_id = crypto.randomUUID()
const source = { source_id: 'S1', document_id: 'ENG001', chunk_id: 'chunk1', department: 'engineering',
  title: 'Engineering Workflow', heading_path: ['Workflow', 'Review'], line_start: 12, line_end: 15,
  source_url: 'https://example.org/public' }
function workflow(overrides = {}) {
  const question = 'Explain review'
  const answer = '**Review** carefully. <img src=x onerror=alert(1)>'
  return { session_id: session.session_id, workflow_id, question_id: workflow_id, question,
    answer, answer_type: 'knowledge_base', answer_status: 'answered', citations: [source],
    rag_attempt_count: 1, max_rag_attempts: 3, workflow_status: 'awaiting_feedback',
    pending_action: 'feedback', feedback_action_id: crypto.randomUUID(), clarification_question: null,
    history: [{role: 'user', text: question}, {role: 'assistant', text: answer}],
    ticket_id: null, ticket: null, latency_ms: 50, ...overrides }
}

async function setup(t, respond, viewport = {width: 1200, height: 800}) {
  const page = await browser.newPage({ viewport })
  const calls = [], errors = []
  page.setDefaultTimeout(5000)
  page.on('pageerror', error => errors.push(error.message))
  t.after(async () => { await page.close(); assert.deepEqual(errors, []) })
  await page.route('**/api/v1/**', async route => {
    const req = route.request()
    const path = new URL(req.url()).pathname.slice('/api/v1/'.length)
    const call = { path, method: req.method(), headers: req.headers(), body: req.postDataJSON() }
    calls.push(call)
    const response = await respond?.(call, calls) ?? (path === 'sessions'
      ? { status: 201, json: session } : { json: workflow() })
    if (response === 'offline') return route.abort()
    await route.fulfill(response)
  })
  await page.goto(server.resolvedUrls.local[0])
  const input = page.getByLabel('Message', { exact: true })
  await input.waitFor()
  const send = async (text = 'Explain review') => { await input.fill(text); await input.press('Enter') }
  const see = text => page.getByText(text).first().waitFor()
  return { page, calls, send, see, input }
}

test('lazy session, duplicate protection, real payload, safe Markdown and source links', async t => {
  let release
  const wait = new Promise(resolve => { release = resolve })
  const {page, calls, input, see} = await setup(t, async ({path}) => { if (path === 'chat') await wait })
  assert.equal(calls.length, 0)
  await input.fill('  Explain review  ')
  await input.evaluate(el => { el.form.requestSubmit(); el.form.requestSubmit() })
  await see('Preparing answer')
  assert.ok(await input.isDisabled())
  release()
  await see('Attempt 1/3')
  assert.deepEqual(calls.map(c => [c.method,c.path]), [['POST','sessions'],['POST','chat']])
  assert.deepEqual(calls[0].body, {profile:'employee'})
  assert.equal(calls[0].headers.authorization, undefined)
  assert.equal(calls[1].headers.authorization, 'Bearer test-only')
  assert.equal(calls[1].headers['x-retry-failed'], undefined)
  assert.match(calls[1].body.request_id, /^[a-f0-9-]{36}$/)
  assert.deepEqual(calls[1].body, {question:'Explain review', department:null, request_id:calls[1].body.request_id})
  assert.equal(await page.locator('.markdown strong').innerText(), 'Review')
  assert.equal(await page.locator('.markdown img').count(), 0)
  await page.locator('summary').click()
  await see('Lines 12–15')
  assert.equal(await page.locator('.source a').getAttribute('href'), source.source_url)
  assert.ok(!(await page.content()).includes('test-only'))
  assert.ok(!(await page.evaluate(() => JSON.stringify(localStorage))).includes('test-only'))
})

test('restore on reload, retain answer on failed refresh, then show latest clarification once', async t => {
  let reads = 0
  const prompt = 'Which team do you mean?'
  const {page, calls, send, see} = await setup(t, ({method}) => {
    if (method === 'GET') {
      if (++reads === 2) return 'offline'
      const view = workflow({ rag_attempt_count: 2 })
      if (reads === 3) return {json:{...view, workflow_status:'awaiting_clarification',
        pending_action:'clarification', clarification_question:prompt,
        history:[...view.history, {role:'assistant',text:prompt}]}}
      return {json:view}
    }
  })
  await send()
  await see('Attempt 1/3')
  await page.reload()
  await see('Attempt 2/3')
  assert.equal(calls[2].path, 'chat/' + workflow_id)
  assert.equal(calls[2].headers.authorization, 'Bearer test-only')
  await page.getByLabel('Refresh workflow').click()
  await see('Cannot reach')
  await see('Attempt 2/3')
  await page.getByLabel('Refresh workflow').click()
  await see('awaiting clarification')
  assert.equal(await page.getByText(prompt).count(), 1)
  assert.ok(await page.getByPlaceholder('Add details…').isEnabled())
  assert.ok(await page.getByRole('button', { name: 'Send clarification' }).isDisabled())
  assert.equal(calls.filter(c => c.method === 'POST').length, 2)
})

test('insufficient evidence on mobile has no invented citations', async t => {
  const answer = 'Need more documentation.'
  const {send, see, page} = await setup(t, ({path}) => path === 'chat' ? {json:workflow({
    answer, answer_status:'insufficient_evidence', citations:[], history:[{role:'user',text:'Explain review'},{role:'assistant',text:answer}]
  })} : undefined, {width: 360, height: 740})
  await send()
  await see('Insufficient evidence')
  assert.equal(await page.locator('summary').count(), 0)
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
})

test('429 preserves the request across reload, honors Retry-After and never auto-posts', async t => {
  const {send, see, page, calls} = await setup(t, ({path}, list) => {
    if (path === 'chat' && list.length === 2) return {status:429, headers:{'Retry-After':'2'},json:{workflow_id}}
    if (path.startsWith('chat/')) return {json:workflow({workflow_status:'failed',answer:null,answer_type:null,
      answer_status:null,citations:[],history:[],rag_attempt_count:0,pending_action:null})}
  })
  await send()
  await see('Rate limit')
  const retry = page.getByText('Retry same request')
  assert.ok(await retry.isDisabled())
  await page.reload()
  await see('failed')
  await retry.click()
  await see('Attempt 1/3')
  assert.equal(calls.length,4)
  assert.deepEqual(calls[3].body, calls[1].body)
  assert.equal(calls[3].headers['x-retry-failed'],'1')
})

test('lost response without ID is retried only on click with the exact payload', async t => {
  const {send, see, page, calls} = await setup(t, (_, list) => list.length === 2 ? 'offline' : undefined)
  await send()
  await see('Cannot reach')
  await page.getByText('Retry same request').click()
  await see('Attempt 1/3')
  assert.equal(calls.length,3)
  assert.deepEqual(calls[1].body, calls[2].body)
})

test('502 with workflow ID checks the checkpoint without generating again', async t => {
  const {send, see, calls} = await setup(t, ({path}) => path === 'chat' ? {status:502,json:{workflow_id}} : undefined)
  await send()
  await see('Attempt 1/3')
  assert.deepEqual(calls.map(c => c.path), ['sessions','chat','chat/'+workflow_id])
})

test('401 clears the session, next explicit send creates a new one', async t => {
  const {send, see, calls} = await setup(t, (_,list) => list.length === 2 ? {status:401,json:{}} : undefined)
  await send()
  await see('session expired')
  await send()
  await see('Attempt 1/3')
  assert.deepEqual(calls.map(c => c.path), ['sessions','chat','sessions','chat'])
})

test('new chat ignores a late response while retaining its session', async t => {
  let release
  const wait = new Promise(resolve => { release = resolve })
  const {page, send, see, calls} = await setup(t, async ({body, path}) => {
    if (path === 'chat' && body.question === 'Old question') {
      await wait
      return {json:workflow({workflow_status:'resolved'})}
    }
  })
  await send('Old question')
  await see('Preparing answer')
  await page.locator('.desktop-rail .primary').click()
  await send()
  await see('awaiting feedback')
  const finished = page.waitForResponse('**/api/v1/chat')
  release()
  await finished
  await page.evaluate(() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r))))
  assert.equal(await page.getByText('resolved').count(),0)
  assert.equal(calls.length,3)
  assert.notEqual(calls[1].body.request_id,calls[2].body.request_id)
})

test('profile change discards prior credentials and never adds access groups to a question', async t => {
  const {page, calls, send, see} = await setup(t, ({path, body}) => {
    if (path === 'sessions' && body.profile === 'hr') return {status:201,json:{...session,
      profile:'hr',display_name:'HR',session_token:'other-test-session'}}
  })
  await send()
  await see('Attempt 1/3')
  await page.getByLabel('Settings').click()
  await page.getByLabel('Demo profile').selectOption('hr')
  await page.getByText('Reset session',{exact:true}).click()
  await send()
  await see('Attempt 1/3')
  assert.deepEqual(calls[2].body,{profile:'hr'})
  assert.equal(calls[3].headers.authorization,'Bearer other-test-session')
  assert.deepEqual(Object.keys(calls[3].body).sort(),['department','question','request_id'])
})

test('sanitized HTTP failures and invalid response JSON', async t => {
  const cases = [[400,'Invalid request'], [403,'not allowed'], [404,'unavailable to your session'],
    [409,'still be processing'], [422,'length limit'], [502,'failed validation'],
    [503,'backend service is unavailable'], [200,'unexpected response']]
  let index = 0
  const {page, send, see} = await setup(t, ({path}) => path === 'chat'
    ? {status: cases[index][0], body:'private-error-details'} : undefined)
  for (const [,message] of cases) {
    await send()
    await see(message)
    if (cases[index][0] === 422) assert.equal(await page.getByLabel('Message', {exact:true}).inputValue(), 'Explain review')
    assert.ok(!(await page.content()).includes('private-error-details'))
    await page.locator('.desktop-rail .primary').click()
    index++
  }
})

test('chat timeout keeps pending question without automatic retries', async t => {
  const {page, send, see, calls} = await setup(t, async ({path}) => {
    if (path === 'chat') await new Promise(resolve => setTimeout(resolve, 400))
  })
  await page.evaluate(() => {
    const original = AbortSignal.timeout.bind(AbortSignal)
    AbortSignal.timeout = ms => original(ms === 180000 ? 100 : ms)
  })
  await send()
  await see('timed out')
  await see('Retry same request')
  assert.equal(calls.length, 2)
})

test('settings checks readiness independently from chat', async t => {
  const {page, see, calls} = await setup(t)
  await page.route('**/health', route => route.fulfill({json:{status:'degraded'}}))
  await page.getByLabel('Settings').click()
  await page.getByText('Check connection').click()
  await see('Backend reachable · degraded')
  assert.equal(calls.length,0)
})

test('switching while a session opens shares one session and sends only the new question', async t => {
  let release
  const wait = new Promise(resolve => { release = resolve })
  const {page, send, see, calls} = await setup(t, async ({path}) => { if (path === 'sessions') await wait })
  await send('Abandoned question')
  await see('Connecting demo session')
  await page.locator('.desktop-rail .primary').click()
  await send()
  release()
  await see('Attempt 1/3')
  assert.deepEqual(calls.map(c => c.path), ['sessions', 'chat'])
  assert.equal(calls[1].body.question, 'Explain review')
})

test('permission changes clear the old answer and citations', async t => {
  const {page, send, see} = await setup(t, ({method}) => method === 'GET' ? {status:404,json:{}} : undefined)
  await send()
  await see('Attempt 1/3')
  await page.getByLabel('Refresh workflow').click()
  await see('unavailable to your session')
  assert.equal(await page.locator('.answer, .source').count(), 0)
})

// Phase 16 fixtures mirror the public API. History contains text only.
const user = text => ({role:'user', text})
const assistant = text => ({role:'assistant', text})
const button = (page, name) => page.getByRole('button', {name, exact: typeof name === 'string'})
const feedbackPath = 'chat/' + workflow_id + '/feedback'
const clarificationPath = 'chat/' + workflow_id + '/clarification'
const escalatePath = 'chat/' + workflow_id + '/escalate'
const finished = {pending_action:null, feedback_action_id:null, clarification_question:null}
const failed = {...finished, workflow_status:'failed'}
const first = workflow()
const second = workflow({rag_attempt_count:2, answer:first.answer,
  citations:[{...source, title:'Another reference', line_start:24, line_end:30}],
  history:[...first.history, user('no — More detail'), assistant(first.answer)]})
const prompt = 'Which review do you mean?'
const clarify = {...second, workflow_status:'awaiting_clarification', pending_action:'clarification',
  clarification_question:prompt, feedback_action_id:crypto.randomUUID(),
  history:[...second.history, user('no'), assistant(prompt)]}
const third = workflow({rag_attempt_count:3, answer:'The evidence remains insufficient after clarification.',
  citations:[], answer_status:'insufficient_evidence',
  history:[...clarify.history, user('Design review'), assistant('The evidence remains insufficient after clarification.')]})
const general = workflow({rag_attempt_count:3, answer_type:'general_ai', answer:'Use a checklist.',
  citations:[], history:[...third.history, user('no'), assistant('Use a checklist.')]})

function ticketFor(view, reason) {
  return {ticket_id:crypto.randomUUID(), question_id:workflow_id, assigned_department:'engineering',
    status:'simulated_open', simulated:true, rag_attempt_count:view.rag_attempt_count,
    escalation_reason:reason, confirmation:'Simulated support request recorded. No real team was contacted.'}
}
function escalated(view, ticket, text = 'no') {
  return {...view, ...finished, workflow_status:'escalated', ticket, ticket_id:ticket.ticket_id,
    history:[...view.history, user(text)]}
}
async function reject(page, reason = '') {
  await button(page, 'No').click()
  if (reason) await page.getByLabel('What was missing?').fill(reason)
  await button(page, 'Submit feedback').click()
}
function checkAction(call, view, path, fields = {}) {
  assert.equal(call.method,'POST')
  assert.equal(call.path,path)
  assert.equal(call.headers.authorization,'Bearer test-only')
  assert.equal(call.headers['x-retry-failed'],undefined)
  assert.match(call.body.request_id, /^[a-f0-9-]{36}$/)
  assert.deepEqual(call.body,{request_id:call.body.request_id,feedback_action_id:view.feedback_action_id,...fields})
}

test('Yes resolves Attempt 1 and removes pending interactions', async t => {
  const {page, send, see, calls} = await setup(t, ({path}) => {
    if (path === 'chat') return {json:first}
    if (path === feedbackPath) return {json:{...first,...finished,workflow_status:'resolved',
      history:[...first.history,user('yes')]}}
  })
  await send()
  await button(page, 'Yes').click()
  await see('resolved')
  checkAction(calls[2],first,feedbackPath,{satisfied:true})
  assert.equal(await page.locator('.feedback').count(),0)
  assert.equal(await page.locator('summary').count(),1)
})

test('three attempts, reload at clarification, insufficient evidence, General AI, then simulated ticket', async t => {
  const ticket = ticketFor(general,'General guidance rejected')
  const sequence = [first,second,clarify,third,general,escalated(general,ticket)]
  let index = -1
  const {page,send,see,calls} = await setup(t, ({method,path}) => {
    if (path !== 'sessions') return {json:sequence[method === 'GET' ? index : ++index]}
  }, {width:360,height:740})
  await send()
  await reject(page,'  More detail  ')
  await see('Attempt 2/3')
  await reject(page)
  await see(prompt)
  await page.reload()
  await see(prompt)
  assert.equal(await page.getByText(prompt).count(),1)
  assert.equal(await page.locator('.answer').count(),2)
  await page.getByPlaceholder('Add details…').fill('  Design review ')
  await button(page,'Send clarification').click()
  await see('Attempt 3/3')
  await see('Insufficient evidence')
  await reject(page)
  await see('General AI guidance — not verified against company documentation.')
  await see('Are you satisfied')
  await page.reload()
  await see('Use a checklist')
  assert.equal(await page.locator('.answer').count(),4)
  assert.equal(await page.locator('summary').count(),2)
  assert.equal(await page.locator('.general summary').count(),0)
  assert.equal(await page.getByText('Attempt 3/3').count(),1)
  assert.equal(await page.getByText('Attempt 4/3').count(),0)
  for (const summary of await page.locator('summary').all()) await summary.click()
  await see('Lines 12–15')
  await see('Lines 24–30')
  await reject(page)
  await see(ticket.ticket_id)
  await see(ticket.escalation_reason)
  await see(ticket.confirmation)
  assert.equal(await button(page,'Yes').count(),0)
  assert.ok(await page.evaluate(() => {
    const region = document.querySelector('[aria-label="Conversation"]')
    return region.scrollWidth <= region.clientWidth
  }))
  const actions = calls.filter(c => c.method === 'POST').slice(2)
  assert.equal(actions.length,5)
  assert.equal(new Set(actions.map(c => c.body.request_id)).size,5)
  checkAction(actions[0],first,feedbackPath,{satisfied:false,reason:'More detail'})
  checkAction(actions[1],second,feedbackPath,{satisfied:false})
  checkAction(actions[2],clarify,clarificationPath,{clarification:'Design review'})
  checkAction(actions[3],third,feedbackPath,{satisfied:false})
  checkAction(actions[4],general,feedbackPath,{satisfied:false})
})

test('backend can skip General AI and show its exact reason and triage status', async t => {
  const ticket = {...ticketFor(third,'General AI was skipped because safe public guidance was unavailable.'),
    assigned_department:null,status:'simulated_triage'}
  const {page,send,see,calls} = await setup(t, ({path}) => {
    if (path === 'chat') return {json:third}
    if (path === feedbackPath) return {json:escalated(third,ticket)}
  })
  await send()
  await reject(page)
  await see(ticket.escalation_reason)
  await see('simulated triage')
  assert.equal(await page.locator('.general').count(),0)
  assert.equal(calls.length,3)
})

test('explicit support during clarification locks double clicks and restores the ticket from GET', async t => {
  const ticket = ticketFor(clarify,'Human requested')
  let release
  const wait = new Promise(resolve => { release = resolve })
  const {page,send,see,calls} = await setup(t, async ({path,method}) => {
    if (path === 'chat') return {json:clarify}
    if (path === escalatePath) { await wait; return {json:ticket} }
    if (method === 'GET') return {json:escalated(clarify,ticket,'human')}
  })
  await send()
  const support = button(page,/Request human support/)
  await support.evaluate(el => { el.click(); el.click() })
  await see('Requesting simulated support')
  assert.ok(await support.isDisabled())
  release()
  await see(ticket.ticket_id)
  await page.reload()
  await see(ticket.ticket_id)
  await see('Engineering')
  checkAction(calls[2],clarify,escalatePath)
  assert.deepEqual(calls.slice(3).map(c => c.method),['GET','GET'])
  assert.equal(await support.count(),0)
})

test('a confirmed support ticket survives a failed status read without a second POST', async t => {
  const ticket = ticketFor(first,'Human requested')
  const {page,send,see,calls} = await setup(t, ({path,method}) => {
    if (path === 'chat') return {json:first}
    if (path === escalatePath) return {json:ticket}
    if (method === 'GET') return {status:503,json:{}}
  })
  await send()
  await button(page,/Request human support/).click()
  await see('backend service is unavailable')
  await see(ticket.ticket_id)
  assert.equal(await button(page,/Request human support|Retry same request/).count(),0)
  assert.equal(calls.length,4)
})

test('409 reconciles stale feedback with a read, then uses the new action ID', async t => {
  const {page,send,see,calls} = await setup(t, ({path,method}, list) => {
    if (path === 'chat') return {json:first}
    if (method === 'GET') return {json:second}
    if (path === feedbackPath) return list.length === 3 ? {status:409,json:{}} :
      {json:{...second,...finished,workflow_status:'resolved'}}
  })
  await send()
  await reject(page)
  await see('Attempt 2/3')
  assert.equal(await button(page,'Retry same request').count(),0)
  await button(page,'Yes').click()
  await see('resolved')
  assert.equal(calls[3].method,'GET')
  checkAction(calls[4],second,feedbackPath,{satisfied:true})
})

test('429 on feedback keeps the exact payload across refresh and blocks duplicate submissions', async t => {
  const {page,send,see,calls} = await setup(t, ({path,method}, list) => {
    if (path === 'chat' || method === 'GET') return {json:first}
    if (path === feedbackPath) return list.length === 3 ? {status:429,headers:{'Retry-After':'2'},json:{}} : {json:second}
  })
  await send()
  await button(page,'No').click()
  await page.getByLabel('What was missing?').fill('More detail')
  await button(page,'Submit feedback').evaluate(el => { el.click(); el.click() })
  await see('Rate limit')
  assert.ok(await button(page,'Retry same request').isDisabled())
  await page.reload()
  await see('Retry same request')
  assert.ok(await button(page,'Yes').isDisabled())
  await button(page,'Retry same request').click()
  await see('Attempt 2/3')
  assert.equal(calls.length,5)
  assert.deepEqual(calls[2].body,calls[4].body)
})

for (const status of [502,503]) test(status + ' during clarification preserves failed checkpoint and manual retry', async t => {
  const {page,send,see,calls} = await setup(t, ({path,method}, list) => {
    if (path === 'chat') return {json:clarify}
    if (method === 'GET') return {json:{...clarify,...failed,history:[...clarify.history,user('Design review')]}}
    if (path === clarificationPath) return list.length === 3 ? {status,json:{}} : {json:third}
  })
  await send()
  await page.getByPlaceholder('Add details…').fill('Design review')
  await button(page,'Send clarification').click()
  await see('workflow paused')
  await see('Attempt 2/3')
  assert.equal(calls.length,4)
  await button(page,'Retry same request').click()
  await see('Attempt 3/3')
  assert.deepEqual(calls[2].body,calls[4].body)
})

test('lost feedback response with an advanced checkpoint does not replay generation', async t => {
  const {page,send,see,calls} = await setup(t, ({path,method}) => {
    if (path === 'chat') return {json:first}
    if (method === 'GET') return {json:second}
    if (path === feedbackPath) return 'offline'
  })
  await send()
  await reject(page)
  await see('Attempt 2/3')
  assert.equal(await button(page,'Retry same request').count(),0)
  assert.equal(calls.length,4)
})

test('expiration during feedback removes old session, citations and pending request', async t => {
  const {page,send,see} = await setup(t, ({path}) => path === feedbackPath ? {status:401,json:{}} : undefined)
  await send()
  await button(page,'Yes').click()
  await see('session expired')
  assert.equal(await page.locator('.answer, .source').count(),0)
  assert.equal(await page.evaluate(() => sessionStorage.getItem('nexus-current')),null)
})

test('mismatched session, workflow and ticket IDs never display another user’s content', async t => {
  for (const mismatch of ['session_id','workflow_id','ticket']) {
    const {page,send,see} = await setup(t, ({path,method}) => {
      if (path === 'chat' || method === 'GET') return {json:first}
      if (path === escalatePath) return {json:{...ticketFor(first,'private'),question_id:crypto.randomUUID()}}
      if (path === feedbackPath) return {json:{...second,[mismatch]:crypto.randomUUID(),answer:'private',
        history:[assistant('private')]}}
    })
    await send()
    await button(page,mismatch === 'ticket' ? /Request human support/ : 'Yes').click()
    await see('Retry same request')
    assert.equal(await page.getByText('private').count(),0)
  }
})

// Phase 17. A workflow is fetched by ID only. No list, rename or delete route exists.
function savedChat(question, answer) {
  const id = crypto.randomUUID()
  return workflow({question,answer,workflow_id:id,question_id:id,history:[user(question),assistant(answer)]})
}
const alpha = savedChat('Travel expenses abroad','Travel answer')
const beta = savedChat('Laptop setup','Laptop answer')
const saved = [alpha,beta]
function chatResponse({path,body}) {
  const view = saved.find(item => path === 'chat' ? item.question === body.question : path === 'chat/'+item.workflow_id)
  if (view) return {json:view}
}
async function createPair({page,send,see}) {
  await send(alpha.question)
  await see(alpha.answer)
  await button(page,'New chat').click()
  await send(beta.question)
  await see(beta.answer)
}

test('multiple saved chats survive refresh, restore by ID and reuse the authenticated session', async t => {
  const ui = await setup(t,chatResponse)
  const {page,calls,see} = ui
  await see('No saved chats yet')
  await createPair(ui)
  await see('Today')
  await page.reload()
  await see(beta.answer)
  await button(page,alpha.question).click()
  await see(alpha.answer)
  assert.equal(await button(page,alpha.question).getAttribute('aria-current'),'page')
  assert.equal(await page.getByText(beta.answer).count(),0)
  assert.equal(calls.filter(c => c.path === 'sessions').length,1)
  assert.equal(calls.filter(c => c.method === 'POST').length,3)
  assert.equal(calls.at(-1).path,'chat/'+alpha.workflow_id)
  assert.equal(calls.at(-1).headers.authorization,'Bearer test-only')
  assert.ok(await button(page,'Yes').isEnabled())
  assert.ok(!(await page.evaluate(() => JSON.stringify(localStorage))).includes('Travel'))
})

test('rename, case-insensitive title and original-question search, clear, remove only from this tab', async t => {
  const ui = await setup(t,chatResponse)
  const {page,see,calls} = ui
  await createPair(ui)
  await button(page,'Options for '+alpha.question).click()
  await button(page,'Rename').click()
  await page.getByLabel('Conversation title').fill('My Trip')
  await button(page,'Save').click()
  await page.reload()
  await button(page,'My Trip').waitFor()
  const search = page.getByRole('textbox',{name:'Search chats'})
  for (const term of ['my TRIP','ABROAD']) {
    await search.fill(term)
    await button(page,'My Trip').waitFor()
    assert.equal(await button(page,beta.question).count(),0)
  }
  await search.fill('missing')
  await see('No matching chats')
  await button(page,'Clear search').click()
  await button(page,'Options for My Trip').click()
  await button(page,'Remove').click()
  await see('conversation stays on the server')
  await button(page,'Remove here').click()
  await page.reload()
  await see(beta.answer)
  assert.equal(await button(page,'My Trip').count(),0)
  assert.ok(calls.every(c => ['GET','POST'].includes(c.method)))
  assert.equal(calls.filter(c => c.method === 'POST').length,3)
})

test('removing active chat clears its UI and preserves other chats and credentials', async t => {
  const ui = await setup(t,chatResponse)
  const {page,see} = ui
  await createPair(ui)
  await button(page,'Options for '+beta.question).click()
  await button(page,'Remove').click()
  await button(page,'Remove here').click()
  await page.getByLabel('Message',{exact:true}).waitFor()
  await button(page,alpha.question).click()
  await see(alpha.answer)
  assert.equal(await button(page,beta.question).count(),0)
})

test('unauthorized saved conversations disappear from history, storage and search', async t => {
  const ui = await setup(t, call => call.method === 'GET' && call.path.endsWith(alpha.workflow_id)
    ? {status:404,json:{}} : chatResponse(call))
  const {page,see} = ui
  await createPair(ui)
  await button(page,alpha.question).click()
  await see('unavailable to your session')
  await page.getByRole('textbox',{name:'Search chats'}).fill('abroad')
  await see('No matching chats')
  assert.ok(!(await page.evaluate(() => JSON.stringify(sessionStorage))).includes(alpha.workflow_id))
  assert.equal(await page.locator('.answer, .source').count(),0)
})

test('reload hides titles until authorized and prunes inaccessible inactive workflows', async t => {
  let release
  const wait = new Promise(resolve => { release = resolve })
  const ui = await setup(t, async call => {
    if (call.method === 'GET' && call.path.endsWith(alpha.workflow_id)) {
      await wait
      return {status:403,json:{}}
    }
    return chatResponse(call)
  })
  await createPair(ui)
  await ui.page.reload()
  await ui.see(beta.answer)
  assert.equal(await button(ui.page,alpha.question).count(),0)
  release()
  await ui.page.getByLabel('Checking saved chats').first().waitFor({state:'hidden'})
  assert.equal(await button(ui.page,alpha.question).count(),0)
})

test('profile reset clears the prior index and does not restore another session', async t => {
  const other = {...session,session_id:crypto.randomUUID(),profile:'finance',display_name:'Finance',session_token:'other'}
  const ui = await setup(t, call => {
    if (call.path === 'sessions' && call.body.profile === 'finance') return {json:other}
    if (call.headers.authorization === 'Bearer other') return {json:{...savedChat('Budget','New session answer'),session_id:other.session_id}}
    return chatResponse(call)
  })
  await createPair(ui)
  const {page,send,see} = ui
  await page.getByLabel('Settings').click()
  await page.getByLabel('Demo profile').selectOption('finance')
  await button(page,'Reset session').click()
  await see('No saved chats yet')
  await send('Budget')
  await see('New session answer')
  assert.equal(await button(page,beta.question).count(),0)
  assert.ok(!(await page.evaluate(() => JSON.stringify(sessionStorage))).includes(alpha.question))
})

test('switch during generation saves the late result without replacing the current conversation', async t => {
  let release
  const wait = new Promise(resolve => { release = resolve })
  const {page,send,see} = await setup(t, async call => {
    if (call.path === 'chat' && call.body.question === beta.question) await wait
    return chatResponse(call)
  })
  await send(alpha.question)
  await see(alpha.answer)
  await button(page,'New chat').click()
  await send(beta.question)
  await see('Preparing answer')
  await button(page,alpha.question).click()
  await see(alpha.answer)
  release()
  await button(page,beta.question).waitFor()
  assert.equal(await page.getByText(beta.answer).count(),0)
  await button(page,beta.question).click()
  await see(beta.answer)
})

test('switching restores clarification, citations and the exact pending action', async t => {
  let view = first
  const {page,send,see,calls} = await setup(t, call => {
    if (call.path === feedbackPath) view = view === first ? second : clarify
    if (call.path === clarificationPath) view = third
    if (call.path !== 'sessions') return chatResponse(call) ?? {json:view}
  })
  await send()
  await reject(page)
  await see('Attempt 2/3')
  await reject(page)
  await see(prompt)
  await button(page,'New chat').click()
  await send(beta.question)
  await see(beta.answer)
  await page.reload()
  await button(page,first.question).click()
  await see(prompt)
  assert.equal(await page.locator('summary').count(),2)
  await page.getByPlaceholder('Add details…').fill('Design review')
  await button(page,'Send clarification').click()
  await see('Attempt 3/3')
  checkAction(calls.at(-1),clarify,clarificationPath,{clarification:'Design review'})
})

const openTicket = {...ticketFor(first,'Human requested'),created_at:'2026-01-05T12:30:00Z'}
const triage = {...ticketFor(alpha,'General guidance rejected'),assigned_department:null,
  status:'simulated_triage',created_at:'2026-01-06T08:00:00+00:00'}
async function dashboard(t, handler, viewport) {
  const ui = await setup(t, call => call.path.startsWith('tickets') ? handler(call) : chatResponse(call),viewport)
  await ui.send(alpha.question)
  await ui.see(alpha.answer)
  if (viewport) await button(ui.page,'Open navigation').click()
  await button(ui.page,'My Tickets').click()
  return ui
}

test('ticket list, filters, authorized detail and local timezone rendering on mobile', async t => {
  const {page,see,calls} = await dashboard(t, ({path}) => ({json:path === 'tickets' ? [openTicket,triage] : openTicket}),
    {width:360,height:740})
  await see('2 total')
  await see('All support requests are simulated')
  assert.equal(await page.locator('time').first().innerText(),
    await page.evaluate(time => new Date(time).toLocaleString(),openTicket.created_at))
  await page.getByLabel('Department',{exact:true}).selectOption({label:'Engineering'})
  assert.equal(await page.locator('.ticket-row').count(),1)
  await page.getByLabel('Status',{exact:true}).selectOption({label:'Triage'})
  await see('No tickets match')
  await page.getByLabel('Status',{exact:true}).selectOption({label:'Open'})
  await button(page,'Open ticket '+openTicket.ticket_id).click()
  await see('Ticket details')
  await see(openTicket.confirmation)
  assert.equal(await page.locator('time').getAttribute('datetime'),openTicket.created_at)
  assert.equal(calls.at(-1).path,'tickets/'+openTicket.ticket_id)
  assert.ok(calls.slice(2).every(c => c.method === 'GET' && c.headers.authorization === 'Bearer test-only'))
  assert.ok(await page.locator('.tickets').evaluate(el => el.scrollWidth <= el.clientWidth))
  await button(page,'All tickets').click()
  await see('2 total')
  await button(page,'Back to chat').click()
  await see(alpha.answer)
})

test('ticket dashboard with no session or no records invents no tickets', async t => {
  const {page,see,calls,send} = await setup(t, ({path}) => path === 'tickets' ? {json:[]} : undefined)
  await button(page,'My Tickets').click()
  await see('Start a chat to open')
  assert.equal(calls.length,0)
  await button(page,'Back to chat').click()
  await send()
  await see('Attempt 1/3')
  await button(page,'My Tickets').click()
  await see('No tickets yet')
  assert.equal(await page.locator('.ticket-row').count(),0)
})

test('ticket errors handle network, backend, unauthorized and expired sessions safely', async t => {
  const responses = ['offline',...[503,403,401].map(status => ({status,json:{detail:'private failure'}}))]
  const {page,see} = await dashboard(t, () => responses.shift())
  for (const text of ['Cannot reach','backend service is unavailable','not allowed']) {
    await see(text)
    assert.ok(!(await page.content()).includes('private failure'))
    await button(page,'Try again').click()
  }
  await see('session expired')
  assert.equal(await button(page,alpha.question).count(),0)
  assert.equal(await page.evaluate(() => sessionStorage.getItem('nexus-current')),null)
})

test('inaccessible or mismatched ticket detail never reveals a different ticket', async t => {
  let attempt = 0
  const {page,see} = await dashboard(t, ({path}) => path === 'tickets' ? {json:[openTicket]} :
    ++attempt === 1 ? {status:404,json:{}} : {json:triage})
  await button(page,'Open ticket '+openTicket.ticket_id).click()
  await see('ticket is unavailable')
  await button(page,'Try again').click()
  await see('unexpected response')
  assert.ok(!(await page.content()).includes(triage.ticket_id))
})

test('a delayed denial removes the old chat while the selected chat stays active', async t => {
  let release
  const wait = new Promise(resolve => { release = resolve })
  const ui = await setup(t, async call => {
    if (call.path.endsWith(alpha.workflow_id)) {
      await wait
      return {status:404,json:{}}
    }
    return chatResponse(call)
  })
  await createPair(ui)
  const {page,see} = ui
  await button(page,alpha.question).click()
  await see('Refreshing conversation')
  await button(page,beta.question).click()
  await see(beta.answer)
  release()
  await button(page,alpha.question).waitFor({state:'hidden'})
  assert.equal(await button(page,beta.question).getAttribute('aria-current'),'page')
  await see(beta.answer)
})

test('ticket reads reject a timestamp without a timezone', async t => {
  const {page,see} = await dashboard(t, () => ({json:[{...openTicket,created_at:'2026-01-05T12:30:00'}]}))
  await see('unexpected response')
  assert.equal(await page.locator('.ticket-row').count(),0)
})
