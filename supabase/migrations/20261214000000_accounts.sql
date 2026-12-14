-- 소리악보 회원 (2026-12-14)
-- 로그인: Supabase Auth (구글·카카오). 가입하면 변환 2곡(평생). 비회원은 맛보기(악보 앞부분)만.
-- 서버(Next.js)는 공개 키 + 사용자 토큰으로 아래 함수만 부른다. 비밀 키(service role)는 쓰지 않는다.

-- ---------- 회원 ------------------------------------------------------------------------------------------------
create table public.profiles (
  id            uuid primary key references auth.users on delete cascade,
  email         text,
  name          text,
  provider      text,                         -- google / kakao
  credits       int  not null default 2 check (credits >= 0),   -- 남은 변환 곡 수
  used          int  not null default 0,
  is_admin      boolean not null default false,
  created_at    timestamptz not null default now(),
  last_seen_at  timestamptz
);
alter table public.profiles enable row level security;
create policy "본인 정보만 읽기" on public.profiles for select using ((select auth.uid()) = id);

-- 관리자 이메일 (가입하면 자동으로 관리자). SQL 편집기에서 직접 넣는다:
--   insert into public.admin_emails values ('관리자@이메일');
create table public.admin_emails (email text primary key);
alter table public.admin_emails enable row level security;   -- 정책 없음 = 아무도 못 읽음

-- ---------- 변환 기록 (관리 화면 통계용) -------------------------------------------------------------------------
create table public.conversions (
  id          bigint generated always as identity primary key,
  user_id     uuid references auth.users on delete set null,
  kind        text not null check (kind in ('member', 'preview', 'unlock')),
  job_id      text,
  title       text,
  arrangement text,
  created_at  timestamptz not null default now()
);
create index conversions_created_at on public.conversions (created_at desc);
create index conversions_user on public.conversions (user_id);
alter table public.conversions enable row level security;
create policy "본인 기록만 읽기" on public.conversions for select using ((select auth.uid()) = user_id);

-- ---------- 가입하면 회원 정보 만들기 -------------------------------------------------------------------------------
create function public.handle_new_user() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  insert into public.profiles (id, email, name, provider, is_admin)
  values (
    new.id,
    new.email,
    coalesce(new.raw_user_meta_data ->> 'full_name', new.raw_user_meta_data ->> 'name',
             new.raw_user_meta_data ->> 'nickname', new.raw_user_meta_data ->> 'preferred_username'),
    new.raw_app_meta_data ->> 'provider',
    exists (select 1 from public.admin_emails a where lower(a.email) = lower(new.email))
  );
  return new;
end $$;
create trigger on_auth_user_created after insert on auth.users
  for each row execute function public.handle_new_user();

-- ---------- 회원 함수 ----------------------------------------------------------------------------------------------
-- 내 정보 (남은 곡 수 등). 관리자 이메일이 나중에 등록돼도 여기서 반영한다.
create function public.me() returns json
language plpgsql security definer set search_path = '' as $$
declare r public.profiles;
begin
  if auth.uid() is null then return null; end if;
  update public.profiles p
     set last_seen_at = now(),
         is_admin = p.is_admin or exists (select 1 from public.admin_emails a where lower(a.email) = lower(p.email))
   where p.id = auth.uid()
  returning * into r;
  if r.id is null then return null; end if;
  return json_build_object('email', r.email, 'name', r.name, 'provider', r.provider, 'credits', r.credits,
                           'used', r.used, 'is_admin', r.is_admin, 'created_at', r.created_at);
end $$;

-- 곡 1개 사용 (모자라면 오류 no_credits). kind: member = 새 변환, unlock = 맛보기를 전체 악보로
create function public.use_credit(p_kind text, p_title text default null, p_arrangement text default null,
                                  p_job text default null) returns int
language plpgsql security definer set search_path = '' as $$
declare left_ int;
begin
  if auth.uid() is null then raise exception 'not_signed_in'; end if;
  if p_kind not in ('member', 'unlock') then raise exception 'bad_kind'; end if;
  update public.profiles set credits = credits - 1, used = used + 1, last_seen_at = now()
   where id = auth.uid() and credits > 0
  returning credits into left_;
  if left_ is null then raise exception 'no_credits'; end if;
  insert into public.conversions (user_id, kind, title, arrangement, job_id)
  values (auth.uid(), p_kind, left(p_title, 200), p_arrangement, p_job);
  return left_;
end $$;

-- 방금 쓴 곡을 되돌림 (업로드·전체 악보 열기가 실패했을 때). 작업 번호가 아직 없고 15분 안에 쓴 것만.
create function public.refund_credit() returns int
language plpgsql security definer set search_path = '' as $$
declare c_id bigint; left_ int;
begin
  if auth.uid() is null then raise exception 'not_signed_in'; end if;
  select id into c_id from public.conversions
   where user_id = auth.uid() and kind in ('member', 'unlock') and job_id is null and created_at > now() - interval '15 minutes'
   order by created_at desc limit 1;
  if c_id is null then raise exception 'nothing_to_refund'; end if;
  delete from public.conversions where id = c_id;
  update public.profiles set credits = credits + 1, used = greatest(used - 1, 0) where id = auth.uid()
  returning credits into left_;
  return left_;
end $$;

-- 업로드가 끝나면 작업 번호를 기록 (되돌리기 불가가 됨)
create function public.attach_job(p_job text) returns void
language plpgsql security definer set search_path = '' as $$
begin
  if auth.uid() is null then raise exception 'not_signed_in'; end if;
  update public.conversions set job_id = p_job
   where id = (select id from public.conversions
                where user_id = auth.uid() and kind in ('member', 'unlock') and job_id is null
                order by created_at desc limit 1);
end $$;

-- 비회원 맛보기 기록 (통계용, 로그인 없이 부름). 제목만 남긴다.
create function public.log_preview(p_title text default null, p_job text default null) returns void
language sql security definer set search_path = '' as $$
  insert into public.conversions (user_id, kind, title, job_id) values (null, 'preview', left(p_title, 200), p_job);
$$;

-- ---------- 관리자 함수 --------------------------------------------------------------------------------------------
create function public.is_admin() returns boolean
language sql stable security definer set search_path = '' as $$
  select coalesce((select is_admin from public.profiles where id = auth.uid()), false);
$$;

-- 회원 수, 가입 추이, 변환 수, 회원 목록
create function public.admin_stats() returns json
language plpgsql security definer set search_path = '' as $$
begin
  if not public.is_admin() then raise exception 'not_admin'; end if;
  return json_build_object(
    'members', (select count(*) from public.profiles),
    'members_today', (select count(*) from public.profiles where created_at >= date_trunc('day', now() at time zone 'Asia/Seoul') at time zone 'Asia/Seoul'),
    'members_week', (select count(*) from public.profiles where created_at > now() - interval '7 days'),
    'by_provider', (select coalesce(json_object_agg(coalesce(provider, '?'), n), '{}'::json)
                      from (select provider, count(*) n from public.profiles group by provider) t),
    'conversions', (select coalesce(json_object_agg(kind, n), '{}'::json)
                      from (select kind, count(*) n from public.conversions group by kind) t),
    'daily', (select coalesce(json_agg(d order by d.day), '[]'::json) from (
                select to_char((created_at at time zone 'Asia/Seoul')::date, 'YYYY-MM-DD') as day,
                       count(*) filter (where kind = 'member') as member,
                       count(*) filter (where kind = 'preview') as preview,
                       count(*) filter (where kind = 'unlock') as unlock
                  from public.conversions where created_at > now() - interval '30 days'
                 group by 1) d),
    'signups', (select coalesce(json_agg(d order by d.day), '[]'::json) from (
                select to_char((created_at at time zone 'Asia/Seoul')::date, 'YYYY-MM-DD') as day, count(*) as n
                  from public.profiles where created_at > now() - interval '30 days' group by 1) d),
    'list', (select coalesce(json_agg(u order by u.created_at desc), '[]'::json) from (
                select id, email, name, provider, credits, used, is_admin, created_at, last_seen_at
                  from public.profiles order by created_at desc limit 500) u)
  );
end $$;

-- 회원에게 곡 수 더해 주기 (음수면 빼기)
create function public.admin_add_credits(p_user uuid, p_n int) returns int
language plpgsql security definer set search_path = '' as $$
declare left_ int;
begin
  if not public.is_admin() then raise exception 'not_admin'; end if;
  update public.profiles set credits = greatest(credits + p_n, 0) where id = p_user returning credits into left_;
  return left_;
end $$;

-- ---------- 실행 권한: 함수만 공개, 비회원은 맛보기 기록만 ------------------------------------------------------------
revoke execute on all functions in schema public from public, anon;
grant execute on function public.me(), public.use_credit(text, text, text, text), public.refund_credit(),
  public.attach_job(text), public.is_admin(), public.admin_stats(), public.admin_add_credits(uuid, int)
  to authenticated;
grant execute on function public.log_preview(text, text) to anon, authenticated;
