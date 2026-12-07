-- Runs once, when the Postgres data volume is first created.
-- A separate database for the automated test suite, so tests never touch development data.
CREATE DATABASE mini_aladdin_test;
