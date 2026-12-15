-- 관리자(운영자) 계정은 곡 수를 쓰지 않는다(무제한, 기록은 남김). 관리자는 회원의 남은 곡 수를 숫자로 정할 수 있다.

create or replace function public.use_credit(p_kind text, p_title text default null, p_arrangement text default null,
                                             p_job text default null) returns int
language plpgsql security definer set search_path = '' as $$
declare left_ int;
begin
  if auth.uid() is null then raise exception 'not_signed_in'; end if;
  if p_kind not in ('member', 'unlock') then raise exception 'bad_kind'; end if;
  update public.profiles
     set credits = case when is_admin then credits else credits - 1 end, used = used + 1, last_seen_at = now()
   where id = auth.uid() and (credits > 0 or is_admin)
  returning credits into left_;
  if left_ is null then raise exception 'no_credits'; end if;
  insert into public.conversions (user_id, kind, title, arrangement, job_id)
  values (auth.uid(), p_kind, left(p_title, 200), p_arrangement, p_job);
  return left_;
end $$;

create or replace function public.refund_credit() returns int
language plpgsql security definer set search_path = '' as $$
declare c_id bigint; left_ int;
begin
  if auth.uid() is null then raise exception 'not_signed_in'; end if;
  select id into c_id from public.conversions
   where user_id = auth.uid() and kind in ('member', 'unlock') and job_id is null and created_at > now() - interval '15 minutes'
   order by created_at desc limit 1;
  if c_id is null then raise exception 'nothing_to_refund'; end if;
  delete from public.conversions where id = c_id;
  update public.profiles
     set credits = case when is_admin then credits else credits + 1 end, used = greatest(used - 1, 0)
   where id = auth.uid()
  returning credits into left_;
  return left_;
end $$;

-- 회원의 남은 곡 수를 정한다 (0 ~ 10000)
create or replace function public.admin_set_credits(p_user uuid, p_n int) returns int
language plpgsql security definer set search_path = '' as $$
declare left_ int;
begin
  if not public.is_admin() then raise exception 'not_admin'; end if;
  if p_n is null or p_n < 0 or p_n > 10000 then raise exception 'bad_count'; end if;
  update public.profiles set credits = p_n where id = p_user returning credits into left_;
  if left_ is null then raise exception 'no_member'; end if;
  return left_;
end $$;

revoke execute on function public.admin_set_credits(uuid, int) from public, anon;
grant execute on function public.admin_set_credits(uuid, int) to authenticated;
