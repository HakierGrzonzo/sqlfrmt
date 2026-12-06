SELECT
  note_action.note_action_id
FROM
  note_action
WHERE
  note_action.note_id = $1::UUID
  AND
  note_action.status = $2::action_status
ORDER BY
  note_action.created_at ASC,
  note_action.note_action_id ASC
LIMIT
  $3::INTEGER;

SELECT
  note.note_id
FROM
  note
WHERE
  note.note_id = $1::UUID
FOR UPDATE;

SELECT
  a
FROM
  t
WHERE
  a = $1
ORDER BY
  a
LIMIT
  $2::INTEGER
OFFSET
  $3
FOR UPDATE OF t SKIP LOCKED;

SELECT
  a
FROM
  t
FOR NO KEY UPDATE NOWAIT;

SELECT
  *
FROM
  t
WHERE
  id IN (
    SELECT
      id
    FROM
      u
    ORDER BY
      id
    LIMIT
      $1
  )
FOR SHARE;

SELECT
  a
FROM
  t
FOR UPDATE
LIMIT
  1;
