// 올린 악보 그대로(3-12) 진단: 악보 PDF·사진을 첨부하면 AI 가 "그대로 옮길까요?"를 묻고, 고르면 score·faithful 로 부르는지 본다.
//   node scripts/diag-sheet-asis.mjs <baseUrl> <outDir> 악보.pdf     변환은 시작하지 않는다(/api/tickets 를 막음)
import { chromium } from "playwright";
import { mkdirSync } from "node:fs";
import path from "node:path";

const [base, outDir, file] = process.argv.slice(2);
mkdirSync(outDir, { recursive: true });
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
page.on("pageerror", (e) => console.log("PAGEERROR", e.message));
await page.route("**/api/tickets", (r) => r.abort());
await page.goto(base, { waitUntil: "networkidle" });
await page.locator('input[type="file"]').first().setInputFiles(file);
await page.getByText(path.basename(file)).first().waitFor();
const chat = () => page.waitForResponse((r) => r.url().includes("/api/chat"), { timeout: 90000 }).then((r) => r.json());
const show = (b) => console.log(JSON.stringify(b.content?.filter((x) => x.type !== "thinking") ?? b, null, 1));
let reply = chat();
await page.locator("textarea").first().fill("이 악보 부탁해요");
await page.keyboard.press("Enter");
show(await reply);
await page.waitForTimeout(500);
await page.screenshot({ path: path.join(outDir, "sheet-ask.png") });
reply = chat();
await page.getByRole("button", { name: /그대로/ }).first().click();
show(await reply);
await browser.close();
