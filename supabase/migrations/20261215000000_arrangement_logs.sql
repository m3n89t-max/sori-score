-- 편곡 지식 모으기 (생태계 1단계)
-- 사용자들이 어떤 말로 무엇을 요청했고, AI 가 어떤 편성을 정했고, 사람이 어떻게 고쳤고, 결과가 좋았는지를 쌓는다.
-- 나중에 비슷한 요청이 오면 이 기록을 찾아 AI 에게 함께 건넨다(RAG, 2단계).
-- 개인정보 최소화: 회원 아이디·이메일·IP 는 넣지 않는다(회원 여부만). 악보·음원 내용도 넣지 않는다(저작권).
-- 같은 곡의 기록끼리는 job(작업 번호)으로 묶는다.

create table public.arrangement_logs (
  id          bigint generated always as identity primary key,
  created_at  timestamptz not null default now(),
  kind        text not null check (kind in ('start', 'rearrange', 'edit', 'download', 'feedback')),
  job         text,                -- 이 기록의 작업 번호
  source_job  text,                -- 다시 편곡이면 원본 작업 번호
  member      boolean not null default false,
  origin      text,                -- audio | link | sheet | score (어디서 온 곡인가)
  request     text,                -- 그 결정 직전 사용자의 말 (최대 600자)
  arrangement text,
  instrument  text,
  level       text,
  sources     jsonb,               -- 곡에 있다고 한 파트 ["vocals","guitar",...]
  parts       jsonb,               -- 자유 편성 [{role, instrument}]
  edits       jsonb,               -- 부분 수정 [{op, part, bar, ...}]
  detail      text,                -- download: 파일 종류 / feedback: 한 줄 의견
  rating      smallint check (rating in (-1, 1))
);

create index arrangement_logs_job on public.arrangement_logs (job);
create index arrangement_logs_created on public.arrangement_logs (created_at desc);

alter table public.arrangement_logs enable row level security;
-- 정책 없음: 표를 직접 읽거나 쓰지 못하고, 아래 함수로만 쓴다.

create or replace function public.log_arrangement(p jsonb)
returns void
language plpgsql
security definer
set search_path = public
as $$
declare
  k text := p->>'kind';
  r int := nullif(p->>'rating', '')::int;
begin
  if k is null or k not in ('start', 'rearrange', 'edit', 'download', 'feedback') then
    raise exception 'bad_kind';
  end if;
  if r is not null and r not in (-1, 1) then
    r := null;
  end if;
  insert into public.arrangement_logs
    (kind, job, source_job, member, origin, request, arrangement, instrument, level, sources, parts, edits, detail, rating)
  values (
    k,
    left(p->>'job', 40),
    left(p->>'source_job', 40),
    auth.uid() is not null,
    left(p->>'origin', 10),
    left(p->>'request', 600),
    left(p->>'arrangement', 20),
    left(p->>'instrument', 20),
    left(p->>'level', 10),
    case when jsonb_typeof(p->'sources') = 'array' and pg_column_size(p->'sources') < 1000 then p->'sources' end,
    case when jsonb_typeof(p->'parts') = 'array' and pg_column_size(p->'parts') < 4000 then p->'parts' end,
    case when jsonb_typeof(p->'edits') = 'array' and pg_column_size(p->'edits') < 8000 then p->'edits' end,
    left(p->>'detail', 300),
    r
  );
end;
$$;

-- 관리 화면: 최근 기록과 종류별 수
create or replace function public.admin_arrangement_logs(p_limit int default 200)
returns jsonb
language plpgsql
security definer
set search_path = public
as $$
begin
  if not public.is_admin() then
    raise exception 'not_admin';
  end if;
  return jsonb_build_object(
    'counts', (select coalesce(jsonb_object_agg(kind, n), '{}'::jsonb)
               from (select kind, count(*) n from arrangement_logs group by kind) c),
    'likes', (select count(*) from arrangement_logs where rating = 1),
    'dislikes', (select count(*) from arrangement_logs where rating = -1),
    'recent', (select coalesce(jsonb_agg(to_jsonb(l) - 'id' order by l.created_at desc), '[]'::jsonb)
               from (select * from arrangement_logs order by created_at desc limit least(greatest(p_limit, 1), 1000)) l)
  );
end;
$$;

revoke all on function public.log_arrangement(jsonb) from public;
revoke all on function public.admin_arrangement_logs(int) from public, anon;
grant execute on function public.log_arrangement(jsonb) to anon, authenticated;
grant execute on function public.admin_arrangement_logs(int) to authenticated;
