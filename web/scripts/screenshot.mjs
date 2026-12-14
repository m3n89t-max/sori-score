// 개발용 화면 점검: 빈 화면(데스크톱·모바일) + 변환 기록에 작업을 넣은 상태의 카드를 스크린샷으로 남긴다.
//   node scripts/screenshot.mjs <baseUrl> <jobId> <accessKey> <apiUrl> <outDir>
import { chromium } from "playwright";
import { mkdirSync } from "node:fs";

const [base = "http://localhost:3100", jobId, accessKey, apiUrl, outDir = "../out/shots"] = process.argv.slice(2);
mkdirSync(outDir, { recursive: true });

const browser = await chromium.launch();
const errors = [];
async function shot(name, { width, height, inject }) {
  const ctx = await browser.newContext({ viewport: { width, height }, deviceScaleFactor: 1 });
  const page = await ctx.newPage();
  page.on("pageerror", (e) => errors.push(`${name}: ${e.message}`));
  page.on("console", (m) => m.type() === "error" && errors.push(`${name} console: ${m.text()}`));
  if (inject) await page.addInitScript(inject);
  await page.goto(base, { waitUntil: "networkidle" });
  if (inject) {
    // 악보 SVG 또는 진행 막대가 나타날 때까지 (최대 60초: Verovio WASM 첫 로드 포함)
    await page.waitForSelector("article svg, article .animate-pulse, article .text-red-600", { timeout: 60000 }).catch(() => {});
    await page.waitForTimeout(1500);
  }
  await page.screenshot({ path: `${outDir}/${name}.png`, fullPage: true });
  const text = await page.locator("article").first().innerText().catch(() => "");
  await ctx.close();
  return text;
}

await shot("01-empty-desktop", { width: 1280, height: 860 });
await shot("02-empty-mobile", { width: 390, height: 844 });

if (jobId && accessKey && apiUrl) {
  const item = {
    jobId, accessKey, apiUrl, title: "티켓 업로드 시험 (기타 3중주)", arrangement: "trio", level: "easy",
    createdAt: new Date().toISOString(), status: "running",
  };
  const inject = `window.localStorage.setItem("sori.history.v1", ${JSON.stringify(JSON.stringify([item]))});`;
  const t1 = await shot("03-job-desktop", { width: 1280, height: 860, inject });
  console.log("card text (desktop):\n" + t1.slice(0, 600));
  await shot("04-job-mobile", { width: 390, height: 844, inject });
}
await browser.close();
console.log(errors.length ? "PAGE ERRORS:\n" + errors.join("\n") : "no page errors");
