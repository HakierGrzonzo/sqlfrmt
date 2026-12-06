-- leading comment
SELECT DISTINCT
  a,
  count(*) AS n
FROM
  t
LEFT OUTER JOIN
  u
  ON
    u.id = t.id
    AND
    (u.x = 1 OR u.y = 2)
JOIN
  (
    SELECT
      id
    FROM
      w
    WHERE
      w.k > 0
  ) AS ww
  ON
    ww.id = t.id
WHERE
  t.id IN (
    SELECT
      id
    FROM
      v
  )
  OR
  t.flag
GROUP BY
  a,
  b
HAVING
  count(*) > 1
ORDER BY
  n DESC NULLS LAST
LIMIT
  10
OFFSET
  5;

SELECT
  x::NUMERIC(10, 2),
  CASE WHEN a THEN 'x y' ELSE 'z' END
FROM
  t,
  u
WHERE
  EXISTS (
    SELECT
      1
    FROM
      z
    WHERE
      z.a = t.a
  );

WITH RECURSIVE
  r AS (
    SELECT
      1
    UNION ALL
    SELECT
      n + 1
    FROM
      r
    WHERE
      n < 3
  )
  SELECT
    *
  FROM
    r;

INSERT INTO
  t (a, b)
VALUES
  (1, 'x')
RETURNING
  a;

UPDATE
  t
SET
  a = 1
WHERE
  b = 2;

DELETE
FROM
  t
WHERE
  a = 1;

SELECT
  1
UNION ALL
SELECT
  n + 1
FROM
  r
WHERE
  n < 3; -- trailing

UPDATE
  t
SET
  a = 1,
  b = 2
FROM
  u
WHERE
  b = 2;

INSERT INTO
  t (a)
SELECT
  a
FROM
  u;

INSERT INTO
  t (a, b)
VALUES
  (1, 'x'),
  (2, 'y')
ON CONFLICT DO NOTHING;

CREATE TABLE
  foo (id INT PRIMARY KEY, name TEXT NOT NULL);
