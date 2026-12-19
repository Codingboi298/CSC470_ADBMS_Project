-- Part 5.1: billing columns of customers, kept only at Lahore
CREATE TABLE customers_billing_pii (
    customer_id       INTEGER        PRIMARY KEY REFERENCES customers_ops (customer_id),
    tax_ntn           VARCHAR(25)    NOT NULL UNIQUE,
    credit_limit_pkr  NUMERIC(14,2)  NOT NULL,
    contact_email     VARCHAR(120)   NOT NULL,
    created_at        TIMESTAMPTZ(3) NOT NULL
);
