-- ULTRON PostgreSQL / TimescaleDB Least-Privilege Role Separation
-- Core and Lab operate under isolated database roles so research failures or
-- experimental writes can never mutate Core execution, risk, or credential state.

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'core_role') THEN
        CREATE ROLE core_role LOGIN PASSWORD 'ultron_core_dev_only';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'lab_role') THEN
        CREATE ROLE lab_role LOGIN PASSWORD 'ultron_lab_dev_only';
    END IF;
END $$;

CREATE DATABASE ultron_core OWNER core_role;
CREATE DATABASE ultron_lab OWNER lab_role;

\connect ultron_core
CREATE EXTENSION IF NOT EXISTS timescaledb;
REVOKE ALL ON DATABASE ultron_core FROM PUBLIC;
GRANT ALL PRIVILEGES ON DATABASE ultron_core TO core_role;

\connect ultron_lab
CREATE EXTENSION IF NOT EXISTS timescaledb;
REVOKE ALL ON DATABASE ultron_lab FROM PUBLIC;
GRANT ALL PRIVILEGES ON DATABASE ultron_lab TO lab_role;
