"use client";

/** MusicXML 에서 파트 목록을 읽고, 한 파트만 남긴 문서를 만든다 (파트별 탭용). 브라우저 DOMParser 사용. */
export type PartInfo = { id: string; name: string };

export function listParts(xml: string): PartInfo[] {
  const doc = new DOMParser().parseFromString(xml, "application/xml");
  return Array.from(doc.querySelectorAll("part-list > score-part")).map((sp) => ({
    id: sp.getAttribute("id") ?? "",
    name: sp.querySelector("part-name")?.textContent?.trim() || sp.getAttribute("id") || "",
  }));
}

/**
 * Verovio 는 한글 글자 폭을 라틴 글꼴 기준으로 재서 파트 이름 자리를 너무 좁게 잡는다(왼쪽이 잘림).
 * 이름 앞에 공백을 더해 자리를 넓히고, 둘째 줄부터 쓰는 약칭은 짧게("기타 1 (멜로디)" → "기타1") 만든다.
 */
export function prepareForVerovio(xml: string): string {
  const doc = new DOMParser().parseFromString(xml, "application/xml");
  doc.querySelectorAll("part-list > score-part").forEach((sp) => {
    const nameEl = sp.querySelector("part-name");
    const name = nameEl?.textContent?.trim() ?? "";
    if (!nameEl || !name) return;
    const hangul = (name.match(/[ㄱ-힝]/g) ?? []).length;
    nameEl.textContent = " ".repeat(Math.ceil(hangul * 1.6)) + name;
    let abbr = sp.querySelector("part-abbreviation");
    if (!abbr) {
      abbr = doc.createElement("part-abbreviation");
      nameEl.after(abbr);
    }
    abbr.textContent = name.replace(/\s*\(.*?\)\s*/g, "").replace(/\s+/g, "");
  });
  return new XMLSerializer().serializeToString(doc);
}

export function extractPart(xml: string, partId: string): string {
  const doc = new DOMParser().parseFromString(xml, "application/xml");
  doc.querySelectorAll("part-list > score-part").forEach((sp) => {
    if (sp.getAttribute("id") !== partId) sp.remove();
  });
  // 파트 묶음(bracket) 표시는 한 파트만 남으면 의미가 없다
  doc.querySelectorAll("part-list > part-group").forEach((g) => g.remove());
  doc.querySelectorAll("score-partwise > part").forEach((p) => {
    if (p.getAttribute("id") !== partId) p.remove();
  });
  return new XMLSerializer().serializeToString(doc);
}
