const { spawn } = require("node:child_process");
const { mkdtemp, readFile } = require("node:fs/promises");
const { tmpdir } = require("node:os");
const { join } = require("node:path");
const { setTimeout: wait } = require("node:timers/promises");
const assert = require("node:assert/strict");

async function main() {
  const [url, executable, pdf] = process.argv.slice(2);
  const profile = await mkdtemp(join(tmpdir(), "sarkari-browser-"));
  const browser = spawn(executable, ["--headless=new", "--disable-gpu", "--no-first-run",
    "--remote-debugging-port=0", "--user-data-dir=" + profile, url], { windowsHide: true, stdio: "ignore" });
  let socket;
  try {
    let port;
    for (let i = 0; i < 40 && !port; i++) {
      try { [port] = (await readFile(join(profile, "DevToolsActivePort"), "utf8")).split(/\r?\n/); }
      catch { await wait(250); }
    }
    assert.ok(port, "Browser debugging port unavailable");
    const tabs = await (await fetch("http://127.0.0.1:" + port + "/json/list")).json();
    const page = tabs.find(tab => tab.type === "page" && tab.url.startsWith(url));
    assert.ok(page, "Demo browser tab unavailable");
    socket = new WebSocket(page.webSocketDebuggerUrl);
    await new Promise((resolve, reject) => {
      socket.addEventListener("open", resolve, { once: true });
      socket.addEventListener("error", reject, { once: true });
    });
    await wait(2500);
    const mobile = process.env.SMOKE_MOBILE === "1";
    if (mobile) {
      await new Promise((resolve, reject) => {
        const timeout = setTimeout(() => reject(new Error("Mobile emulation timed out")), 5000);
        socket.addEventListener("message", function onMetrics(event) {
          const message = JSON.parse(event.data);
          if (message.id !== 2) return;
          socket.removeEventListener("message", onMetrics);
          clearTimeout(timeout);
          if (message.error) reject(new Error(message.error.message)); else resolve();
        });
        socket.send(JSON.stringify({ id: 2, method: "Emulation.setDeviceMetricsOverride",
          params: { width: 390, height: 844, deviceScaleFactor: 1, mobile: true } }));
      });
    }
    const expression = `(async () => {
      const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
      for (let i=0; i<20 && !document.querySelector('input[type=file]'); i++) await sleep(250);
      const input = document.querySelector('input[type=file]');
      const canvas = document.createElement('canvas');
      canvas.width = 1060; canvas.height = 420;
      const ctx = canvas.getContext('2d');
      ctx.fillStyle = 'white'; ctx.fillRect(0,0,1060,420);
      ctx.fillStyle = 'black'; ctx.font = '36px Arial';
      ctx.fillText('SYNTHETIC MARKSHEET', 55, 90);
      ctx.fillText('Student Name: Mira Demo', 55, 160);
      ctx.fillText('Date of Birth: 12/03/2007', 55, 230);
      const image = await new Promise(resolve => canvas.toBlob(resolve, 'image/png'));
      const transfer = new DataTransfer();
      const pdf = ${JSON.stringify(pdf || "")};
      const data = pdf ? Uint8Array.from(atob(pdf), char => char.charCodeAt(0)) : image;
      transfer.items.add(new File([data], pdf ? 'synthetic.pdf' : 'synthetic.png',
        {type:pdf ? 'application/pdf' : 'image/png'}));
      input.files = transfer.files;
      input.dispatchEvent(new Event('change', {bubbles:true}));
      for (let i=0; i<140 && input.disabled; i++) await sleep(500);
      const card = input.closest('fieldset');
      const name = card.querySelector('[name=name]').value;
      const dob = card.querySelector('[name=dob]').value;
      const status = card.querySelector('.ocr-status').textContent;
      const hiddenUntilReview = card.querySelector('[name=name]').getClientRects().length === 0;
      document.querySelector('#continue').click();
      const review = document.querySelector('.steps [aria-current]').dataset.stage === 'review' &&
        card.querySelector('[name=name]').getClientRects().length > 0 && input.getClientRects().length === 0;
      document.querySelector('#back').click();
      const back = document.querySelector('.steps [aria-current]').dataset.stage === 'upload' &&
        card.querySelector('[name=name]').value === name;
      document.querySelector('#continue').click();
      const second = document.querySelector('#cards').children[1];
      second.querySelector('[name=name]').value = 'Mina Demo';
      second.querySelector('[name=issue]').value = '2022-06-15';
      document.querySelector('#check').click();
      for (let i=0; i<60 && document.querySelector('#check').disabled; i++) await sleep(200);
      const manual = document.querySelector('.steps [aria-current]').dataset.stage === 'results' &&
        document.querySelector('#verdict').textContent === '2 issues to review';
      document.querySelector('#sample').click();
      for (let i=0; i<60 && document.querySelector('#sample').disabled; i++) await sleep(200);
      const results = document.querySelector('.steps [aria-current]').dataset.stage === 'results' &&
        document.querySelector('#form').hidden && !document.querySelector('#report').hidden;
      document.querySelector('#edit').click();
      const edit = document.querySelector('.steps [aria-current]').dataset.stage === 'review' &&
        document.querySelector('#cards [name=name]').value === 'Mira Demo';
      const form = document.querySelector('#match-form');
      form.elements.category.value = 'sc';
      form.elements.income.value = '180000';
      form.elements.percentile.value = '85';
      const submit = form.querySelector('button[type=submit]');
      submit.click();
      for (let i=0; i<60 && submit.disabled; i++) await sleep(200);
      const match = [...document.querySelectorAll('#matches fieldset')].find(item =>
        item.querySelector('legend').textContent === 'Post-Matric Scholarship for SC Students');
      if (match) match.querySelector('button').click();
      return {name, dob, status, verdict:document.querySelector('#verdict').textContent,
        steps: hiddenUntilReview && review && back && manual && results && edit,
        width:innerWidth, overflow:document.documentElement.scrollWidth > innerWidth,
        palette:getComputedStyle(document.querySelector('#sample')).backgroundColor,
        checklist:match?.textContent.includes('Marksheet — listed in your records'),
        reminder:!document.querySelector('#reminder').hidden &&
          document.querySelector('#reminder-scheme').textContent === 'Post-Matric Scholarship for SC Students'};
    })()`;
    const response = await new Promise((resolve, reject) => {
      const timeout = setTimeout(() => reject(new Error("Browser test timed out")), 95000);
      socket.addEventListener("message", event => {
        const message = JSON.parse(event.data);
        if (message.id === 1) { clearTimeout(timeout); resolve(message); }
      });
      socket.send(JSON.stringify({ id: 1, method: "Runtime.evaluate",
        params: { expression, awaitPromise: true, returnByValue: true } }));
    });
    const values = response.result?.result?.value;
    assert.ok(values, JSON.stringify(response));
    assert.equal(values.name, "Mira Demo", JSON.stringify(values));
    assert.equal(values.dob, "2007-03-12", JSON.stringify(values));
    assert.equal(values.verdict, "2 issues to review");
    assert.equal(values.steps, true, JSON.stringify(values));
    assert.equal(values.checklist, true, JSON.stringify(values));
    assert.equal(values.reminder, true, JSON.stringify(values));
    assert.equal(values.palette, "rgb(17, 17, 17)", JSON.stringify(values));
    assert.equal(values.overflow, false, JSON.stringify(values));
    if (mobile) assert.equal(values.width, 390, JSON.stringify(values));
    console.log("Live browser " + (pdf ? "PDF" : "PNG") + " upload, OCR, verdict, scholarship and reminder form passed.");
  } finally {
    socket?.close();
    browser.kill();
  }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
