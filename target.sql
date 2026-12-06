WITH 
  latest_revision AS (
    SELECT 
      DISTINCT ON (
        note_revision.note_id
      ) 
      note_revision.note_id AS parent_id, 
      note_revision.note_revision_id AS revision_id, 
      row_number() OVER (
        PARTITION BY 
          note_revision.note_id 
        ORDER BY 
          note_revision.created_at, 
          note_revision.note_revision_id
      ) AS version 
    FROM 
      note_revision 
    ORDER BY 
      note_revision.note_id, 
      note_revision.created_at DESC, 
      note_revision.note_revision_id DESC
  )
  SELECT 
    note_access(note.note_id) AS note_access_1, 
    note.note_id, 
    note.owner, 
    note.is_default, 
    note.title, 
    note.deleted_at, 
    note_revision.note_revision_id, 
    note_revision.note_id AS note_id_1, 
    note_revision.note_text, 
    note_revision.note_action_id, 
    note_revision.created_at, 
    latest_revision.version 
  FROM 
    note 
  JOIN 
    latest_revision 
    ON 
      latest_revision.parent_id = note.note_id 
  JOIN 
    note_revision 
    ON 
      note_revision.note_revision_id = latest_revision.revision_id 
  WHERE 
    note.deleted_at IS NULL 
    AND 
    note.owner = current_setting($1::VARCHAR) 
    AND 
    note.is_default;
