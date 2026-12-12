const assert = require('node:assert/strict');
const { readFile, writeFile } = require('node:fs/promises');
const { join } = require('node:path');

const [output, app, toa] = process.argv.slice(2);
const { chromium, request } = require(join(output, 'tools/node_modules/playwright'));
const month = '2026-10';
const organizationCode = 'metrics-demo';
const appPath = '/api/v1/app-management/toa';
const metrics = ['usage', 'renewal-difference', 'upsell-conversion'];
const missingSources = {
  'renewal-difference': {
    policy_ledger_at_expiry: '到期时点保单台账',
    policy_ownership_snapshot: '保单归属快照',
    renewal_outcomes: '续保结果',
  },
  'upsell-conversion': {
    policy_ownership_snapshot: '保单归属快照',
    attributable_touches: '可归因触达',
    confirmed_upsell_outcomes: '已确认的加保及升档结果',
  },
};

function bearer(token) {
  assert.ok(token, '授权响应缺少令牌');
  return { Authorization: `Bearer ${token}` };
}

async function call(client, method, path, status, options = {}) {
  const response = await client.fetch(path, { method, timeout: 15_000, maxRedirects: 0, ...options });
  assert.equal(response.status(), status, `${method} ${path} HTTP 状态`);
  return status === 204 ? null : response.json();
}

async function provisionToA(client) {
  const post = (path, status, headers, data) => call(client, 'POST', path, status, { headers, data });
  const org = await post('/v1/ops/organizations', 201, bearer(process.env.TOA_DEMO_BOOTSTRAP_KEY), {
    name: '指标演示机构', code: organizationCode,
  });
  const ops = bearer(org.operator_token);
  const orgPath = `/v1/ops/${org.id}`;
  const team = await post(`${orgPath}/teams`, 201, ops, { name: '演示团队' });
  const agents = new Map();
  for (const [name, phone] of [['A01', '13800000001'], ['A02', '13800000002']]) {
    const agent = await post(`${orgPath}/agents`, 201, ops, {
      name, phone, source_ref: name, team_id: team.id,
    });
    const invite = await post(`${orgPath}/agents/${agent.id}/invite`, 201, ops);
    const login = await post('/v1/auth/login', 200, {}, { code: name });
    const session = bearer(login.access_token);
    const me = () => call(client, 'GET', '/v1/auth/me', 200, { headers: session });
    await post('/v1/auth/privacy', 204, session, { version: (await me()).privacy_version });
    await post('/v1/auth/phone', 204, session, { code: phone });
    await post('/v1/auth/bind', 204, session, { code: invite.code, organization_code: organizationCode });
    await post('/v1/auth/real-name', 204, session, { request_id: 'b'.repeat(32) });
    await post(`${orgPath}/agents/${agent.id}/review`, 204, ops, { approved: true });
    assert.equal((await me()).status, 'active', `${name} 激活`);
    agents.set(name, session);
  }

  const fixturePath = join(output, 'source/tests/fixtures/FX-METRIC-1.json');
  const { input } = JSON.parse(await readFile(fixturePath, 'utf8'));
  // Preserve the fixture's agents, timestamps and dedupe key using verifiable policy lookups.
  const byDocument = new Map(input.usage.map(([, document, agent]) => [document, agent]));
  const policyRows = [...byDocument].map(([document, agent]) => ({
    policy_ref: document,
    customer_ref: `demo-${document}`,
    agent_source_ref: agent,
    customer_name: `演示客户 ${document}`,
    product_name: '演示保单',
    expires_on: `${month}-31`,
  }));
  const imported = await post(`${orgPath}/imports`, 200, ops, {
    kind: 'policies', rows: policyRows, source_version: 'metrics-demo', data_as_of: `${month}-01`,
  });
  assert.equal(imported.failed, 0, '合成保单导入失败数');
  assert.equal(imported.accepted, policyRows.length, '合成保单导入数');
  await post(`${orgPath}/matching/run`, 200, ops);

  const receipts = new Map();
  for (const [id, document, agent, occurred_at] of input.usage) {
    assert.ok(agents.has(agent), `夹具使用行 ${id}`);
    const event = await post('/v1/usage-events', 200, agents.get(agent), {
      event_type: 'lookup_policy', occurred_at, source_document_ref: document,
    });
    assert.equal(event.source_document_status, 'verified', `使用上报单据 ${id}`);
    assert.ok(event.event_id, `使用上报回执 ${id}`);
    receipts.set(id, event.event_id);
  }
  assert.equal(receipts.size, 8);
  assert.equal(receipts.get('U04a'), receipts.get('U04b'), '同源使用事件归并');
  assert.equal(new Set(receipts.values()).size, 7);
  return { org, ops, orgPath };
}

async function login(client, email, password) {
  const user = await call(client, 'POST', '/api/v1/auth/login', 200, { data: { email, password } });
  const { cookies } = await client.storageState();
  const csrf = cookies.find(({ name }) => name === 'zhideck_csrf');
  assert.ok(csrf, 'ZhiDeck 登录缺少 CSRF cookie');
  return { user, headers: { Origin: app, 'X-CSRF-Token': csrf.value } };
}

async function mountToA(platform, tenant, org) {
  const platformLogin = await login(platform, 'platform@beework.dev', process.env.TOA_DEMO_PLATFORM_PASSWORD);
  assert.equal(platformLogin.user.is_platform_admin, true);
  const tenantLogin = await login(tenant, 'admin@beework.dev', process.env.TOA_DEMO_ADMIN_PASSWORD);
  const tenantId = tenantLogin.user.memberships[0].id;
  const headers = { ...tenantLogin.headers, 'X-Tenant-ID': tenantId };
  const platformHeaders = platformLogin.headers;

  await call(platform, 'POST', '/api/v1/platform/apps', 201, {
    headers: platformHeaders, data: { app_key: 'toa', name: 'ToA 合作应用' },
  });
  const mountPath = `/api/v1/platform/tenants/${tenantId}/app-management/toa`;
  const mount = await call(platform, 'GET', mountPath, 200, { headers: platformHeaders });
  const enabled = await call(platform, 'PUT', mountPath, 200, {
    headers: platformHeaders, data: { enabled: true, row_version: mount.row_version },
  });
  assert.equal(enabled.enabled, true);
  const binding = await call(tenant, 'GET', appPath, 200, { headers });
  const bound = await call(tenant, 'PUT', appPath, 200, {
    headers, data: { institution_id: org.id, service_bearer: org.operator_token, row_version: binding.row_version },
  });
  assert.equal(bound.institution_id, org.id);
  assert.ok(!JSON.stringify(bound).includes(org.operator_token), '机构绑定响应应隐藏运营令牌');
  return headers;
}

function checkResults(results, orgId) {
  for (const metric of metrics) {
    const response = results[metric];
    assert.equal(response.scope.org_id, orgId, `${metric} 机构范围`);
    assert.equal(response.version, 'FX-METRIC-1 v1.1');
    assert.equal(response.months.length, 1);
    const { window } = response.months[0];
    assert.equal(window.start, `${month}-01`);
    assert.equal(window.end, '2026-11-01');
    assert.equal(response.timezone, 'Asia/Shanghai');
  }
  const usage = results.usage.months[0];
  assert.equal(usage.data_status, 'available');
  assert.deepEqual(usage.missing_sources, []);
  assert.equal(usage.unique_usage_events, 7, '入窗的去重使用事件');
  assert.equal(usage.unverified_usage_events, 0, '未核验使用事件');
  assert.deepEqual(usage.usage_rate, { value: 0.5, numerator: 1, denominator: 2, is_na: false });
  assert.deepEqual(usage.activation_rate, { value: 1, numerator: 2, denominator: 2, is_na: false });
  for (const [metric, sources] of Object.entries(missingSources)) {
    const row = results[metric].months[0];
    assert.equal(row.data_status, 'source_unavailable');
    assert.deepEqual([...row.missing_sources].sort(), Object.keys(sources).sort());
  }
  const renewal = results['renewal-difference'].months[0];
  assert.equal(renewal.is_na, true);
  assert.equal(renewal.difference_percentage_points, null);
  const unavailableRatio = { value: null, numerator: null, denominator: null, is_na: true };
  assert.deepEqual(renewal.used, unavailableRatio);
  assert.deepEqual(renewal.unused, unavailableRatio);
  assert.deepEqual(results['upsell-conversion'].months[0].conversion_rate, unavailableRatio);
}

async function checkPage(context, results, screenshot) {
  const page = await context.newPage();
  const errors = [];
  page.on('pageerror', () => errors.push('页面运行异常'));
  await page.goto('/app-management/toa', { waitUntil: 'domcontentloaded' });
  await page.getByRole('heading', { name: '指标总览', exact: true }).waitFor();
  await page.locator('#toa-metrics-month').fill(month);

  const responses = metrics.map((metric) => page.waitForResponse((response) => {
    const url = new URL(response.url());
    return url.pathname === `${appPath}/metrics/${metric}` && url.searchParams.get('month') === month;
  }));
  await page.locator('.toa-metrics-filter button[type=submit]').click();
  for (const [index, response] of (await Promise.all(responses)).entries()) {
    assert.equal(response.status(), 200);
    assert.deepEqual(await response.json(), results[metrics[index]]);
  }

  const card = (metric) => page.locator(`section[aria-labelledby="toa-metric-${metric}"]`);
  const usage = card('usage');
  await usage.getByText('50.0%', { exact: true }).waitFor();
  await usage.getByText('1 / 2', { exact: false }).waitFor();
  for (const [metric, sources] of Object.entries(missingSources)) {
    const section = card(metric);
    await section.getByText('N/A', { exact: true }).waitFor();
    await section.getByText('缺少所需数据来源', { exact: false }).waitFor();
    const disclosed = await section.getByRole('listitem').allTextContents();
    assert.deepEqual(disclosed.sort(), Object.values(sources).sort(), `${metric} 页面缺源披露`);
  }
  assert.match(await page.locator('.toa-metrics-period').innerText(), /2026-10.*Asia\/Shanghai/);
  assert.deepEqual(errors, []);
  await page.screenshot({ path: screenshot, fullPage: true });
}

async function main() {
  const toaClient = await request.newContext({ baseURL: toa });
  const platform = await request.newContext({ baseURL: app });
  const browser = await chromium.launch();
  try {
    const { org, ops, orgPath } = await provisionToA(toaClient);
    const context = await browser.newContext({ baseURL: app, locale: 'zh-CN', viewport: { width: 1440, height: 900 } });
    const headers = await mountToA(platform, context.request, org);
    const results = {};
    for (const metric of metrics) {
      const query = `metrics/${metric}?month=${month}`;
      const upstream = await call(toaClient, 'GET', `${orgPath}/${query}`, 200, { headers: ops });
      const proxy = await context.request.get(`${appPath}/${query}`, { headers, timeout: 15_000 });
      assert.equal(proxy.status(), 200, `${metric} 代理 HTTP 状态`);
      assert.equal(proxy.headers()['cache-control'], 'no-store');
      assert.ok(!(await proxy.text()).includes(org.operator_token), '指标代理响应应隐藏运营令牌');
      results[metric] = await proxy.json();
      assert.deepEqual(results[metric], upstream, `${metric} 代理与 ToA 响应一致`);
    }

    checkResults(results, org.id);
    const screenshot = join(output, 'bc03-disclosure.png');
    await checkPage(context, results, screenshot);
    const evidence = join(output, 'metrics.json');
    await writeFile(evidence, JSON.stringify(results, null, 2) + '\n');
    console.log('事件上报 8 条，去重后 7 条；三项 ToA 查询、ZhiDeck 代理和 BC-03 页面均通过');
    console.log('代理人助手使用率 50.0%（1 / 2）');
    console.log('续保率差值 N/A（续保结果、到期时点保单台账、保单归属快照缺失）');
    console.log('加保／升档转化率 N/A（保单归属快照、可归因触达、已确认的加保及升档结果缺失）');
    console.log(`披露截图 ${screenshot}\n指标证据 ${evidence}`);
  } finally {
    await browser.close();
    await platform.dispose();
    await toaClient.dispose();
  }
}

main().catch((error) => {
  console.error(error.message);
  process.exitCode = 1;
});
