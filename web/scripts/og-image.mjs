// Open Graph 이미지(1200×630) 생성: HTML 을 Playwright 로 찍어 public/og.png 로 저장.
//   node scripts/og-image.mjs
import { chromium } from "playwright";

const html = `<!doctype html><html lang="ko"><head><meta charset="utf-8">
<link href="https://fonts.googleapis.com/css2?family=Noto+Sans+KR:wght@400;700&display=swap" rel="stylesheet">
<style>
  html,body{margin:0;width:1200px;height:630px;font-family:'Noto Sans KR','Malgun Gothic',sans-serif;background:#faf8f4;color:#1a1a1a}
  .wrap{position:relative;width:1200px;height:630px;overflow:hidden}
  .staff{position:absolute;left:0;right:0;height:2px;background:#e6e3de}
  .box{position:absolute;left:96px;top:120px}
  .name{font-size:88px;font-weight:700;letter-spacing:-2px;line-height:1}
  .en{margin-top:10px;font-size:28px;color:#6b6b6b}
  .tag{margin-top:48px;font-size:44px;font-weight:700;line-height:1.3}
  .desc{margin-top:20px;font-size:26px;color:#6b6b6b;line-height:1.5}
  .bar{position:absolute;left:0;top:0;bottom:0;width:18px;background:#b8632b}
  .note{position:absolute;right:110px;top:150px;font-size:300px;color:#b8632b;opacity:.18;line-height:1}
</style></head><body><div class="wrap">
  ${[460, 490, 520, 550, 580].map((y) => `<div class="staff" style="top:${y}px"></div>`).join("")}
  <div class="bar"></div><div class="note">♩</div>
  <div class="box">
    <div class="name">소리악보</div><div class="en">Sori Score</div>
    <div class="tag">음원을 올리면 악보가 됩니다</div>
    <div class="desc">보컬·기타·베이스·드럼 총보 채보 · 기타 2·3·4중주 편곡<br>MusicXML · MIDI · PDF · TAB 내려받기 — 무료</div>
  </div>
</div></body></html>`;

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1200, height: 630 }, deviceScaleFactor: 1 });
await page.setContent(html, { waitUntil: "networkidle" });
await page.evaluate(() => document.fonts.ready);
await page.screenshot({ path: "public/og.png", type: "png" });
await browser.close();
console.log("public/og.png written");
