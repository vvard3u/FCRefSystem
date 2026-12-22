"""DB-01..05. Both schemas are temporary and rolled back even if an assertion fails."""

from pathlib import Path
import unittest
import uuid

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parents[2]
LEGACY = ROOT / "tests/postgres/FCRefSystem_PostgreSQL16.sql"
SUPPLY = ROOT / "backend/src/main/resources/schema.sql"


class ModelTests(unittest.TestCase):
    def setUp(self):
        self.db = psycopg.connect(host="127.0.0.1", hostaddr="127.0.0.1", dbname="postgres", autocommit=True)
        self.addCleanup(self.db.close)
        self.assertEqual(self.db.info.server_version // 10000, 16, "Run on the PostgreSQL 16 test cluster")
        self.enterContext(self.db.transaction(force_rollback=True))
        self.install(LEGACY)

    def install(self, script):
        schema = sql.Identifier("tp_" + uuid.uuid4().hex)
        self.db.execute(sql.SQL("create schema {}").format(schema))
        self.db.execute(sql.SQL("set local search_path to {}").format(schema))
        self.db.execute(script.read_text(encoding="utf-8"))

    def rows(self, query):
        return self.db.execute(query).fetchall()

    def tables(self):
        return {row[0] for row in self.rows(
            "select table_name from information_schema.tables where table_schema=current_schema()")}

    def rejected(self, statement, code):
        with self.assertRaises(psycopg.Error) as raised:
            # Nested transactions use SAVEPOINT, so subsequent checks see the original row.
            with self.db.transaction():
                self.db.execute(statement)
        self.assertEqual(raised.exception.sqlstate, code, str(raised.exception))

    def test_db01_structure(self):
        self.assertEqual(len(self.tables()), 18)
        self.assertEqual(self.rows("select count(*) from information_schema.columns "
                                   "where table_schema=current_schema()"), [(120,)])
        self.assertEqual(self.rows("select constraint_type, count(*) from information_schema.table_constraints "
                                   "where table_schema=current_schema() and constraint_type in ('FOREIGN KEY', 'PRIMARY KEY') "
                                   "group by constraint_type order by constraint_type"),
                         [("FOREIGN KEY", 31), ("PRIMARY KEY", 18)])

    def test_db02_reject_orphan_role(self):
        self.rejected("insert into app_user_roles values ('missing','MEMBER')", "23503")
        self.assertFalse(self.rows("select * from app_user_roles where user_id='missing'"))

    def test_db03_reject_null_login(self):
        self.rejected("insert into app_users values ('u',null,'dummy','Name',true)", "23502")
        self.assertFalse(self.rows("select * from app_users where id='u'"))

    def test_db02_db03_delivery_constraints(self):
        self.install(SUPPLY)
        self.rejected("insert into app_user_roles values ('missing','MEMBER')", "23503")
        self.rejected("insert into app_users values ('u',null,'dummy','Name',true)", "23502")
        self.assertFalse(self.rows("select * from app_user_roles where user_id='missing'"))
        self.assertFalse(self.rows("select * from app_users where id='u'"))

    def seed(self):
        self.db.execute("""
            insert into app_users values ('u','applicant','x','Applicant',true), ('a','admin','x','Admin',true),
                ('m','member','x','Member',true), ('p','reviewer','x','Reviewer',true);
            insert into invitations values ('i',decode('ab','hex'),'m','test',now(),now()+interval '1 day','ACTIVATED',now());
            insert into selection_regulations values ('r','Test','','a',now(),true);
            insert into selection_stage_rules values ('r','s',1,'Stage','TASK',2,7,50,'criteria',true,'VOTE','FAILED');
            insert into candidates values ('c','u','i','r','Name',now(),'IN_PROGRESS','s');
            insert into candidate_stage_progress values ('g','c','r','s','p','SUBMITTED');
            """)

    def test_db04_single_vote_per_user_and_session(self):
        self.seed()
        self.db.execute("""
            insert into voting_sessions values ('v','g','a',now(),now()+interval '1 day',50,'OPEN',null,null,null);
            insert into votes values ('1','v','p','SUPPORT','approved',now());
            """)
        self.rejected("insert into votes values ('2','v','p','REJECT','changed',now())", "23505")
        self.assertEqual(self.rows("select id, choice from votes where voting_session_id='v' and voter_user_id='p'"),
                         [("1", "SUPPORT")])

    def test_db05_attempt_and_verdict_are_unique(self):
        self.seed()
        self.db.execute("insert into stage_attempts values ('first','g',1,now(),now()+interval '1 day','task',now())")
        self.rejected("insert into stage_attempts values ('second','g',1,now(),now()+interval '1 day','x',now())", "23505")
        self.db.execute("insert into stage_verdicts values ('v','first','RETRY','revise','p',now())")
        self.rejected("insert into stage_verdicts values ('v2','first','PASSED','done','p',now())", "23505")
        self.assertEqual(self.rows("select a.attempt_number,a.submitted_result,v.verdict from stage_attempts a "
                                   "join stage_verdicts v on a.id=v.attempt_id where a.progress_id='g'"),
                         [(1, "task", "RETRY")])

    def test_db01_delivery_matches_target_tables(self):
        expected = self.tables()
        self.install(SUPPLY)
        supplied = self.tables()
        self.assertSetEqual(supplied, expected)
        self.assertEqual(self.rows("select count(*) from information_schema.columns "
                                   "where table_schema=current_schema()"), [(134,)])
        self.assertEqual(self.rows("select constraint_type, count(*) from information_schema.table_constraints "
                                   "where table_schema=current_schema() and constraint_type in ('FOREIGN KEY', 'PRIMARY KEY') "
                                   "group by constraint_type order by constraint_type"),
                         [("FOREIGN KEY", 9), ("PRIMARY KEY", 18)])


if __name__ == "__main__":
    unittest.main(verbosity=2)
