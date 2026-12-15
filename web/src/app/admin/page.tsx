"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { authEnabled, supabase, useAuth } from "@/lib/auth";
import { LoginButtons } from "@/components/AccountBox";

type Member = {
  id: string;
  email: string | null;
  name: string | null;
  provider: string | null;
  credits: number;
  used: number;
  is_admin: boolean;
  created_at: string;
  last_seen_at: string | null;
};
type Stats = {
  members: number;
  members_today: number;
  members_week: number;
  by_provider: Record<string, number>;
  conversions: Partial<Record<"member" | "preview" | "unlock", number>>;
  daily: { day: string; member: number; preview: number; unlock: number }[];
  signups: { day: string; n: number }[];
  list: Member[];
  loadedAt: number;
};

const PROVIDER: Record<string, string> = { kakao: "카카오", google: "구글", email: "이메일" };
const fmt = (iso: string | null) => (iso ? new Date(iso).toLocaleString("ko-KR", { dateStyle: "short", timeStyle: "short" }) : "—");

/** 관리 화면: 회원 수·가입 추이·변환 수, 회원별 남은 곡 수 조정. 데이터는 DB 함수 admin_stats (관리자만). */
export default function AdminPage() {
  const { ready, session, profile } = useAuth();
  const [stats, setStats] = useState<Stats | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [q, setQ] = useState("");

  const load = useCallback(async () => {
    const { data, error } = await supabase()!.rpc("admin_stats");
    if (error) setErr(error.message.includes("not_admin") ? "관리자 계정이 아닙니다." : "통계를 읽지 못했습니다.");
    else setStats({ ...(data as Omit<Stats, "loadedAt">), loadedAt: Date.now() });
  }, []);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- 로그인 확인 뒤 한 번 읽기
    if (profile?.is_admin) void load();
  }, [profile?.is_admin, load]);

  async function addCredits(id: string, n: number) {
    const { error } = await supabase()!.rpc("admin_add_credits", { p_user: id, p_n: n });
    if (error) setErr("곡 수를 바꾸지 못했습니다.");
    else void load();
  }

  async function setCredits(id: string, n: number) {
    const { error } = await supabase()!.rpc("admin_set_credits", { p_user: id, p_n: n });
    if (error) setErr("곡 수를 바꾸지 못했습니다 (0~10000).");
    else {
      setErr(null);
      void load();
    }
  }

  if (!authEnabled) return <Shell>회원 기능이 아직 설정되지 않았습니다 (Supabase 환경 변수).</Shell>;
  if (!ready) return <Shell>불러오는 중…</Shell>;
  if (!session)
    return (
      <Shell>
        <p className="mb-3">관리자 계정으로 로그인하세요.</p>
        <div className="max-w-xs">
          <LoginButtons />
        </div>
      </Shell>
    );
  if (!profile?.is_admin) return <Shell>관리자 계정이 아닙니다. (Supabase 의 admin_emails 에 이메일을 넣어 주세요)</Shell>;
  if (!stats) return <Shell>{err ?? "통계를 읽는 중…"}</Shell>;

  const c = stats.conversions;
  const totalConv = (c.member ?? 0) + (c.preview ?? 0) + (c.unlock ?? 0);
  const activeWeek = stats.list.filter((m) => m.last_seen_at && stats.loadedAt - +new Date(m.last_seen_at) < 7 * 86400e3).length;
  const list = stats.list.filter((m) => !q || `${m.email ?? ""} ${m.name ?? ""}`.toLowerCase().includes(q.toLowerCase()));
  const days = mergeDays(stats);
  const maxDay = Math.max(1, ...days.map((d) => d.member + d.preview + d.unlock + d.signup));

  return (
    <Shell wide>
      {err && <p className="mb-3 text-sm text-red-600">{err}</p>}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Kpi label="전체 회원" value={stats.members} sub={`오늘 +${stats.members_today} · 7일 +${stats.members_week}`} />
        <Kpi label="7일 안에 들어온 회원" value={activeWeek} sub={`전체의 ${stats.members ? Math.round((activeWeek / stats.members) * 100) : 0}%`} />
        <Kpi label="회원 변환" value={(c.member ?? 0) + (c.unlock ?? 0)} sub={`새 곡 ${c.member ?? 0} · 맛보기→전체 ${c.unlock ?? 0}`} />
        <Kpi label="비회원 맛보기" value={c.preview ?? 0} sub={`전체 변환 ${totalConv}회`} />
      </div>

      <section className="mt-6">
        <h2 className="mb-1 text-sm font-semibold">가입 경로</h2>
        <p className="text-sm text-muted">
          {Object.entries(stats.by_provider)
            .sort((a, b) => b[1] - a[1])
            .map(([k, n]) => `${PROVIDER[k] ?? k} ${n}명`)
            .join(" · ") || "아직 없음"}
        </p>
      </section>

      <section className="mt-6">
        <h2 className="mb-2 text-sm font-semibold">최근 30일 (하루 단위)</h2>
        {days.length === 0 ? (
          <p className="text-sm text-muted">아직 기록이 없습니다.</p>
        ) : (
          <div className="overflow-x-auto rounded-lg border border-line bg-white">
            <table className="w-full text-sm">
              <thead className="bg-paper text-left text-xs text-muted">
                <tr>
                  <th className="px-3 py-2 font-medium">날짜</th>
                  <th className="px-3 py-2 text-right font-medium">가입</th>
                  <th className="px-3 py-2 text-right font-medium">회원 변환</th>
                  <th className="px-3 py-2 text-right font-medium">맛보기</th>
                  <th className="w-1/3 px-3 py-2 font-medium" />
                </tr>
              </thead>
              <tbody>
                {days.map((d) => (
                  <tr key={d.day} className="border-t border-line">
                    <td className="px-3 py-1.5 tabular-nums">{d.day.slice(5)}</td>
                    <td className="px-3 py-1.5 text-right tabular-nums">{d.signup}</td>
                    <td className="px-3 py-1.5 text-right tabular-nums">{d.member + d.unlock}</td>
                    <td className="px-3 py-1.5 text-right tabular-nums">{d.preview}</td>
                    <td className="px-3 py-1.5">
                      <div className="flex h-2 overflow-hidden rounded-full bg-paper">
                        <div className="bg-accent" style={{ width: `${((d.member + d.unlock) / maxDay) * 100}%` }} />
                        <div className="bg-amber-400" style={{ width: `${(d.preview / maxDay) * 100}%` }} />
                        <div className="bg-emerald-500" style={{ width: `${(d.signup / maxDay) * 100}%` }} />
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="border-t border-line px-3 py-1.5 text-xs text-muted">
              막대: <span className="text-accent-ink">■ 회원 변환</span> <span className="text-amber-600">■ 맛보기</span>{" "}
              <span className="text-emerald-600">■ 가입</span>
            </p>
          </div>
        )}
      </section>

      <section className="mt-6">
        <div className="mb-2 flex items-center justify-between gap-3">
          <h2 className="text-sm font-semibold">회원 목록 ({stats.list.length}명{stats.list.length >= 500 ? ", 최근 500명" : ""})</h2>
          <input
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="이메일·이름 검색"
            className="w-48 rounded-lg border border-line px-2 py-1 text-sm"
          />
        </div>
        <div className="overflow-x-auto rounded-lg border border-line bg-white">
          <table className="w-full text-sm">
            <thead className="bg-paper text-left text-xs text-muted">
              <tr>
                <th className="px-3 py-2 font-medium">회원</th>
                <th className="px-3 py-2 font-medium">가입</th>
                <th className="px-3 py-2 font-medium">가입일</th>
                <th className="px-3 py-2 font-medium">최근 접속</th>
                <th className="px-3 py-2 text-right font-medium">사용</th>
                <th className="px-3 py-2 text-right font-medium">남은 곡</th>
                <th className="px-3 py-2 font-medium" />
              </tr>
            </thead>
            <tbody>
              {list.map((m) => (
                <tr key={m.id} className="border-t border-line">
                  <td className="max-w-[16rem] px-3 py-1.5">
                    <div className="truncate">{m.name ?? "—"}</div>
                    <div className="truncate text-xs text-muted">{m.email ?? "이메일 없음"}</div>
                  </td>
                  <td className="px-3 py-1.5 text-xs">{PROVIDER[m.provider ?? ""] ?? m.provider ?? "—"}</td>
                  <td className="px-3 py-1.5 text-xs tabular-nums">{fmt(m.created_at)}</td>
                  <td className="px-3 py-1.5 text-xs tabular-nums">{fmt(m.last_seen_at)}</td>
                  <td className="px-3 py-1.5 text-right tabular-nums">{m.used}</td>
                  <td className="px-3 py-1.5 text-right font-medium tabular-nums">{m.is_admin ? "무제한" : m.credits}</td>
                  <td className="px-3 py-1.5 whitespace-nowrap">
                    {m.is_admin ? (
                      <span className="text-xs text-muted">관리자</span>
                    ) : (
                      <>
                        <button onClick={() => void addCredits(m.id, 1)} className="rounded border border-line px-2 py-0.5 text-xs hover:border-accent">
                          +1곡
                        </button>{" "}
                        <button
                          onClick={() => void addCredits(m.id, -1)}
                          disabled={m.credits === 0}
                          className="rounded border border-line px-2 py-0.5 text-xs hover:border-accent disabled:opacity-40"
                        >
                          −1
                        </button>{" "}
                        <CreditInput key={`${m.id}:${m.credits}`} value={m.credits} onSet={(n) => void setCredits(m.id, n)} />
                      </>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <ArrangementLogs />
    </Shell>
  );
}

type LogRow = {
  created_at: string; kind: string; job: string | null; member: boolean; origin: string | null; request: string | null;
  arrangement: string | null; instrument: string | null; level: string | null; parts: { role: string; instrument: string }[] | null;
  edits: { op: string; part?: string; bar?: number; bar_end?: number }[] | null; detail: string | null; rating: number | null;
};
type LogStats = { counts: Record<string, number>; likes: number; dislikes: number; recent: LogRow[] };
const KIND: Record<string, string> = { start: "새 변환", rearrange: "다시 편곡", edit: "부분 수정", download: "내려받기", feedback: "평가" };

/** 편곡 기록 (생태계 1단계): 사람들이 무엇을 요청했고 어떻게 고쳤고 좋았는지. DB 함수 admin_arrangement_logs */
function ArrangementLogs() {
  const [data, setData] = useState<LogStats | null>(null);
  const [failed, setFailed] = useState(false);
  const [scores, setScores] = useState<number | null>(null);
  useEffect(() => {
    void supabase()!
      .rpc("admin_score_count")
      .then(({ data, error }) => !error && setScores(Number(data)));
    void supabase()!
      .rpc("admin_arrangement_logs", { p_limit: 200 })
      .then(({ data, error }) => (error ? setFailed(true) : setData(data as LogStats)));
  }, []);
  if (failed) return <p className="mt-6 text-sm text-muted">편곡 기록을 읽지 못했습니다 (DB 에 편곡 기록 표가 아직 없을 수 있습니다).</p>;
  if (!data) return null;
  const what = (r: LogRow) => {
    if (r.kind === "edit") return (r.edits ?? []).map((e) => `${e.op}${e.part ? " " + e.part : ""}${e.bar ? ` ${e.bar}${e.bar_end && e.bar_end !== e.bar ? "~" + (e.bar_end >= 9999 ? "끝" : e.bar_end) : ""}마디` : ""}`).join(", ") || r.detail || "되돌리기";
    if (r.kind === "download") return r.detail ?? "";
    if (r.kind === "feedback") return `${r.rating === 1 ? "👍" : "👎"} ${r.detail ?? ""}`;
    const parts = r.parts?.length ? " · " + r.parts.map((p) => `${p.role}:${p.instrument}`).join(" ") : "";
    return [r.arrangement, r.instrument, r.level, r.origin].filter(Boolean).join(" ") + parts;
  };
  return (
    <section className="mt-6">
      {scores !== null && <p className="mb-3 text-sm">회원 악보함에 보관 중인 악보: <b className="tabular-nums">{scores}</b>곡</p>}
      <h2 className="mb-1 text-sm font-semibold">편곡 기록</h2>
      <p className="mb-2 text-xs text-muted">
        {Object.entries(KIND).map(([k, label]) => `${label} ${data.counts[k] ?? 0}`).join(" · ")} · 👍 {data.likes} · 👎 {data.dislikes}
      </p>
      <div className="max-h-[28rem] overflow-auto rounded-lg border border-line bg-white">
        <table className="w-full text-sm">
          <thead className="sticky top-0 bg-paper text-left text-xs text-muted">
            <tr>
              <th className="px-3 py-2 font-medium">시각</th>
              <th className="px-3 py-2 font-medium">종류</th>
              <th className="px-3 py-2 font-medium">사용자의 말</th>
              <th className="px-3 py-2 font-medium">결정·수정</th>
            </tr>
          </thead>
          <tbody>
            {data.recent.map((r, i) => (
              <tr key={i} className="border-t border-line align-top">
                <td className="px-3 py-1.5 text-xs whitespace-nowrap tabular-nums">{fmt(r.created_at)}</td>
                <td className="px-3 py-1.5 text-xs whitespace-nowrap">{KIND[r.kind] ?? r.kind}{r.member ? "" : " (비회원)"}</td>
                <td className="max-w-[22rem] px-3 py-1.5 text-xs">{r.request ?? ""}</td>
                <td className="max-w-[22rem] px-3 py-1.5 text-xs">{what(r)}</td>
              </tr>
            ))}
            {!data.recent.length && (
              <tr><td colSpan={4} className="px-3 py-4 text-center text-xs text-muted">아직 기록이 없습니다.</td></tr>
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function mergeDays(s: Stats) {
  const map = new Map<string, { day: string; member: number; preview: number; unlock: number; signup: number }>();
  const get = (day: string) => map.get(day) ?? map.set(day, { day, member: 0, preview: 0, unlock: 0, signup: 0 }).get(day)!;
  s.daily.forEach((d) => Object.assign(get(d.day), { member: d.member, preview: d.preview, unlock: d.unlock }));
  s.signups.forEach((d) => (get(d.day).signup = d.n));
  return [...map.values()].sort((a, b) => b.day.localeCompare(a.day));
}

function Kpi({ label, value, sub }: { label: string; value: number; sub: string }) {
  return (
    <div className="rounded-xl border border-line bg-white px-4 py-3">
      <div className="text-xs text-muted">{label}</div>
      <div className="mt-1 text-2xl font-bold tabular-nums">{value.toLocaleString("ko-KR")}</div>
      <div className="mt-0.5 text-xs text-muted">{sub}</div>
    </div>
  );
}

function Shell({ children, wide = false }: { children: React.ReactNode; wide?: boolean }) {
  return (
    <div className="h-full overflow-y-auto">
      <div className={`mx-auto px-4 py-8 ${wide ? "max-w-5xl" : "max-w-xl"}`}>
        <div className="mb-6 flex items-center justify-between">
          <h1 className="text-lg font-bold">소리악보 관리</h1>
          <Link href="/" className="text-sm text-muted hover:text-accent-ink">
            ← 첫 화면
          </Link>
        </div>
        <div className="text-sm">{children}</div>
      </div>
    </div>
  );
}

/** 남은 곡 수를 숫자로 정하기 (Enter 또는 "설정") */
function CreditInput({ value, onSet }: { value: number; onSet: (n: number) => void }) {
  const [v, setV] = useState(String(value));
  const n = Number(v);
  const ok = v !== "" && Number.isInteger(n) && n >= 0 && n <= 10000 && n !== value;
  return (
    <form
      className="inline-flex items-center gap-1"
      onSubmit={(e) => {
        e.preventDefault();
        if (ok) onSet(n);
      }}
    >
      <input
        type="number"
        min={0}
        max={10000}
        value={v}
        onChange={(e) => setV(e.target.value)}
        aria-label="남은 곡 수"
        className="w-16 rounded border border-line px-1.5 py-0.5 text-right text-xs tabular-nums"
      />
      <button type="submit" disabled={!ok} className="rounded border border-line px-2 py-0.5 text-xs hover:border-accent disabled:opacity-40">
        설정
      </button>
    </form>
  );
}
