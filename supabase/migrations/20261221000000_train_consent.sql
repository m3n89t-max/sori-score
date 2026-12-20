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
