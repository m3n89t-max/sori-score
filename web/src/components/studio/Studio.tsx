"use client";

import { tuningOf } from "@/lib/tab";
import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import JobCard from "../JobCard";
import { Downloads, ResultNotes, ScoreBlock } from "../ResultPanel";
import type { ScorePick } from "../ScoreViewer";
import { currentProfile } from "@/lib/auth";
import { MAX_RELISTEN_BARS, editJob, fetchParts, fetchSound, fetchTimeline, logArrangement, relistenJob, type JobStatus, type ScoreEdit } from "@/lib/api";
import { ComparePlayer, decodeMono, peaksOf, type CompareMode, type CompareTrack, type Where } from "@/lib/compare-player";
import { history, useHistory, type HistoryItem } from "@/lib/history";
import { notesOfPart, rolesByPart } from "@/lib/musicxml";
import type { PartsJson } from "@/lib/score-text";
import { ARRANGEMENTS, LEVELS } from "@/lib/site";
import {
  applyEdits, barAt, barStarts, eventsInBar, isDrums, noteName, partInfos, partKey, timeMap, type NoteRef, type Selection, type Timeline,
} from "@/lib/studio";
import { changeNote, compact, copyBars, drawNote, pasteBars, type Clip } from "@/lib/edit-tools";
import { useJob } from "@/lib/use-job";
import ArrangePanel from "./ArrangePanel";
import { Btn, Pending } from "./BarEditor";
import CompareStrip from "./CompareStrip";
import EditPanel, { type EditTab, type PenTool } from "./EditPanel";
import Transport from "./Transport";

type Props = {
  item: HistoryItem;
  chatOpen: boolean;
  onChatOpen: (open: boolean) => void;
  onMenu: () => void;
  onClose: () => void;
  onOpenJob: (jobId: string) => void;
  onSelection: (s: Selection | null, parts: string[]) => void; // 대화에서 "이 부분"이 가리킬 마디와 이 악보의 파트
};
type Tab = "score" | "compare" | "edit" | "arrange" | "files";
const TABS: { value: Tab; label: string }[] = [
  { value: "score", label: "악보" },
  { value: "compare", label: "비교 듣기" },
  { value: "edit", label: "편집" },
  { value: "arrange", label: "편곡" },
  { value: "files", label: "내려받기" },
];
const NONE: Set<string> = new Set();
type Sound = { root: string; buffer: AudioBuffer; peaks: Float32Array };

/** 같은 곡의 다른 편성을 오갈 때 원음을 다시 받지 않게 마지막 곡 하나만 들고 있는다 */
let soundCache: Sound | null = null;
/** 적용하지 않고 다른 곡을 보러 가도 남아 있게 */
const drafts = new Map<string, { version: number; edits: ScoreEdit[] }>();

const NARROW = "(max-width: 1023px)";
function useNarrow() {
  return useSyncExternalStore(
    (cb) => {
      const m = window.matchMedia(NARROW);
      m.addEventListener("change", cb);
      return () => m.removeEventListener("change", cb);
    },
    () => window.matchMedia(NARROW).matches,
    () => false,
  );
}

/** 편집할 때 음 그림 높이: 작은 화면에서도 아래 도구가 보이게 화면 높이에 맞춘다 */
function useRollHeight() {
  return useSyncExternalStore(
    (cb) => {
      window.addEventListener("resize", cb);
      return () => window.removeEventListener("resize", cb);
    },
    () => Math.min(360, Math.max(170, Math.round((window.innerHeight * (window.innerWidth < 640 ? 0.28 : 0.36)) / 20) * 20)),
    () => 240,
  );
}

/**
 * 악보 작업실 (3-14): 끝난 곡을 고르면 화면 전체로 열린다. 할 일마다 탭이 다르고, 탭에는 그 일에 필요한 것만 있다 (3-16).
 * 악보(보고 듣기) · 비교 듣기(원음 파형과 채보음) · 편집(음 그림 + 도구) · 편곡 · 내려받기.
 * 대화창은 옆(휴대폰은 아래)에 함께 있다.
 */
export default function Studio({ item, chatOpen, onChatOpen, onMenu, onClose, onOpenJob, onSelection }: Props) {
  const apiUrl = item.apiUrl!;
  const key = item.accessKey!;
  const root = item.sourceJob ?? item.jobId;
  const narrow = useNarrow();
  const items = useHistory();

  const onStatus = useCallback(
    (s: JobStatus) => {
      if (s.status === "done" || s.status === "error") history.update(item.jobId, { status: s.status });
    },
    [item.jobId],
  );
  const { status } = useJob(item, apiUrl, { onStatus });
  const [done, setDone] = useState<JobStatus | null>(null); // 다시 만드는 동안에도 보여 줄 마지막 완성본
  if (status?.status === "done" && status !== done) setDone(status);
  const ready = !!done;
  const version = done?.version ?? 0;
  const working = ready && status?.status !== "done" && status?.status !== "error";

  const [base, setBase] = useState<{ version: number; data: PartsJson } | null>(null);
  const [timeline, setTimeline] = useState<Timeline | null>(null);
  const [sound, setSound] = useState<Sound | null>(() => (soundCache?.root === root ? soundCache : null));
  const [soundMsg, setSoundMsg] = useState<string | null>(null);
  const [pending, setPending] = useState<ScoreEdit[]>(() => drafts.get(item.jobId)?.edits ?? []);
  const [sending, setSending] = useState<{ prev: JobStatus | null } | null>(null);
  const mine = useRef(false); // 지금 기다리는 새 판이 이 화면에서 보낸 수정인지
  const [watching, setWatching] = useState(false); // 서버가 일하는 중이었는지 (끝난 순간을 알려고)
  const [notice, setNotice] = useState<string | null>(null);

  const [selection, setSelection] = useState<Selection | null>(null);
  const [picked, setPicked] = useState<NoteRef | null>(null);
  const [tab, setTab] = useState<Tab>("score");
  const chatFolded = useRef(false); // 휴대폰에서 자리를 내려고 이 화면이 접은 대화창은 악보로 돌아오면 다시 연다
  const [redrawn, setRedrawn] = useState(false); // 방금 보낸 수정으로 악보가 다시 그려졌음
  const rollHeight = useRollHeight();

  // 직접 편집 (3-15)
  const [editTab, setEditTab] = useState<EditTab>("note");
  const [pen, setPen] = useState<PenTool>("select");
  const [editRole, setEditRole] = useState<string | null>(null);
  const [grid, setGrid] = useState(0.5);
  const [noteLen, setNoteLen] = useState(1);
  const [clip, setClip] = useState<Clip | null>(null);
  const [past, setPast] = useState<ScoreEdit[][]>([]); // 취소·다시 하기: 적용 전 수정 목록의 지난 모습
  const [future, setFuture] = useState<ScoreEdit[][]>([]);

  const [compareMode, setCompareMode] = useState<CompareMode>("alt");
  const [editMode, setEditMode] = useState<CompareMode>("score");
  const mode: CompareMode = tab === "compare" ? compareMode : tab === "edit" ? editMode : "score";
  const [rate, setRate] = useState(1);
  const [loop, setLoop] = useState(false);
  const [balance, setBalance] = useState(0.5);
  const [muted, setMuted] = useState<Set<string>>(new Set());
  const [scorePart, setScorePart] = useState<{ id: string; xml: string | null }>({ id: "all", xml: null }); // 악보의 파트 탭
  const onScorePart = useCallback((id: string, xml: string | null) => setScorePart({ id, xml }), []);
  const [play, setPlay] = useState<"idle" | "loading" | "playing">("idle");
  const [cursor, setCursor] = useState(0);
  const [now, setNow] = useState<{ bar: number; source: Where["source"] } | null>(null);
  const player = useRef<ComparePlayer | null>(null);
  const getPlayer = () => (player.current ??= new ComparePlayer());
  const active = play !== "idle";

  // ---- 자료 받기 ----
  useEffect(() => {
    if (!ready) return;
    let alive = true;
    fetchParts<PartsJson>(apiUrl, item.jobId, key, version)
      .then((data) => {
        if (!alive) return;
        setBase({ version, data });
        setPicked(null);
        setSending(null);
        setPast([]);
        setFuture([]);
        const draft = drafts.get(item.jobId);
        if (draft && draft.version !== version) {
          // 내가 보낸 수정이 적용됐으면 비우고, 대화로 먼저 바뀌었으면 음 번호가 어긋나므로 지우고 알린다
          drafts.delete(item.jobId);
          setPending([]);
          if (!mine.current) setNotice("악보가 바뀌어, 적용하지 않은 수정은 지웠습니다. 바뀐 악보에서 다시 고쳐 주세요.");
        }
        if (mine.current) setRedrawn(true);
        mine.current = false;
      })
      .catch((e) => alive && setNotice(e instanceof Error ? e.message : "악보 음표를 받지 못했습니다"));
    return () => {
      alive = false;
    };
  }, [apiUrl, item.jobId, key, version, ready]);

  useEffect(() => {
    if (!ready) return;
    let alive = true;
    (async () => {
      const t = await fetchTimeline(apiUrl, item.jobId, key).catch(() => null);
      if (!alive) return;
      if (!t) {
        setTimeline({ beats: [], sound: false });
        setSoundMsg("원음을 불러오지 못했습니다. 잠시 뒤 화면을 새로 고쳐 주세요. 채보음은 들을 수 있습니다.");
        return;
      }
      setTimeline(t);
      if (soundCache?.root === root || !t.sound || t.beats.length < 2) return;
      setSoundMsg("원음을 불러오는 중…");
      try {
        const buffer = await decodeMono(await fetchSound(apiUrl, item.jobId, key));
        soundCache = { root, buffer, peaks: peaksOf(buffer) };
        if (!alive) return;
        setSound(soundCache);
        setSoundMsg(null);
      } catch {
        if (alive) setSoundMsg("보관 중인 원음을 열지 못했습니다.");
      }
    })();
    return () => {
      alive = false;
    };
  }, [apiUrl, item.jobId, key, root, ready, version]); // version: 다시 들은 마디는 박 자리도 바뀐다

  // 수정이 서버에서 실패했으면 알리고, 고친 것은 그대로 둔다 (보낸 뒤에 새로 읽은 상태만 본다)
  if (sending && status && status !== sending.prev && status.status === "done" && status.edit_error) {
    setSending(null);
    setNotice(`악보는 그대로 두었습니다: ${status.edit_error}`);
  }
  // 대화로 시작한 수정·다시 듣기가 안 됐을 때도 알린다
  if (working !== watching) {
    setWatching(working);
    if (!working && !sending && status?.status === "done" && status.edit_error) setNotice(`악보는 그대로 두었습니다: ${status.edit_error}`);
  }

  // ---- 계산 ----
  const data = useMemo(() => (base ? applyEdits(base.data, pending) : null), [base, pending]);
  const starts = useMemo(() => (base ? barStarts(base.data) : [0, 1]), [base]);
  const map = useMemo(() => (base && timeline ? timeMap(timeline.beats, base.data) : null), [timeline, base]);
  const infos = useMemo(
    () => (base && done ? partInfos(base.data, done.arrangement, done.instrument, done.parts).filter((i) => base.data.parts[i.role].length) : []),
    [done, base],
  );
  // 합주 총보처럼 보표가 역할보다 많은 악보: 고른 보표에 적힌 음만
  const staffOnly = useMemo(
    () => (tab === "score" && scorePart.id !== "all" && scorePart.xml && base ? notesOfPart(scorePart.xml, scorePart.id, base.data.parts, base.data.tpb) : null),
    [tab, scorePart, base],
  );
  const tracks = useMemo<CompareTrack[]>(() => {
    if (!data || !map) return [];
    return infos.map((i) => ({
      role: i.role,
      program: i.program,
      notes: ((staffOnly ?? data.parts)[i.role] ?? []).flatMap(([t, l, ps]) => {
        const time = map.toSec(t);
        const sound = data.sounding?.[i.role] ?? 0; // 남자 노래는 한 옥타브 낮게 소리 남
        return ps.map((p) => ({ midi: isDrums(i.role) ? p : p + sound, time, duration: map.toSec(t + l) - time }));
      }),
    }));
  }, [data, map, infos, staffOnly]);
  const orig = map?.synced ? sound : null;
  // 소리는 악보에 적힌 음 그대로. 조옮김한 악보를 원음과 견주어 들을 때만 원음 높이로 되돌린다
  const shiftFor = (m: CompareMode) => (orig && (tab === "compare" || m === "alt" || m === "both") ? -(data?.transpose ?? 0) : 0);
  const summary = (done?.summary ?? {}) as { written?: boolean; key?: string; tempo?: number; check_bars?: number[]; sheet?: { check_bars?: number[] }; verify?: { bars?: number[] } | null };
  const asWritten = !!summary.written;
  const serverEdits = done?.edits ?? [];
  const busy = working || !!sending || !base || base.version !== version;
  const roles = infos.map((i) => i.role);
  const activePart = infos.find((i) => i.role === editRole) ?? infos.find((i) => !isDrums(i.role)) ?? infos[0];

  useEffect(() => {
    getPlayer().setTracks(tracks);
  }, [tracks]);
  useEffect(() => {
    getPlayer().setOriginal(orig?.buffer ?? null);
  }, [orig]);
  // 악보에서 한 파트만 고르면 그 보표에 적힌 역할만 소리 낸다 (멜로디만 보면 멜로디만 들림)
  const offScore = useMemo(() => {
    if (scorePart.id === "all" || !scorePart.xml || !base || staffOnly) return NONE;
    const mine = new Set(rolesByPart(scorePart.xml, base.data.parts, base.data.tpb)[scorePart.id] ?? []);
    return mine.size ? new Set(infos.map((i) => i.role).filter((r) => !mine.has(r))) : NONE;
  }, [scorePart, base, infos, staffOnly]);
  useEffect(() => {
    const off = tab === "compare" ? new Set([...muted, ...offScore]) : tab === "score" ? offScore : NONE; // 파트 끄기는 비교 듣기에서만
    getPlayer().setMuted(off);
  }, [muted, tab, offScore]);
  useEffect(() => {
    const onHide = () => {
      if (!document.hidden || !player.current?.playing) return;
      player.current.stop();
      setPlay("idle");
      setNow(null);
    };
    document.addEventListener("visibilitychange", onHide);
    return () => {
      document.removeEventListener("visibilitychange", onHide);
      player.current?.dispose();
      player.current = null;
    };
  }, []);
  useEffect(() => {
    const roles = infos.map((i) => i.role);
    onSelection(selection, infos.map((i) => `${partKey(i.role, roles)} = ${i.label}`));
  }, [selection, infos, onSelection]);
  useEffect(() => () => onSelection(null, []), [onSelection]);
  useEffect(() => {
    if (pending.length) drafts.set(item.jobId, { version, edits: pending });
    else drafts.delete(item.jobId);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- version 이 바뀔 때의 정리는 위 fetchParts 에서
  }, [pending, item.jobId]);

  // ---- 듣기 ----
  const where = useCallback(() => player.current?.where() ?? null, []);
  function stop() {
    const w = player.current?.where();
    player.current?.stop();
    setPlay("idle");
    setNow(null);
    if (w) setCursor(w.sec);
  }
  async function start(o: { sel?: Selection | null; at?: number; mode?: CompareMode; rate?: number; loop?: boolean } = {}) {
    if (!map || !data) return;
    const m = o.mode ?? mode;
    let sel = o.sel === undefined ? selection : o.sel;
    if (!sel && m === "alt" && orig) {
      // 번갈아 듣기는 구간이 있어야 한다: 지금 자리의 마디부터
      const b = barAt(starts, map.toTick(o.at ?? cursor));
      sel = { bar: b, barEnd: b };
      setSelection(sel);
    }
    const end = Math.max(orig?.buffer.duration ?? 0, map.toSec(starts[starts.length - 1]));
    let from = o.at ?? cursor;
    let to = end;
    if (sel && tab === "score" && sel.bar === sel.barEnd && !(o.loop ?? loop)) from = map.toSec(starts[sel.bar - 1]); // 악보: 고른 마디부터 끝까지
    else if (sel) {
      from = map.toSec(starts[sel.bar - 1]);
      to = map.toSec(starts[Math.min(sel.barEnd, starts.length - 1)]);
    } else if (from >= end - 0.3) from = Math.min(0, map.toSec(starts[0]));
    const p = getPlayer();
    p.setBalance(m === "both" ? balance : 0.5);
    setPlay("loading");
    try {
      await p.play({
        from,
        to,
        mode: m,
        rate: o.rate ?? rate,
        loop: o.loop ?? loop,
        shift: shiftFor(m),
        onEnd: () => {
          setPlay("idle");
          setNow(null);
          setCursor(from);
        },
      });
      if (p.playing) setPlay("playing");
    } catch (e) {
      setPlay("idle");
      setNotice(e instanceof Error ? `소리를 내지 못했습니다: ${e.message}` : "소리를 내지 못했습니다");
    }
  }
  useEffect(() => {
    if (play !== "playing" || !map) return;
    const t = window.setInterval(() => {
      const w = player.current?.where();
      if (!w) return;
      const bar = barAt(starts, map.toTick(w.sec + 0.02));
      setNow((n) => (n?.bar === bar && n.source === w.source ? n : { bar, source: w.source }));
    }, 80);
    return () => window.clearInterval(t);
  }, [play, map, starts]);

  // ---- 고르기 ----
  function select(s: Selection | null) {
    setSelection(s);
    if (!s || !picked || picked.bar < s.bar || picked.bar > s.barEnd) setPicked(null);
    if (s && map) setCursor(map.toSec(starts[s.bar - 1]));
    if (active && s) void start({ sel: s });
  }
  function tap(role: string, note: number) {
    const i = infos.find((x) => x.role === role);
    if (i) void getPlayer().tap(i.program, [note + shiftFor(mode) + (data?.sounding?.[role] ?? 0)]).catch(() => {});
  }
  function pick(n: NoteRef | null) {
    setPicked(n);
    if (!n) return;
    setEditRole(n.role);
    if (!selection || n.bar < selection.bar || n.bar > selection.barEnd) {
      setSelection({ bar: n.bar, barEnd: n.bar });
      if (map) setCursor(map.toSec(starts[n.bar - 1]));
    }
    if (!active) tap(n.role, n.note);
  }
  /** 악보에서 누른 음표 → 고칠 수 있는 음 */
  function pickOnScore(p: ScorePick) {
    if (data && p.onset !== undefined && p.pitch !== undefined) {
      const tick = p.onset * data.tpb;
      for (const i of infos) {
        if (isDrums(i.role)) continue;
        const ev = eventsInBar(data.parts[i.role] ?? [], starts, p.bar);
        // 붙임줄로 이어진 뒤쪽 음표를 눌러도 그 음으로
        const k = ev.findIndex(({ e }) => e[0] <= tick + 20 && tick + 20 < e[0] + e[1] && e[2].includes(p.pitch!));
        if (k >= 0) {
          pick({ role: i.role, bar: p.bar, index: k + 1, note: p.pitch });
          return;
        }
      }
    }
    if (p.extend && selection) select({ bar: Math.min(selection.bar, p.bar), barEnd: Math.max(selection.barEnd, p.bar) });
    else select({ bar: p.bar, barEnd: p.bar });
  }

  // ---- 고치기 ----
  function change(next: ScoreEdit[]) {
    setNotice(null);
    setRedrawn(false);
    setPast((h) => [...h.slice(-99), pending]);
    setFuture([]);
    setPending(next);
  }
  function edit(e: ScoreEdit, next?: NoteRef | null) {
    if (busy) return;
    change([...pending, e]);
    if (next !== undefined) setPicked(next);
  }
  function editMany(es: ScoreEdit[], sel?: Selection) {
    if (busy || !es.length) return;
    change([...pending, ...es]);
    setPicked(null);
    if (sel) select(sel);
  }
  function undoLocal() {
    if (busy || !pending.length) return;
    setFuture((f) => [...f, pending]);
    setPending(past.length ? past[past.length - 1] : pending.slice(0, -1));
    setPast((h) => h.slice(0, -1));
    setPicked(null);
  }
  function redoLocal() {
    if (busy || !future.length) return;
    setPast((h) => [...h, pending]);
    setPending(future[future.length - 1]);
    setFuture((f) => f.slice(0, -1));
    setPicked(null);
  }
  /** 그림에서 끌어 놓은 음: 높이만 바뀌었으면 한 음 고치기, 자리·길이까지면 마디 다시 쓰기 */
  function dropNote(n: NoteRef, to: { tick: number; length: number; pitch: number }) {
    if (!data || busy) return;
    const ev = eventsInBar(data.parts[n.role] ?? [], starts, n.bar)[n.index - 1]?.e;
    if (!ev) return;
    if (ev[0] === to.tick && ev[1] === to.length) {
      movePitch(n, to.pitch - n.note);
      return;
    }
    const single = infos.find((i) => i.role === n.role)?.single ?? false;
    const r = changeNote(data, starts, n, to, single);
    if (r) edit(r.edit, r.ref);
  }
  function placeNote(to: { tick: number; length: number; pitch: number }) {
    if (!data || busy || !activePart) return;
    const r = drawNote(data, starts, activePart.role, to, activePart.single);
    if (r) edit(r.edit, r.ref);
  }
  function movePitch(n: NoteRef, semis: number) {
    const to = n.note + semis;
    if (busy || to < 21 || to > 108) return;
    const part = partKey(n.role, roles);
    const merged = (cur: ScoreEdit[]): ScoreEdit[] => {
      // 같은 음을 이어서 옮기면 한 건으로 합친다
      const last = cur[cur.length - 1];
      const same = last?.op === "set_pitch" && last.part === part && last.bar === n.bar && last.index === n.index && last.pitch === noteName(n.note);
      const from = same ? last.note! : n.note;
      const rest = same ? cur.slice(0, -1) : cur;
      return from === to ? rest : [...rest, { op: "set_pitch", part, bar: n.bar, index: n.index, note: from, pitch: noteName(to) }];
    };
    change(merged(pending));
    setPicked({ ...n, note: to });
    if (!active) tap(n.role, to);
  }
  function removePicked(n: NoteRef) {
    edit({ op: "delete_note", part: partKey(n.role, roles), bar: n.bar, index: n.index, note: n.note }, null);
  }
  /** 고른 마디를 원음에서 다시 듣고 고친다 (3-17). 아직 적용하지 않은 수정은 먼저 함께 적용된다 */
  function relisten() {
    if (!selection) return;
    const { bar, barEnd } = selection;
    void send([...compact(pending), { op: "heard", bar, bar_end: barEnd }], false, () => relistenJob(apiUrl, item.jobId, key, bar, barEnd, compact(pending)));
  }
  async function send(edits: ScoreEdit[], reset = false, post: () => Promise<unknown> = () => editJob(apiUrl, item.jobId, key, edits, reset, !!currentProfile()?.train_consent)) {
    if (busy) return;
    if (active) stop();
    setNotice(null);
    setRedrawn(false);
    setSending({ prev: status });
    mine.current = true;
    try {
      await post();
      history.touch(item.jobId);
      logArrangement({
        kind: "edit", job: item.jobId, arrangement: item.arrangement, level: item.level, edits: reset ? [] : edits.map(({ notes, ...e }) => (notes ? { ...e, index: notes.length } : e)), detail: reset ? "undo" : "studio",
      });
    } catch (e) {
      mine.current = false;
      setSending(null);
      setNotice(e instanceof Error ? e.message : "수정을 적용하지 못했습니다");
    }
  }
  /** 고친 것(과 편곡 버튼의 수정)을 서버로 보내 악보를 다시 그린다 */
  function apply(extra: ScoreEdit[] = []) {
    const all = compact([...pending, ...extra]);
    if (all.length) void send(all);
  }
  function undo() {
    if (pending.length) undoLocal();
    else if (serverEdits.length) void send(serverEdits.slice(0, -1), true);
  }

  async function openLocal(f: File) {
    setSoundMsg("원음을 여는 중…");
    try {
      const buffer = await decodeMono(await f.arrayBuffer());
      soundCache = { root, buffer, peaks: peaksOf(buffer) };
      setSound(soundCache);
      setSoundMsg(null);
    } catch {
      setSoundMsg("이 파일의 소리를 열지 못했습니다. mp3·m4a·wav 파일로 다시 골라 주세요.");
    }
  }

  // ---- 키보드 ----
  const keys = useRef<(e: KeyboardEvent) => void>(() => {});
  useEffect(() => {
    keys.current = (e) => {
      const el = e.target as HTMLElement;
      if (tab === "arrange" || tab === "files" || e.altKey) return;
      if (el.closest?.("input:not([type=checkbox]), textarea, select, [contenteditable]")) return;
      if (e.ctrlKey || e.metaKey) {
        const k = e.key.toLowerCase();
        if (!data || !activePart || asWritten || busy) return;
        if (k === "z" || k === "y") {
          e.preventDefault();
          if (k === "y" || e.shiftKey) redoLocal();
          else undoLocal();
        } else if (selection && tab === "edit" && !window.getSelection()?.toString()) {
          const cut: ScoreEdit = { op: "clear", part: partKey(activePart.role, roles), bar: selection.bar, bar_end: selection.barEnd };
          const here = () => copyBars(data, starts, [activePart.role], selection);
          const put = (c: Clip, bar: number) => {
            const r = pasteBars(data, starts, c, bar, activePart.role);
            editMany(r.edits, r.selection);
          };
          if (k === "c") setClip(here());
          else if (k === "x") {
            setClip(here());
            editMany([cut]);
          } else if (k === "v" && clip) put(clip, selection.bar);
          else if (k === "d" && selection.barEnd < starts.length - 1) put(here(), selection.barEnd + 1);
          else return;
          e.preventDefault();
        }
        return;
      }
      if (e.key === " ") {
        if (el.closest?.("button, summary, a")) return;
        e.preventDefault();
        if (active) stop();
        else void start();
      } else if (e.key === "Escape") {
        setPicked(null);
        setSelection(null);
      } else if (picked && (e.key === "ArrowUp" || e.key === "ArrowDown")) {
        e.preventDefault();
        movePitch(picked, (e.key === "ArrowUp" ? 1 : -1) * (e.shiftKey ? 12 : 1));
      } else if (picked && (e.key === "Delete" || e.key === "Backspace")) {
        e.preventDefault();
        removePicked(picked);
      } else if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
        const d = e.key === "ArrowRight" ? 1 : -1;
        if (picked && data) {
          e.preventDefault();
          const ev = data.parts[picked.role] ?? [];
          const at = eventsInBar(ev, starts, picked.bar)[picked.index - 1]?.i;
          const to = at === undefined ? undefined : ev[at + d];
          if (at === undefined || !to) return;
          const bar = barAt(starts, to[0]);
          pick({ role: picked.role, bar, index: eventsInBar(ev, starts, bar).findIndex(({ i }) => i === at + d) + 1, note: Math.max(...to[2]) });
        } else if (selection) {
          e.preventDefault();
          const b = Math.min(starts.length - 1, Math.max(1, (d > 0 ? selection.barEnd : selection.bar) + d));
          select({ bar: b, barEnd: b });
        }
      }
    };
  });
  useEffect(() => {
    const on = (e: KeyboardEvent) => keys.current(e);
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, []);

  function openTab(t: Tab) {
    if (t === tab) return;
    if (active) stop();
    setRedrawn(false);
    setTab(t);
    if (!narrow) return;
    // 휴대폰: 대화창은 악보 탭에서만 함께 보인다 (다른 탭은 화면을 다 쓴다)
    const full = t !== "score";
    if (full && chatOpen) {
      chatFolded.current = true;
      onChatOpen(false);
    } else if (!full && chatFolded.current) {
      chatFolded.current = false;
      onChatOpen(true);
    }
  }

  const versions = items.filter((h) => (h.sourceJob ?? h.jobId) === root);
  const header = (
    <header className="flex shrink-0 items-center gap-1.5 border-b border-line bg-white px-2 py-1.5 sm:gap-2">
      <button type="button" onClick={onMenu} aria-label="메뉴 열기" className="rounded p-2 hover:bg-paper">
        <span className="block h-0.5 w-4 bg-foreground" />
        <span className="mt-1 block h-0.5 w-4 bg-foreground" />
        <span className="mt-1 block h-0.5 w-4 bg-foreground" />
      </button>
      <div className="min-w-0 flex-1 sm:flex sm:items-center sm:gap-3">
        <h1 className="truncate text-sm font-semibold">{done?.title || item.title}</h1>
        {versions.length > 1 ? (
          <select
            aria-label="편곡 버전"
            value={item.jobId}
            onChange={(e) => onOpenJob(e.target.value)}
            className="max-w-full truncate rounded border border-line bg-white px-1 py-0.5 text-xs text-muted"
          >
            {versions.map((h) => (
              <option key={h.jobId} value={h.jobId}>
                {nameOf(h)}
              </option>
            ))}
          </select>
        ) : (
          <p className="truncate text-xs text-muted">{nameOf(item)}</p>
        )}
      </div>
      <Btn onClick={undo} disabled={busy || (!pending.length && !serverEdits.length)} label="마지막 수정 되돌리기">
        ↶<span className="hidden sm:inline"> 되돌리기</span>
      </Btn>
      <Btn
        onClick={() => {
          chatFolded.current = false;
          onChatOpen(!chatOpen);
        }}
        label={chatOpen ? "대화창 접기" : "대화창 열기"}
      >
        💬 {chatOpen ? "접기" : "대화"}
      </Btn>
      <FullscreenButton />
      <Btn onClick={onClose} label="작업실 닫기">
        ✕
      </Btn>
    </header>
  );

  // 아직 완성본이 없으면 (불러오는 중·다시 편곡하는 중·실패) 진행 카드
  if (!done) {
    return (
      <div className="flex min-h-0 min-w-0 flex-1 flex-col bg-paper/60">
        {header}
        <div className="mx-auto w-full max-w-2xl p-4">
          <JobCard item={item} apiUrl={apiUrl} />
        </div>
      </div>
    );
  }

  const checks = (summary.check_bars ?? summary.sheet?.check_bars ?? summary.verify?.bars ?? []).slice(0, 12);
  const bars = selection ? `${selection.bar}${selection.barEnd > selection.bar ? `~${selection.barEnd}` : ""}마디` : null;
  const withScore = tab === "score" || tab === "compare";
  const listening = working && status?.status === "transcribing";
  const lastEdit = serverEdits[serverEdits.length - 1];
  const reheard = lastEdit?.op === "heard" && !busy && !pending.length ? lastEdit : null; // 방금 다시 듣고 고친 마디
  const canRelisten = !!map?.synced && !!timeline?.sound && !asWritten;
  const strip = (editing: boolean) =>
    data && map ? (
      <CompareStrip
        data={data}
        infos={infos}
        hidden={editing ? NONE : muted}
        starts={starts}
        map={map}
        peaks={orig?.peaks ?? null}
        duration={orig?.buffer.duration ?? 0}
        selection={selection}
        picked={picked}
        cursor={cursor}
        playing={play === "playing"}
        where={where}
        edit={
          editing && activePart
            ? {
                role: activePart.role, tool: pen, grid: grid * data.tpb, length: noteLen * data.tpb, height: rollHeight, pitchOnly: asWritten,
                onChange: dropNote, onDraw: placeNote, onErase: removePicked, onTap: (r, q) => !active && tap(r, q),
              }
            : null
        }
        onSelect={select}
        onPickNote={pick}
        onCursor={(sec) => {
          setCursor(sec);
          setSelection(null);
          setPicked(null);
          if (active && mode !== "alt") void start({ sel: null, at: sec });
          else if (active) stop();
        }}
      />
    ) : (
      <p className="py-8 text-center text-sm text-muted">악보 음표를 받는 중…</p>
    );
  const transport = (modes: CompareMode[], setMode: (m: CompareMode) => void, parts: typeof infos, extra?: React.ReactNode) => (
    <Transport
      play={play}
      now={now}
      ready={!!data && !!map}
      hasOriginal={!!orig}
      label={tab === "score" && selection && selection.bar === selection.barEnd && !loop ? `${bars}부터` : bars ?? "처음부터"}
      modes={modes}
      mode={mode}
      rate={rate}
      loop={loop}
      balance={balance}
      infos={parts}
      muted={muted}
      onToggle={() => (active ? stop() : void start())}
      onMode={(m) => {
        setMode(m);
        if (active) void start({ mode: m });
      }}
      onRate={(r) => {
        setRate(r);
        if (active) void start({ rate: r });
      }}
      onLoop={(l) => {
        setLoop(l);
        if (active) void start({ loop: l });
      }}
      onBalance={(v) => {
        setBalance(v);
        getPlayer().setBalance(v);
      }}
      onMuted={setMuted}
    >
      {extra}
    </Transport>
  );

  return (
    <div className="flex min-h-0 min-w-0 flex-1 flex-col bg-paper/60">
      {header}

      <nav aria-label="작업실" className="flex shrink-0 items-center overflow-x-auto border-b border-line bg-white px-1 sm:px-2">
        {TABS.map((t) => (
          <button
            key={t.value}
            type="button"
            aria-current={tab === t.value ? "page" : undefined}
            onClick={() => openTab(t.value)}
            className={`-mb-px shrink-0 whitespace-nowrap border-b-2 px-3 py-3 text-sm transition sm:px-4 ${
              tab === t.value ? "border-accent font-medium text-accent-ink" : "border-transparent text-muted hover:text-foreground"
            }`}
          >
            {t.label}
          </button>
        ))}
        <span className="ml-auto truncate px-1 text-xs text-muted" aria-live="polite">
          {busy && base ? (listening ? "원음을 다시 듣는 중…" : "그리는 중…") : ""}
        </span>
      </nav>
      {notice && (
        <p className="flex shrink-0 items-start gap-2 border-b border-line bg-white px-3 py-1.5 text-xs text-red-600" role="alert">
          <span className="flex-1">{notice}</span>
          <button type="button" onClick={() => setNotice(null)} aria-label="알림 닫기">
            ✕
          </button>
        </p>
      )}
      {redrawn && !busy && !withScore && (
        <p className="flex shrink-0 items-center gap-2 border-b border-line bg-white px-3 py-1.5 text-xs" role="status">
          악보를 다시 그렸습니다.
          <Btn onClick={() => openTab("score")}>악보에서 보기</Btn>
        </p>
      )}

      {tab === "score" && (
        <section aria-label="악보 듣기" className="shrink-0 border-b border-line bg-white px-2 py-1.5 sm:px-3">
          {transport(
            ["score"],
            () => {},
            [],
            selection && (
              <span className="flex flex-wrap items-center gap-1.5">
                <Btn onClick={() => openTab("compare")}>원음과 비교</Btn>
                <Btn onClick={() => openTab("edit")}>이 마디 편집</Btn>
                <Btn onClick={() => select(null)} label="고르기 취소">
                  ✕
                </Btn>
              </span>
            ),
          )}
        </section>
      )}

      {tab === "compare" && (
        <section aria-label="원음과 채보 견주어 듣기" className="shrink-0 space-y-1.5 border-b border-line bg-white px-2 py-2 sm:px-3">
          {strip(false)}
          {data && starts.length > 1 && (
            <form
              key={`${selection?.bar ?? 1}:${selection?.barEnd ?? 1}:${starts.length}`}
              className="flex flex-wrap items-center gap-2 rounded-lg bg-paper px-2 py-1.5 text-xs"
              onSubmit={(e) => {
                e.preventDefault();
                const values = new FormData(e.currentTarget);
                const last = starts.length - 1;
                const first = Math.max(1, Math.min(last, Number(values.get("from")) || 1));
                const end = Math.max(first, Math.min(last, Number(values.get("to")) || first));
                const next = { bar: first, barEnd: end };
                setLoop(true);
                setSelection(next);
                setPicked(null);
                if (map) setCursor(map.toSec(starts[first - 1]));
                if (active) void start({ sel: next, loop: true });
              }}
            >
              <span className="font-medium">구간 연습</span>
              <label>시작 <input name="from" type="number" min={1} max={starts.length - 1} defaultValue={selection?.bar ?? 1} className="w-14 rounded border border-line bg-white px-1 py-1" /></label>
              <label>끝 <input name="to" type="number" min={1} max={starts.length - 1} defaultValue={selection?.barEnd ?? 1} className="w-14 rounded border border-line bg-white px-1 py-1" /></label>
              <span className="text-muted">마디 / 전체 {starts.length - 1}마디</span>
              <button type="submit" className="rounded border border-line bg-white px-2 py-1 hover:border-accent">구간 선택 · 반복</button>
              {selection && <button type="button" onClick={() => select(null)} className="text-muted underline">선택 해제</button>}
            </form>
          )}
          {transport(["alt", "orig", "score", "both"], setCompareMode, infos, selection && (
            <span className="flex flex-wrap items-center gap-1.5">
              {canRelisten && (
                <Btn onClick={relisten} disabled={busy || selection.barEnd - selection.bar >= MAX_RELISTEN_BARS} label={`${bars} 원음을 다시 듣고 고치기`}>
                  다시 듣고 고치기
                </Btn>
              )}
              <Btn onClick={() => openTab("edit")}>이 마디 편집</Btn>
            </span>
          ))}
          {listening ? (
            <p className="text-xs text-accent-ink" role="status">
              {status?.message ?? "원음을 다시 듣는 중"} — 같은 자리를 다섯 번 듣고 음과 박자를 고칩니다.
            </p>
          ) : reheard ? (
            <p className="flex flex-wrap items-center gap-1.5 text-xs" role="status">
              {reheard.bar}
              {reheard.bar_end! > reheard.bar! ? `~${reheard.bar_end}` : ""}마디를 다시 듣고 고쳤습니다 (더한 음 {reheard.added} · 뺀 음 {reheard.removed} · 자리 옮긴 음 {reheard.moved}).
              <Btn onClick={() => select({ bar: reheard.bar!, barEnd: reheard.bar_end! })}>들어 보기</Btn>
              <Btn onClick={undo}>되돌리기</Btn>
            </p>
          ) : canRelisten && selection && selection.barEnd - selection.bar >= MAX_RELISTEN_BARS ? (
            <p className="text-xs text-muted">다시 듣고 고치기는 한 번에 {MAX_RELISTEN_BARS}마디까지입니다.</p>
          ) : null}
          {shiftFor(mode) !== 0 && (
            <p className="text-xs text-muted">조옮김한 악보라, 여기서는 원음과 견줄 수 있게 원래 높이로 들려줍니다. 적힌 높이 그대로는 “악보” 탭에서 들을 수 있습니다.</p>
          )}
          {soundMsg ? (
            <p className="text-xs text-muted">{soundMsg}</p>
          ) : !orig && map ? (
            map.synced ? (
              <p className="text-xs text-muted">
                서버에 이 곡의 원음이 남아 있지 않습니다.{" "}
                <label className="cursor-pointer text-accent-ink underline underline-offset-2 focus-within:outline-2 focus-within:outline-accent">
                  올렸던 파일을 골라 견주어 듣기
                  <input
                    type="file"
                    accept="audio/*,video/*"
                    className="sr-only"
                    onChange={(e) => {
                      const f = e.target.files?.[0];
                      if (f) void openLocal(f);
                    }}
                  />
                </label>{" "}
                (이 브라우저에서만 열고 올리지 않습니다)
              </p>
            ) : (
              <p className="text-xs text-muted">악보에서 옮긴 곡이라 견줄 원음이 없습니다. 채보음은 들을 수 있습니다.</p>
            )
          ) : null}
        </section>
      )}

      {tab === "edit" && (
        <div className="min-h-0 flex-1 overflow-y-auto bg-white">
          <section aria-label="음 그림" className="space-y-1.5 px-2 pt-2 sm:px-3">
            {strip(true)}
            {transport(orig ? ["score", "orig"] : ["score"], setEditMode, [])}
          </section>
          {data && activePart && (
            <EditPanel
              tab={editTab}
              onTab={setEditTab}
              data={data}
              infos={infos}
              starts={starts}
              selection={selection}
              picked={picked}
              active={activePart}
              tool={pen}
              grid={grid}
              length={noteLen}
              clip={clip}
              busy={busy}
              asWritten={asWritten}
              canUndo={pending.length > 0}
              canRedo={future.length > 0}
              onActive={(r) => {
                setEditRole(r);
                setPicked(null);
                if (isDrums(r)) setPen("select");
              }}
              onTool={setPen}
              onGrid={setGrid}
              onLength={setNoteLen}
              onClip={setClip}
              onEdits={editMany}
              onEdit={edit}
              onMovePitch={movePitch}
              onSelect={select}
              onPick={pick}
              onUndo={undoLocal}
              onRedo={redoLocal}
            />
          )}
        </div>
      )}

      {(tab === "arrange" || tab === "files") && (
        <div className="min-h-0 flex-1 overflow-y-auto bg-white">
          <div className="mx-auto w-full max-w-4xl px-4 py-5">
            {tab === "files" ? (
              <Downloads apiUrl={apiUrl} jobId={item.jobId} accessKey={key} status={done} />
            ) : (
              data && (
                <ArrangePanel
                  item={item}
                  status={done}
                  infos={infos}
                  musicKey={summary.key ?? data.key}
                  tempo={summary.tempo ?? data.tempo}
                  busy={busy}
                  asWritten={asWritten}
                  onEdit={apply}
                  onOpenJob={onOpenJob}
                />
              )
            )}
          </div>
        </div>
      )}

      {/* 악보: 다른 탭에서는 가려만 둔다 (다시 그리는 데 몇 초 걸리므로) */}
      <div className={withScore ? "min-h-0 flex-1 overflow-y-auto" : "hidden"}>
        <div className="mx-auto w-full max-w-5xl space-y-3 px-2 py-3 sm:px-4">
          {tab === "score" && <ResultNotes status={done} />}
          {tab === "score" && checks.length > 0 && (
            <div className="flex flex-wrap items-center gap-1 text-xs text-muted">
              확인해 볼 마디
              {checks.map((b) => (
                <Btn key={b} onClick={() => select({ bar: b, barEnd: b })}>
                  {b}
                </Btn>
              ))}
            </div>
          )}
          <div className={`transition-opacity ${busy && base ? "opacity-60" : ""}`}>
            <ScoreBlock
              apiUrl={apiUrl}
              jobId={item.jobId}
              accessKey={key}
              version={version}
              viewer={{ selection, playingBar: now?.bar ?? null, onPick: pickOnScore }}
              tuning={tuningOf(serverEdits, (done?.summary as { tuning?: string } | null)?.tuning)}
              onPart={onScorePart}
            />
          </div>
        </div>
      </div>

      {pending.length > 0 && (
        <Pending
          pending={pending}
          busy={busy}
          onApply={() => apply()}
          onDiscard={() => {
            change([]);
            setPicked(null);
          }}
        />
      )}
    </div>
  );
}

function nameOf(h: HistoryItem) {
  const arr = h.description ?? ARRANGEMENTS.find((a) => a.value === h.arrangement)?.label ?? h.arrangement;
  return `${arr} · ${LEVELS.find((l) => l.value === h.level)?.label ?? h.level}`;
}

/** 브라우저 테두리까지 없애는 전체 화면 (아이폰은 지원하지 않아 버튼을 숨긴다) */
function FullscreenButton() {
  const on = useSyncExternalStore(
    (cb) => {
      document.addEventListener("fullscreenchange", cb);
      return () => document.removeEventListener("fullscreenchange", cb);
    },
    () => (document.fullscreenEnabled ? (document.fullscreenElement ? "on" : "off") : "none"),
    () => "none",
  );
  if (on === "none") return null;
  return (
    <span className="hidden sm:inline">
      <Btn
        label={on === "on" ? "전체 화면 끝내기" : "전체 화면"}
        onClick={() => void (on === "on" ? document.exitFullscreen() : document.documentElement.requestFullscreen()).catch(() => {})}
      >
        ⛶
      </Btn>
    </span>
  );
}
