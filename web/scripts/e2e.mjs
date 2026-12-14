// 배포 확인용 끝-끝 시험: 실제 브라우저로 사이트를 열어 음원을 올리고, 완료될 때까지 기다린 뒤 내려받기 링크를 점검한다.
//   node scripts/e2e.mjs <baseUrl> <audioPath> [outDir]
import { chromium } from "playwright";
import { mkdirSync } from "node:fs";

const [base, audio, outDir = "../out/shots"] = process.argv.slice(2);
if (!base || !audio) {
  console.error("usage: node scripts/e2e.mjs <baseUrl> <audioPath> [outDir]");
  process.exit(2);
}
mkdirSync(outDir, { recursive: true });

const browser = await chromium.launch();
const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 }, deviceScaleFactor: 1 });
const page = await ctx.newPage();
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
page.on("console", (m) => m.type() === "error" && errors.push("console: " + m.text()));

const t0 = Date.now();
await page.goto(base, { waitUntil: "networkidle" });
await page.locator('input[type="file"]').setInputFiles(audio);
await page.getByRole("button", { name: "변환 시작" }).click();

// 카드가 나타나고 업로드가 끝날 때까지
await page.waitForSelector("article", { timeout: 60000 });
console.log(`card shown after ${((Date.now() - t0) / 1000).toFixed(0)}s`);
await page.screenshot({ path: `${outDir}/e2e-01-running.png`, fullPage: true });

// 완료 또는 실패까지 최대 12분
const done = page.locator("article", { hasText: "변환 완료" });
const failed = page.locator("article", { hasText: "다시 시도" });
const result = await Promise.race([
  done.first().waitFor({ timeout: 12 * 60 * 1000 }).then(() => "done"),
  failed.first().waitFor({ timeout: 12 * 60 * 1000 }).then(() => "error"),
]).catch(() => "timeout");
console.log(`result: ${result} after ${((Date.now() - t0) / 1000).toFixed(0)}s`);

if (result === "done") {
  await page.waitForSelector("article svg", { timeout: 90000 }).catch(() => console.log("score svg not rendered"));
  await page.waitForTimeout(1500);
}
await page.screenshot({ path: `${outDir}/e2e-02-result.png`, fullPage: true });
console.log("card text:\n" + (await page.locator("article").first().innerText()).slice(0, 700));

// 내려받기 링크 점검 (실제 요청)
const links = await page.locator("article a[download]").evaluateAll((as) => as.map((a) => [a.textContent, a.href]));
for (const [label, href] of links) {
  const res = await ctx.request.get(href);
  console.log(`${res.status()} ${res.headers()["content-type"] ?? ""} ${(res.headers()["content-length"] ?? "?")}B  ${label}`);
}

const history = await page.evaluate(() => localStorage.getItem("sori.history.v1"));
console.log("history:", history?.slice(0, 300));
await browser.close();
console.log(errors.length ? "PAGE ERRORS:\n" + errors.join("\n") : "no page errors");
process.exit(result === "done" ? 0 : 1);
