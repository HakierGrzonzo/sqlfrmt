SELECT note_action.note_action_id 
FROM note_action 
WHERE note_action.note_id = $1::UUID AND note_action.status = $2::action_status ORDER BY note_action.created_at ASC, note_action.note_action_id ASC 
 LIMIT $3::INTEGER
;
SELECT note.note_id 
FROM note 
WHERE note.note_id = $1::UUID FOR UPDATE
;
select a from t where a = $1 order by a limit $2::integer offset $3 for update of t skip locked;
select a from t for no key update nowait;
select * from t where id in (select id from u order by id limit $1) for share;
select a from t for update limit 1;
