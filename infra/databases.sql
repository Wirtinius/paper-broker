-- One server, three databases. Each service sees only its own: they talk through the queue.
CREATE ROLE wallet    LOGIN CREATEDB PASSWORD 'wallet';
CREATE ROLE orders    LOGIN CREATEDB PASSWORD 'orders';
CREATE ROLE portfolio LOGIN CREATEDB PASSWORD 'portfolio';

CREATE DATABASE wallet    OWNER wallet;
CREATE DATABASE orders    OWNER orders;
CREATE DATABASE portfolio OWNER portfolio;

REVOKE CONNECT ON DATABASE wallet, orders, portfolio FROM PUBLIC;
