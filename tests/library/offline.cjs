// A25–A29 在浏览器中检查 file:// 副本，断网并捕获未处理异常。
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {fileURLToPath, pathToFileURL} = require('node:url');
const {chromium} = require('playwright');
const {createHash} = require('node:crypto');

// 独立枚举原件，按实验内实际页面字节去重，不以生成页自己的数量作预期。
function inventory(root, data) {
  const dir = path.resolve(root, 'research');
  const names = rel => fs.readdirSync(path.join(dir, rel)).sort();
  const pages = names('interactive').filter(f => f.endsWith('.html') && f !== 'index.html')
    .map(f => 'interactive/' + f);
  const decisions = names('decisions').filter(f => f.endsWith('.md')).length;
  const experiments = names('experiments').filter(f => f.startsWith('E-'));
  assert.deepEqual(data.experiments.map(e => e.id).sort(), experiments);
  assert.equal(data.docs.filter(d => d.id.startsWith('d-')).length, decisions);
  for (const e of data.experiments) {
    const base = 'experiments/' + e.id;
    const folder = base + '/runs';
    const runs = fs.existsSync(path.join(dir, folder)) ? names(folder).filter(f => f.startsWith('RUN-')) : [];
    assert.deepEqual(e.runs.map(r => r.id), runs);
    if (fs.existsSync(path.join(dir, base, 'archive.json'))) continue;
    const seen = new Set();
    for (const id of runs) {
      const name = folder + '/' + id + '/comparison.html';
      const digest = createHash('sha256').update(fs.readFileSync(path.join(dir, name))).digest('hex');
      if (!seen.has(digest)) pages.push(name);
      seen.add(digest);
    }
  }
  assert.deepEqual(data.gallery.map(g => g.url).sort(), pages.sort());
  return {decisions, pages};
}

async function check(browser, root, width) {
  const home = pathToFileURL(path.resolve(root, 'research/index.html')).href;
  const p = await browser.newPage({offline: true, viewport: {width, height: 910}});
  p.setDefaultTimeout(5000);
  const errors = [];
  p.on('pageerror', e => errors.push(e.message));
  p.on('request', request => {
    if (/^https?:/.test(request.url())) errors.push(request.url());
  });
  const open = async (route, selector) => {
    await p.goto(home + (route ? '#' + route : ''));
    if (route) await p.locator(`#list [aria-current][href="#${route}"]`).waitFor({state: 'attached'});
    await p.locator(selector).first().waitFor();
    assert(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), route);
  };
  const menu = async () => { if (width < 805) await p.click('#menu'); };
  const text = selector => p.locator(selector).first().innerText();
  const targets = async selector => {
    for (const url of await p.locator(selector).evaluateAll(links => links.map(a => a.href))) {
      assert(fs.existsSync(fileURLToPath(url)), url);
    }
  };
  await open('', '#compare');
  assert.equal(await text('.total b'), '94');
  const data = JSON.parse(await p.locator('#archive').textContent());
  const {decisions, pages} = inventory(root, data);
  if (data.experiments.some(e => e.id === 'E-X-001')) {
    await open('experiments/E-X-001', 'details');
    assert.match(await text('h1'), /<script>/);
    await targets('#view a:not([href^="#"])');
    await open('findings/turn', '.doc');
    assert.match(await text('.doc'), /window.pwned/);
    assert.equal(await p.evaluate(() => Boolean(window.pwned)), false);
  } else if (data.topics.some(t => t.rid === 'R-S3-099')) {
    await menu();
    await p.fill('#search', '新增可搜索记录');
    await p.click('#list a[href="#topics/R-S3-099"]');
    await p.click('#view a[href="#experiments/E-S3-011-003"]');
    await p.waitForSelector('.cols');
    assert((await text('#view')).includes(data.experiments.find(e=>e.id==='E-S3-011-003').runs.length+' 次'));
    assert.doesNotMatch(await text('#view'), /待归纳/);
    await open('gallery/turn-cases', 'iframe');
    await menu();
    assert.equal(await p.locator('#list .item').count(), pages.length);
  } else {
    await menu();
    const topics = fs.readdirSync(path.resolve(root, 'research/topics'), {recursive: true})
      .filter(file => file.endsWith('.md'));
    assert.equal(await p.locator('#list .item').count(), topics.length + 1); // 另含账户收益与验证
    await p.click('#list a[href="#topics/returns"]');
    await p.locator('h1', {hasText: '收益'}).waitFor();
    await open('notes/library', '.doc');
    assert.equal(Number((await text('.doc')).match(/(\d+) 条决定/)[1]), decisions);
    await open('findings/turn', '.doc');
    assert.match(await text('.doc'), /确认/);
    await open('topics/turn', '#compare');
    for (const [range, count] of [['first', '94'], ['any', '96'], ['extra', '2']]) {
      await p.click(`[data-range=${range}]`);
      assert.equal(await text('.total b'), count);
    }
    await p.click('[data-outcome=immediate]');
    assert.match(await text('.compact'), /NI2605/);
    await p.click('#resume');
    assert(await p.locator('#handoff').isVisible());
    await p.click('#handoff summary');
    const handoff = await text('#transfer');
    for (const marker of ['L3', '94 − 69 = 25', '96 − 71 = 25', '去重推动 654 段', '去重成交 28 笔', '已使用']) {
      assert(handoff.includes(marker), marker);
    }
    if (data.docs.some(d => d.id === 'd-s3-004')) assert.match(handoff, /用户采纳方案 A/);
    await menu();
    await p.selectOption('#stage', '出场');
    await p.fill('#search', '推平保');
    await p.click('#list a[href="#topics/exit"]');
    await p.waitForSelector('.pnl');
    assert.match(await text('.caption'), /28 笔/);
    await p.click('[data-scheme=A]');
    assert.match(await text('.caption'), /13 笔/);
    await p.click('[data-scheme=unique]');
    assert.match(await text('.caption'), /28 笔/);
    await open('params/s197', '.doc');
    assert.match(await text('h1'), /Step 3/);
    await menu();
    await p.fill('#search', '首日');
    assert(await p.locator('#list .item').count() > 0);
    await open('notes/review', 'h1');
    assert.match(await text('#view'), /复核/);
    const history = p.locator('#view summary').filter({hasText:'历史版本差异'});
    if (await history.count()) {
      await history.click();
      await p.locator('#view details details summary').first().click();
      assert.match(await text('#view details details'), /[a-f0-9]{64}/);
    }
    await open('experiments/E-S3-011-003', '.cols');
    const stats = await text('.cols');
    for (const n of [25, 30, 32]) assert(stats.includes(String(n)), stats);
    assert(!/fractal_k|undefined/.test(stats));
    assert.equal(await p.locator('#view a[href$="comparison.html"]').count(),
      data.experiments.find(e=>e.id==='E-S3-011-003').runs.length);
    await targets('#view a:not([href^="#"])');
    await open('gallery/turn-cases', 'iframe');
    const f = p.frameLocator('iframe');
    await f.locator('#case').waitFor();
    assert.equal(await f.locator('#case option').count(), 32);
    for (const i of [0, 1]) {
      const button = f.locator('#pick button').nth(i);
      await button.evaluate(el => el.scrollIntoView({block: 'center'}));
      await button.click();
      assert.equal(await button.getAttribute('aria-pressed'), 'true');
      assert(await f.locator('#future').isHidden());
    }
    await f.locator('#show').evaluate(el => el.scrollIntoView({block: 'center'}));
    await p.evaluate(() => new Promise(requestAnimationFrame));
    await f.locator('#show').click();
    await f.locator('#future').waitFor({state: 'visible'});
    await f.locator('#case').selectOption({index: 1});
    assert(await f.locator('#future').isHidden());
    await open('experiments/E-S3-011-001', '.cols');
    await targets('#view a:not([href^="#"])');
    await p.goto(new URL('interactive/index.html', home).href);
    assert.equal(await p.locator('main a').count(), pages.length);
    await targets('main a');
  }
  for (const card of data.gallery) {
    try {
      await figure(p, root, card, data.experiments.find(e=>e.id===card.experiment)?.engine);
    } catch (e) {
      throw new Error(card.url + ' ' + width + ' · ' + e.stack);
    }
  }
  assert.deepEqual(errors, []);
  await p.close();
  console.log(root, width, data.gallery.length, 'figures PASS');
}

(async () => {
  const browser = await chromium.launch({channel: 'chrome', headless: true});
  try {
    const folders = process.argv.slice(2);
    for (const root of folders.length ? folders : ['.']) {
      for (const width of [1440, 390]) await check(browser, root, width);
    }
  } finally {
    await browser.close();
  }
})().catch(e => { console.error(e); process.exitCode = 1; });
// A62 单独打开每份交互原件。比较图表或表格结果，按钮样式改变不算成功。
async function figure(p, root, card, engine) {
  const name = engine || path.basename(card.url, '.html');
  const page = path.resolve(root, 'research', card.url);
  // 数量取自逐次归档。固定的研究数字只约束对应的原始实验。
  const summary = engine && JSON.parse(fs.readFileSync(path.join(path.dirname(page), 'result.json'), 'utf8')).summary;
  await p.goto(pathToFileURL(page).href);
  const text = selector => p.locator(selector).first().innerText();
  const changed = async (selector, action) => {
    const before = await text(selector);
    assert(before.trim(), name);
    await action();
    assert.notEqual(await text(selector), before, name);
  };
  const button = i => p.locator('button').nth(i).click();
  const select = i => p.locator('select').first().selectOption({index: i});
  const size = () => p.locator('tbody tr').count();
  assert(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), name);
  switch (name) {
    case 'rubber-rebound-pace': {
      const values = async (winner, numbers) => {
        const labels = (await p.locator('svg text').allTextContents()).filter(x => /^(BR|RU|NR)2605/.test(x));
        assert.deepEqual(labels.sort(), numbers);
        assert((await text('#rebound-0327-result')).includes(winner));
      };
      const first = ['BR2605 +0.248', 'NR2605 +0.218', 'RU2605 +0.158'];
      await values('BR2605', first);
      await button(1);
      await values('NR2605', ['BR2605 −0.124', 'NR2605 +0.095', 'RU2605 +0.073']);
      await button(0);
      await values('BR2605', first);
      break;
    }
    case 'lc-swing-points':
      for (const i of [0, 2, 1]) await changed('#lc-plot', () => button(i));
      break;
    case 'support-resistance-bands':
      for (const i of [1, 2, 3, 4, 5, 0]) await changed('#zone-summary', () => button(i));
      break;
    case 'common-pullback-start':
    case 'sector-strength':
      await changed('tbody', () => button(1));
      await changed('tbody', () => select(0));
      break;
    case 'rubber-pullback-metrics':
      for (const i of [0, 2, 1]) await changed('tbody', () => button(i));
      await changed('tbody', () => p.check('input'));
      break;
    case 'rubber-turning-times':
      await changed('tbody', () => button(1));
      await changed('tbody', () => p.press('input', 'Home'));
      break;
    case 'rubber-strength-conflicts':
      assert(await p.isHidden('#rc-then'));
      await p.click('#rc-reveal');
      assert(await p.isVisible('#rc-then') && (await text('#rc-then')).includes('260'));
      await changed('tbody', () => button(1));
      assert(await p.isHidden('#rc-then'));
      await changed('tbody', () => button(2));
      break;
    case 'meal-retest-window':
      await changed('.rm-reading', () => p.press('input', 'End'));
      assert.match(await text('.rm-reading'), /14:45/);
      break;
    case 'step3_confirmation': {
      const counts = {any: summary.all_intervals, diff: summary.extra.length, first: summary.first_interval};
      const original = card.experiment === 'E-S3-011-002';
      if (original) assert.deepEqual(counts, {any: 96, diff: 2, first: 94});
      for (const [id, n] of Object.entries(counts)) {
        await p.click('#' + id);
        assert.equal(await size(), n);
      }
      if (original) await changed('tbody', () => select(1));
      await changed('tbody', () => p.fill('#q', original ? 'NI2605' : 'NO_MATCH'));
      break;
    }
    case 'step3_cases':
      if (card.experiment === 'E-S3-011-003') assert.equal(summary.unique_pairs, 32);
      assert.equal(await p.locator('#case option').count(), summary.unique_pairs);
      await p.locator('#pick button').first().click();
      assert(await p.isHidden('#future'));
      await p.click('#show');
      assert(await p.isVisible('#future'));
      await select(0);
      assert(await p.isHidden('#future'));
      break;
    case 'breakeven': {
      const original = card.experiment === 'E-EXIT-001-001';
      const scheme = original ? 'A' : Object.keys(summary.by_scheme).find(k => summary.by_scheme[k].off.count);
      assert.equal(await size(), summary.controls.fills);
      await p.selectOption('#scheme', scheme);
      assert.equal(await size(), summary.by_scheme[scheme].off.count);
      if (original) {
        assert.equal(summary.controls.fills, 28);
        assert.equal(await size(), 13);
        await changed('tbody', () => button(1));
      } else {
        // 单笔样本的不同出场规则也可能相同。选基准后，差异筛选必须清空明细。
        await p.click('[data-rule="1R"]');
        assert.match(await text('#current'), /1R/);
      }
      await changed('tbody', () => p.check('#changed'));
      if (!original) assert.equal(await size(), 0);
      break;
    }
    default:
      assert.fail('交互图缺少操作断言 ' + card.url);
  }
}
