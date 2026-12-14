// 업로드 진단: 사이트를 열어 파일을 첨부하고 보내기를 누른 뒤, 네트워크 응답·콘솔 오류·화면 글을 기록한다.
//   node scripts/diag-upload.mjs <baseUrl> <audioPath> [outDir]
import { chromium } from "playwright";
import { mkdirSync } from "node:fs";

const [base, audio, outDir = "../out/shots"] = process.argv.slice(2);
mkdirSync(outDir, { recursive: true });
const browser = await chromium.launch();
const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 }, deviceScaleFactor: 1 });
const page = await ctx.newPage();
const log = [];
page.on("pageerror", (e) => log.push("PAGEERROR " + e.message));
page.on("console", (m) => (m.type() === "error" || m.type() === "warning") && log.push(`console.${m.type()} ${m.text().slice(0, 300)}`));
page.on("response", async (r) => {
  const u = r.url();
  if (/\/api\/|modal\.run/.test(u)) {
    let body = "";
    try { body = (await r.text()).slice(0, 300); } catch {}
    log.push(`${r.request().method()} ${r.status()} ${u.replace(/^https?:\/\//, "")} ${body.replace(/\s+/g, " ")}`);
  }
});
page.on("requestfailed", (r) => log.push(`REQFAILED ${r.method()} ${r.url()} ${r.failure()?.errorText}`));

await page.goto(base, { waitUntil: "networkidle" });
await page.screenshot({ path: `${outDir}/diag-00-home.png`, fullPage: true });
if (/^https?:\/\//.test(audio)) {
  // 링크 채보 (2-4): 입력창에 링크를 붙이고 보내면 안내 문구 → 확인했어요
  await page.locator("textarea").fill(audio);
} else {
  await page.locator('input[type="file"]').setInputFiles(audio);
}
await page.waitForTimeout(1500);
await page.screenshot({ path: `${outDir}/diag-01-attached.png`, fullPage: true });
const send = page.getByRole("button", { name: "보내기" });
log.push("send disabled? " + (await send.isDisabled()));
await send.click({ timeout: 10000 }).catch((e) => log.push("click failed: " + e.message));
const ok = page.getByRole("button", { name: "확인했어요" });
if (await ok.isVisible({ timeout: 2000 }).catch(() => false)) {
  log.push("link notice shown: " + (await page.locator('[role="dialog"]').innerText()).replace(/\s+/g, " ").slice(0, 160));
  await ok.click();
}
// 선택지가 뜨면 첫 번째를 누른다(총보 먼저 보기 → 난이도 등). 최대 2분.
const picks = ["총보 먼저 보기", "쉬운 버전", "쉽게", "원곡 충실", "시작", "네", "좋아요"];
for (let i = 0; i < 36; i++) {
  await page.waitForTimeout(5000);
  for (const p of picks) {
    // 이미 답한(비활성) 버튼은 건너뛴다
    const b = page.locator("button:enabled", { hasText: p }).first();
    if (await b.isVisible().catch(() => false)) {
      await b.click({ timeout: 5000 }).catch((e) => log.push("pick failed " + p + ": " + e.message.split("\n")[0]));
      log.push(`t+${(i + 1) * 5}s clicked "${p}"`);
      break;
    }
  }
  const txt = (await page.locator("main").innerText().catch(() => "")).replace(/\s+/g, " ");
  log.push(`t+${(i + 1) * 5}s main: ${txt.slice(-300)}`);
  if (/변환 완료|다시 시도|시작하지 못했습니다|오류가/.test(txt)) break;
  if (log.some((l) => /POST (202|4\d\d|5\d\d) .*modal\.run\/jobs/.test(l)) && i > 3) break;
}
await page.screenshot({ path: `${outDir}/diag-02-after.png`, fullPage: true });
await browser.close();
console.log(log.join("\n"));
