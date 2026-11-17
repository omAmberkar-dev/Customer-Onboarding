-- An Individual customer's date of birth on the onboarding form (2026-11-16, following LAS's Customer Creation Request form,
-- which asks an Individual for a date of birth at least 21 years ago that matches the Aadhaar record; an Organization gives its
-- year of establishment instead). Run once on the portal database; running it again changes nothing.
--
-- Until it has run the portal still works: app.py (_birth_date_fields) finds no column, so the date of birth is neither saved
-- nor returned, but the submit still checks the one the form sends. Restart the backend after running it.
SET @has_column := (
  SELECT COUNT(*) FROM information_schema.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'vendor' AND COLUMN_NAME = 'date_of_birth'
);
SET @ddl := IF(@has_column = 0, 'ALTER TABLE vendor ADD COLUMN date_of_birth DATE NULL AFTER year_established', 'SELECT 1');
PREPARE add_date_of_birth FROM @ddl;
EXECUTE add_date_of_birth;
DEALLOCATE PREPARE add_date_of_birth;
