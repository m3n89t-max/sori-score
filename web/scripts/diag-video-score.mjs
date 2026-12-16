// 영상 속 악보 안내(3-9) 진단: 동영상을 첨부하면 화면의 악보를 찾는지, AI 가 "그대로 옮길까요?"를 묻는지 본다.
//   node scripts/diag-video-score.mjs <baseUrl> <outDir> 영상1.mp4 [영상2.mp4 ...]     (--ask 를 붙이면 첫 영상으로 AI 에게 묻기까지)
// 변환은 시작하지 않는다(/api/tickets 를 막음). H.264 때문에 설치된 크롬(channel: chrome)을 쓴다.
import { chromium } from "playwright";
import { mkdirSync } from "node:fs";
import path from "node:path";

const args = process.argv.slice(2);
const askAi = args.includes("--ask");
const [base, outDir, ...videos] = args.filter((a) => a !== "--ask");
mkdirSync(outDir, { recursive: true });
const browser = await chromium.launch({ channel: "chrome" });
for (const [i, v] of videos.entries()) {
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  page.on("pageerror", (e) => console.log("PAGEERROR", e.message));
  await page.route("**/api/tickets", (r) => r.abort());
  await page.goto(base, { waitUntil: "networkidle" });
  const t = Date.now();
  await page.locator('input[type="file"]').first().setInputFiles(v);
  await page.getByText(path.basename(v)).first().waitFor();
  await page.getByText("화면 살펴보는 중").waitFor({ state: "hidden", timeout: 15000 });
  await page.waitForTimeout(150);
  const seen = await page.getByText("악보가 보여요").count();
  console.log(`${v}: ${seen ? "악보 보임" : "악보 없음"} (${((Date.now() - t) / 1000).toFixed(1)}초)`);
  if (askAi && i === 0) {
    const reply = page.waitForResponse((r) => r.url().includes("/api/chat"), { timeout: 60000 });
    await page.locator("textarea").first().fill("악보로 만들어 주세요");
    await page.keyboard.press("Enter");
    const body = await (await reply).json();
    console.log(JSON.stringify(body.content?.filter((b) => b.type !== "thinking") ?? body, null, 1));
    const pick = page.getByRole("button", { name: /그대로/ });
    if (await pick.count()) {
      await page.waitForTimeout(500);
      await page.screenshot({ path: path.join(outDir, "ask.png") });
      const next = page.waitForResponse((r) => r.url().includes("/api/chat"), { timeout: 60000 });
      await pick.first().click();
      const b2 = await (await next).json();
      console.log(JSON.stringify(b2.content?.filter((b) => b.type !== "thinking") ?? b2, null, 1));
    }
  }
  await page.close();
}
await browser.close();
