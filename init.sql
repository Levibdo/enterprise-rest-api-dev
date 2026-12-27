\getenv app_password API_DB_PASSWORD
CREATE ROLE commerce_app LOGIN PASSWORD :'app_password';
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO commerce_app;
