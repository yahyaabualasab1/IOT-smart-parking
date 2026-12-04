const assert = require('node:assert/strict')
const { execFile } = require('node:child_process')
const fs = require('node:fs')
const path = require('node:path')
const { promisify } = require('node:util')

const env = process.env
const puppeteer = require(env.P6_PUPPETEER)
const run = promisify(execFile)
const update = action => fs.writeFileSync(env.P6_BROWSER_CONTROL, action, 'ascii')

async function api(route, method = 'GET', data) {
  const response = await fetch(env.P6_BROWSER_API + route, {
    method,
    headers: { Authorization: 'Bearer ' + env.PARKING_DEV_ADMIN_TOKEN, 'Content-Type': 'application/json' },
    body: data === undefined ? undefined : JSON.stringify(data),
  })
  assert(response.ok, route + ' returned HTTP ' + response.status)
  return response.json()
}

async function camera(direction) {
  const { stdout } = await run(env.P6_BROWSER_PYTHON, [
    path.join(env.P6_BROWSER_SIMULATOR, 'camera_sim.py'), direction,
    path.join(env.P6_BROWSER_SIMULATOR, 'anpr_samples', 'frontal.jpg'),
    '--env-file', env.P6_BROWSER_PROFILE, '--backend-url', env.P6_BROWSER_API,
  ], { windowsHide: true, timeout: 40_000 }).catch(() => {
    throw new Error(direction + ' camera simulator failed')
  })
  const result = JSON.parse(stdout)
  assert.equal(result.recognition.source, 'real')
  assert.equal(result.recognition.plate_number, 'AB1234')
  return result
}

async function acknowledged(id) {
  const deadline = Date.now() + 15_000
  while (Date.now() < deadline) {
    const command = await api('/api/v1/gates/commands/' + id)
    if (command.status === 'ACKNOWLEDGED') return
    await new Promise(resolve => setTimeout(resolve, 100))
  }
  throw new Error('Missing MQTT acknowledgement')
}

async function cross(capture, direction) {
  const gate = direction === 'entry' ? 'entrance' : 'exit'
  const id = capture.gate_command.id
  await acknowledged(id)
  const before = await api('/api/v1/sessions/' + capture.session.id)
  assert.equal(direction === 'entry' ? before.entry_at : before.exit_at, null)
  const current = await api('/api/v1/simulate/' + direction + '/passage', 'POST', {
    session_id: capture.session.id, plate_number: 'AB1234',
  })
  const close = await api('/api/v1/simulate/gates/' + gate + '/crossing-clear/' + id, 'POST')
  assert.equal(close.action, 'CLOSE')
  await acknowledged(close.id)
  return current
}

async function main() {
  const browser = await puppeteer.launch({ executablePath: env.P6_CHROMIUM, headless: true })
  try {
    const page = await browser.newPage()
    const errors = []
    page.on('pageerror', error => errors.push(error.name))
    await page.evaluateOnNewDocument(() => {
      const BaseSocket = window.WebSocket
      window.WebSocket = class extends BaseSocket {
        constructor(url, protocols) {
          const dashboard = String(url).includes('/api/v1/dashboard/live')
          if (dashboard && window.parkingBlockSocket) throw new Error('Phase 6 connection interruption')
          super(url, protocols)
          if (dashboard) window.parkingLiveSocket = this
        }
      }
    })
    const content = (selector, value) => page.waitForFunction(
      (sel, text) => [...document.querySelectorAll(sel)].some(element => element.textContent.includes(text)),
      { timeout: 18_000 }, selector, value,
    )
    const bay = name => page.waitForSelector('a[aria-label="' + name + '"]', { timeout: 18_000 })
    async function signIn(token) {
      await page.click('#access-token', { clickCount: 3 })
      await page.keyboard.press('Backspace')
      await page.type('#access-token', token)
      await page.click('button[type="submit"]')
    }
    await page.setViewport({ width: 1440, height: 900 })
    await page.goto(env.P6_BROWSER_UI + '/parking')
    await page.waitForSelector('#access-token')
    assert.equal(new URL(page.url()).pathname, '/login')
    await signIn('invalid-phase-six-not-a-real-token-0000')
    await content('#login-help', 'The access token is invalid or has been revoked.')
    await signIn(env.PARKING_DEV_ADMIN_TOKEN)
    await content('[role="status"]', 'Live updates')
    for (const id of ['P1', 'P2', 'P3', 'P4']) await bay(id + ', Available. Sensor Empty')

    const entry = await camera('entrance')
    assert.equal(entry.session.space_id, 'P1')
    await bay('P1, Reserved. Sensor Empty')
    assert.equal((await cross(entry, 'entry')).status, 'ACTIVE')
    update('P1 OCCUPIED')
    await bay('P1, Occupied. Sensor Occupied')
    const exit = await camera('exit')
    assert.equal(exit.session.id, entry.session.id)
    const complete = await cross(exit, 'exit')
    assert.equal(complete.status, 'COMPLETED')
    assert(complete.parking_duration > 0)
    update('P1 EMPTY')
    await bay('P1, Available. Sensor Empty')
    await page.click('nav a[href="/sessions"]')
    await content('tbody', 'AB1234')
    await content('tbody', 'Completed')
    await content('td[data-label="Fee"]', complete.fee)
    console.log(`PASSED lifecycle: AB1234, P1 restored, duration ${complete.parking_duration}s, fee ${complete.fee}`)

    await page.click('nav a[href="/parking"]')
    await page.evaluate(() => {
      window.parkingBlockSocket = true
      window.parkingLiveSocket.close(4000)
    })
    await content('[role="status"]', 'Polling')
    update('P2 OCCUPIED')
    await bay('P2, Occupied. Sensor Occupied')
    await page.evaluate(() => { window.parkingBlockSocket = false })
    await content('[role="status"]', 'Live updates')
    console.log('PASSED WebSocket interruption: real MQTT update arrived by HTTP polling, then live connection recovered')

    update('ROTATE_ADMIN')
    await page.waitForSelector('#access-token', { timeout: 25_000 })
    assert.equal(new URL(page.url()).pathname, '/login')
    assert.deepEqual(errors, [])
    console.log('PASSED authentication: protected route, invalid token, and replaced token after backend restart')
  } finally {
    await browser.close()
  }
}

main().catch(error => { console.error(error.message); process.exitCode = 1 })
