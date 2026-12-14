// 탭 소리 녹음 진단: 탭 A 가 공개 기타 녹음을 재생하고, 탭 B(소리악보)가 🎙 로 그 탭의 소리를 녹음해 변환까지 보낸다.
//   node scripts/diag-record.mjs <baseUrl> [audioUrl] [outDir]
// 크로미엄 플래그로 "공유할 탭" 선택창을 제목(SORI_TONE)으로 자동 선택한다.
import { chromium } from "playwright";
import { mkdirSync } from "node:fs";

const [base, audioUrl = "https://upload.wikimedia.org/wikipedia/commons/5/53/Classical_guitar_scale.ogg", outDir = "../out/shots"] =
  process.argv.slice(2);
mkdirSync(outDir, { recursive: true });

const browser = await chromium.launch({
  args: [
    "--auto-select-tab-capture-source-by-title=SORI_TONE",
    "--use-fake-ui-for-media-stream",
    "--autoplay-policy=no-user-gesture-required",
  ],
});
const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
const log = [];

// 탭 A: 소리를 내는 탭
const tone = await ctx.newPage();
await tone.setContent(`<title>SORI_TONE</title><audio id="a" src="${audioUrl}" loop crossorigin="anonymous"></audio>`);
await tone.evaluate(() => document.getElementById("a").play().catch((e) => (document.title = "PLAYFAIL " + e.message)));
await tone.waitForTimeout(1500);
log.push("tone title: " + (await tone.title()) + " paused=" + (await tone.evaluate(() => document.getElementById("a").paused)));

// 탭 B: 소리악보
const page = await ctx.newPage();
page.on("pageerror", (e) => log.push("PAGEERROR " + e.message));
page.on("console", (m) => m.type() === "error" && log.push("console.error " + m.text().slice(0, 200)));
page.on("response", async (r) => {
  const u = r.url();
  if (/\/api\/tickets|modal\.run\/jobs/.test(u) && r.request().method() === "POST") {
    let body = "";
    try { body = (await r.text()).slice(0, 200); } catch {}
    log.push(`POST ${r.status()} ${u.replace(/^https?:\/\//, "")} ${body}`);
  }
});
await page.goto(base, { waitUntil: "networkidle" });
const mic = page.getByRole("button", { name: "탭 소리 녹음" });
log.push("mic visible: " + (await mic.isVisible().catch(() => false)));
await mic.click();
const ok = page.getByRole("button", { name: "확인했어요" });
if (await ok.isVisible({ timeout: 2000 }).catch(() => false)) {
  log.push("notice shown (record)");
  await ok.click();
}
await page.waitForTimeout(12000);
log.push("recording bar: " + (await page.locator("text=녹음 중").first().innerText().catch(() => "(none)")));
await page.screenshot({ path: `${outDir}/rec-01-recording.png` });
const err = await page.locator(".text-red-600").first().innerText().catch(() => "");
if (err) log.push("ERROR SHOWN: " + err);
await page.getByRole("button", { name: "정지" }).click({ timeout: 3000 }).catch((e) => log.push("stop failed: " + e.message.split("\n")[0]));
await page.waitForTimeout(2000);
log.push("attached: " + (await page.locator("text=탭 녹음").first().innerText().catch(() => "(none)")));
await page.screenshot({ path: `${outDir}/rec-02-attached.png` });

// 보내기 → 선택지 → 변환 시작
await page.getByRole("button", { name: "보내기" }).click();
const picks = ["총보 먼저 보기", "쉬운 버전"];
for (let i = 0; i < 20; i++) {
  await page.waitForTimeout(4000);
  for (const p of picks) {
    const b = page.locator("button:enabled", { hasText: p }).first();
    if (await b.isVisible().catch(() => false)) {
      await b.click({ timeout: 5000 }).catch(() => {});
      log.push(`clicked ${p}`);
      break;
    }
  }
  if (log.some((l) => /POST 2\d\d .*modal\.run\/jobs/.test(l)) && i > 2) break;
  if (log.some((l) => /POST [45]\d\d .*modal\.run\/jobs/.test(l))) break;
}
await page.waitForTimeout(3000);
await page.screenshot({ path: `${outDir}/rec-03-sent.png`, fullPage: true });
log.push("main: " + (await page.locator("main").innerText()).replace(/\s+/g, " ").slice(-350));
await browser.close();
console.log(log.join("\n"));
