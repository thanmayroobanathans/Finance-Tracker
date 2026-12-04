"""Double-entry guarantee, enforced by PostgreSQL itself.

A deferred constraint trigger checks, at COMMIT, that every transaction touched
in the database transaction has lines summing to exactly 0 paise, and that each
line's account belongs to the same user as the transaction. If either fails the
whole commit is rolled back with an IntegrityError. Because the check is
deferred, lines can be inserted one at a time inside ``transaction.atomic()``.
"""
from django.db import migrations

FORWARD = r"""
CREATE OR REPLACE FUNCTION pfms_assert_transaction_balanced(t_id bigint) RETURNS void AS $$
DECLARE
    total bigint;
    line_count integer;
BEGIN
    SELECT COALESCE(SUM(amount_paise), 0), COUNT(*)
      INTO total, line_count
      FROM transaction_lines
     WHERE transaction_id = t_id;
    IF line_count > 0 AND total <> 0 THEN
        RAISE EXCEPTION 'Unbalanced transaction %: lines sum to % paise, must be 0', t_id, total
            USING ERRCODE = 'check_violation';
    END IF;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION pfms_transaction_lines_check() RETURNS trigger AS $$
BEGIN
    IF TG_OP IN ('INSERT', 'UPDATE') THEN
        PERFORM pfms_assert_transaction_balanced(NEW.transaction_id);
        IF EXISTS (
            SELECT 1
              FROM transactions t
              JOIN accounts a ON a.id = NEW.account_id
             WHERE t.id = NEW.transaction_id
               AND a.user_id <> t.user_id
        ) THEN
            RAISE EXCEPTION 'Transaction % uses an account that belongs to another user', NEW.transaction_id
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    IF TG_OP IN ('UPDATE', 'DELETE') THEN
        PERFORM pfms_assert_transaction_balanced(OLD.transaction_id);
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE CONSTRAINT TRIGGER transaction_lines_balanced
    AFTER INSERT OR UPDATE OR DELETE ON transaction_lines
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION pfms_transaction_lines_check();
"""

REVERSE = r"""
DROP TRIGGER IF EXISTS transaction_lines_balanced ON transaction_lines;
DROP FUNCTION IF EXISTS pfms_transaction_lines_check();
DROP FUNCTION IF EXISTS pfms_assert_transaction_balanced(bigint);
"""


class Migration(migrations.Migration):
    dependencies = [("core", "0001_initial")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
