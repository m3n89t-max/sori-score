-- 학습용 자료 동의 (3-13, 2026-12-21)
-- 회원이 고친 마디를 원음 구간과 함께 채보 모델 학습에 써도 되는지. 기본은 동의 안 함.
-- 화면이 이 값을 읽어 수정 요청(POST /jobs/{id}/edit)에 train_ok 로 실어 보낸다. 거두면 변환 서버가 그 곡의 묶음을 지운다.

alter table public.profiles
  add column if not exists train_consent    boolean not null default false,
  add column if not exists train_consent_at timestamptz;

-- 본인만 켜고 끈다 (profiles 는 직접 고칠 수 없으므로 함수로)
create or replace function public.set_train_consent(p_ok boolean) returns boolean
language plpgsql security definer set search_path = '' as $$
begin
  if (select auth.uid()) is null then
    raise exception 'not_signed_in';
  end if;
  update public.profiles
     set train_consent = p_ok,
         train_consent_at = case when p_ok then now() else null end
   where id = (select auth.uid());
  return p_ok;
end $$;
revoke all on function public.set_train_consent(boolean) from public, anon;
grant execute on function public.set_train_consent(boolean) to authenticated;

-- me(): 화면이 동의 여부를 알도록 train_consent 를 더한다 (나머지는 20261214 판과 같음)
create or replace function public.me() returns json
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
                           'used', r.used, 'is_admin', r.is_admin, 'created_at', r.created_at,
                           'train_consent', r.train_consent);
end $$;
