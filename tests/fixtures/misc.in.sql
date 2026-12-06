-- leading comment
select distinct a, count(*) as n from t left outer join u on u.id = t.id and (u.x = 1 or u.y = 2) join (select id from w where w.k > 0) as ww on ww.id = t.id where t.id in (select id from v) or t.flag group by a, b having count(*) > 1 order by n desc nulls last limit 10 offset 5;
select x::numeric(10,2), case when a then 'x y' else 'z' end from t, u where exists (select 1 from z where z.a = t.a);
with recursive r as (select 1 union all select n + 1 from r where n < 3) select * from r;
insert into t (a, b) values (1, 'x') returning a;
update t set a = 1 where b = 2;
delete from t where a = 1;
select 1 union all select n + 1 from r where n < 3; -- trailing
update t set a = 1, b = 2 from u where b = 2;
insert into t (a) select a from u;
insert into t (a, b) values (1, 'x'), (2, 'y') on conflict do nothing;
create table foo (id int primary key, name text not null);
