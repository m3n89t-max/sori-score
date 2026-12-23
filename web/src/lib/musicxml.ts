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

const STEP: Record<string, number> = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 };

/** 한 파트의 음 [틱, 음이름(0~11, 타악기 -1)] — 악보 탭에서 고른 보표를 역할(parts.json)에 맞출 때 */
function partOnsets(doc: Document, id: string, tpb: number): [number, number][] {
  const part = Array.from(doc.querySelectorAll("score-partwise > part")).find((p) => p.getAttribute("id") === id);
  if (!part) return [];
  const out: [number, number][] = [];
  let div = 1;
  let start = 0; // 마디 시작 (틱)
  for (const m of Array.from(part.children).filter((e) => e.tagName === "measure")) {
    let pos = 0;
    let last = 0;
    let longest = 0;
    for (const e of Array.from(m.children)) {
      if (e.tagName === "attributes") {
        const d = Number(e.querySelector("divisions")?.textContent);
        if (d > 0) div = d;
      } else if (e.tagName === "backup" || e.tagName === "forward") {
        const d = Number(e.querySelector("duration")?.textContent) || 0;
        pos += e.tagName === "backup" ? -d : d;
      } else if (e.tagName === "note") {
        if (e.querySelector("grace")) continue;
        const d = Number(e.querySelector(":scope > duration")?.textContent) || 0;
        const at = e.querySelector(":scope > chord") ? last : pos;
        if (!e.querySelector(":scope > chord")) {
          last = pos;
          pos += d;
        }
        longest = Math.max(longest, pos);
        if (e.querySelector(":scope > rest")) continue;
        const p = e.querySelector(":scope > pitch");
        const pc = p ? ((STEP[p.querySelector("step")?.textContent ?? "C"] ?? 0) + Number(p.querySelector("alter")?.textContent ?? 0) + 120) % 12 : -1;
        out.push([start + Math.round((at / div) * tpb), pc]);
      }
    }
    start += Math.round((longest / div) * tpb);
  }
  return out;
}

/**
 * 악보(MusicXML) 파트 id → 그 보표에 적힌 역할들. 이름은 편성마다 달라("멜로디 (현악기)", "기타 한 대" …)
 * 음이 시작하는 자리와 음이름이 가장 많이 겹치는 보표에 역할을 붙인다 (한 보표에 두 성부면 역할이 둘).
 */
export function rolesByPart(xml: string, parts: Record<string, [number, number, number[]][]>, tpb: number): Record<string, string[]> {
  const doc = new DOMParser().parseFromString(xml, "application/xml");
  const ids = listParts(xml).map((p) => p.id);
  const onsets = ids.map((id) => partOnsets(doc, id, tpb));
  const xmlFirst = Math.min(...onsets.flatMap((o) => o.map(([t]) => t)));
  const roleFirst = Math.min(...Object.values(parts).flatMap((ev) => ev.map(([t]) => t)));
  const shift = Number.isFinite(xmlFirst) && Number.isFinite(roleFirst) ? xmlFirst - roleFirst : 0;
  const near = tpb / 8; // 32분음표 안
  const sets = onsets.map((o) => {
    const at = new Map<number, Set<number>>();
    for (const [t, pc] of o) {
      const k = Math.round(t / near);
      if (!at.has(k)) at.set(k, new Set());
      at.get(k)!.add(pc);
    }
    return at;
  });
  const out: Record<string, string[]> = Object.fromEntries(ids.map((id) => [id, []]));
  for (const [role, ev] of Object.entries(parts)) {
    let best = -1;
    let score = 0;
    sets.forEach((at, i) => {
      let s = 0;
      for (const [t, , ps] of ev) {
        const k = Math.round((t + shift) / near);
        const here = [at.get(k - 1), at.get(k), at.get(k + 1)].filter((x): x is Set<number> => !!x);
        if (!here.length) continue;
        s += ps.some((p) => here.some((h) => h.has(((p % 12) + 12) % 12) || h.has(-1))) ? 1 : 0.5;
      }
      s /= Math.max(1, ev.length);
      if (s > score) [best, score] = [i, s];
    });
    if (best >= 0 && score >= 0.3) out[ids[best]].push(role);
  }
  return out;
}

type RoleNotes = Record<string, [number, number, number[]][]>;

/**
 * 고른 보표(id)에 적힌 음만 남긴 역할별 음. 합주 총보는 두 역할(멜로디·합주)을 악기마다 여러 보표로 나눠 적어
 * (engine/orchestra.py) 역할만으로는 한 보표를 골라 들을 수 없다. 역할과 보표가 하나씩 맞는 악보면 null.
 */
export function notesOfPart(xml: string, id: string, parts: RoleNotes, tpb: number): RoleNotes | null {
  const ids = listParts(xml).map((p) => p.id);
  const roles = Object.values(parts).filter((ev) => ev.length).length;
  if (ids.length <= roles || !ids.includes(id)) return null;
  const doc = new DOMParser().parseFromString(xml, "application/xml");
  const all = ids.map((i) => partOnsets(doc, i, tpb));
  const first = (ts: number[]) => ts.reduce((a, b) => Math.min(a, b), Infinity);
  const shift = first(all.flatMap((o) => o.map(([t]) => t))) - first(Object.values(parts).flatMap((ev) => ev.map(([t]) => t)));
  if (!Number.isFinite(shift)) return null;
  const near = tpb / 8; // 32분음표 안
  const here = new Set(all[ids.indexOf(id)].map(([t, pc]) => `${Math.round(t / near)}:${pc}`));
  const has = (t: number, p: number) => {
    const k = Math.round((t + shift) / near);
    const pc = ((p % 12) + 12) % 12;
    return [k - 1, k, k + 1].some((x) => here.has(`${x}:${pc}`));
  };
  return Object.fromEntries(
    Object.entries(parts).map(([role, ev]) => [
      role,
      ev.map(([t, l, ps]) => [t, l, ps.filter((p) => has(t, p))] as [number, number, number[]]).filter((e) => e[2].length),
    ]),
  );
}
