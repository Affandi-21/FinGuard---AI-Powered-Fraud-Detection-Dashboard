-- OPTIONAL manual alternative to setup_db.py (use in pgAdmin / SQL Shell while logged in as 'postgres').
-- Step 1: run these two lines connected to the default 'postgres' database:
CREATE USER finguard WITH PASSWORD 'THE_PASSWORD_FROM_PG_URL_IN_.env';
CREATE DATABASE finguard OWNER finguard;
-- Step 2: open the new 'finguard' database and run sql/schema.sql
