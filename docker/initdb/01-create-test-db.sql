-- Runs once, on the first start of an empty volume.
-- The test suite migrates and wipes this database; never point it at `raven`.
CREATE DATABASE raven_test;
