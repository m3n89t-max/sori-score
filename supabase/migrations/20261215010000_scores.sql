-- 내 악보함 (보관 ②): 회원마다 자기 악보 목록을 DB 에 둔다 → 어느 기기에서 로그인해도 같은 목록.
-- 악보 파일은 변환 서버(Modal)에 있고, 여기에는 목록과 그 악보를 여는 열쇠(access_key)만 둔다.
-- 본인 행만 읽고 쓸 수 있다(RLS). 회원 탈퇴(auth.users 삭제) 시 함께 지워진다.

create table public.scores (
  user_id     uuid not null references auth.users (id) on delete cascade,
  job_id      text not null check (job_id ~ '^[A-Za-z0-9_-]{6,40}$'),
  access_key  text not null check (length(access_key) between 8 and 128),
  api_url     text not null check (api_url ~ '^https://'),
  title       text not null default '' check (length(title) <= 120),
  arrangement text not null default 'score' check (length(arrangement) <= 20),
  level       text not null default 'easy' check (length(level) <= 10),
  status      text not null default 'running' check (status in ('running', 'done', 'error')),
  description text check (length(description) <= 200),
  source_job  text check (length(source_job) <= 40),
  plan        text check (plan in ('full', 'member', 'preview')),
  created_at  timestamptz not null default now(),
  updated_at  timestamptz not null default now(),
  primary key (user_id, job_id)
);

create index scores_user_created on public.scores (user_id, created_at desc);

alter table public.scores enable row level security;

create policy "scores: 본인 것 읽기" on public.scores for select to authenticated using (user_id = (select auth.uid()));
create policy "scores: 본인 것 추가" on public.scores for insert to authenticated with check (user_id = (select auth.uid()));
create policy "scores: 본인 것 수정" on public.scores for update to authenticated
  using (user_id = (select auth.uid())) with check (user_id = (select auth.uid()));
create policy "scores: 본인 것 삭제" on public.scores for delete to authenticated using (user_id = (select auth.uid()));

grant select, insert, update, delete on public.scores to authenticated;
revoke all on public.scores from anon;

-- 관리 화면: 보관 중인 악보 수
create or replace function public.admin_score_count()
returns bigint
language plpgsql
security definer
set search_path = public
as $$
begin
  if not public.is_admin() then
    raise exception 'not_admin';
  end if;
  return (select count(*) from public.scores);
end;
$$;
revoke all on function public.admin_score_count() from public, anon;
grant execute on function public.admin_score_count() to authenticated;
