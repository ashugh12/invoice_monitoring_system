-- ERP master data. Owned by mock-erp; every other service reaches it over HTTP.

CREATE TABLE erp.vendors (
    vendor_id      VARCHAR(16)  PRIMARY KEY,
    vendor_name    VARCHAR(255) NOT NULL,
    country_code   CHAR(2)      NOT NULL,
    currency       CHAR(3)      NOT NULL,
    tax_id         VARCHAR(32),
    payment_terms  VARCHAR(32)  NOT NULL DEFAULT 'NET30',
    is_active      BOOLEAN      NOT NULL DEFAULT TRUE
);

CREATE TABLE erp.sku_master (
    sku_code        VARCHAR(64)   PRIMARY KEY,
    description     TEXT          NOT NULL,
    unit_of_measure VARCHAR(16)   NOT NULL,
    standard_price  NUMERIC(14,4) NOT NULL,
    category        VARCHAR(64)   NOT NULL
);

CREATE TABLE erp.purchase_orders (
    po_number     VARCHAR(64)   PRIMARY KEY,
    vendor_id     VARCHAR(16)   NOT NULL REFERENCES erp.vendors(vendor_id),
    po_date       DATE          NOT NULL,
    currency      CHAR(3)       NOT NULL,
    total_amount  NUMERIC(14,2) NOT NULL,
    status        VARCHAR(16)   NOT NULL DEFAULT 'OPEN'
);

CREATE TABLE erp.po_line_items (
    po_number    VARCHAR(64)   NOT NULL REFERENCES erp.purchase_orders(po_number),
    line_number  INTEGER       NOT NULL,
    item_code    VARCHAR(64)   NOT NULL REFERENCES erp.sku_master(sku_code),
    description  TEXT          NOT NULL,
    quantity     NUMERIC(12,3) NOT NULL,
    unit_price   NUMERIC(14,4) NOT NULL,
    line_total   NUMERIC(14,2) NOT NULL,
    PRIMARY KEY (po_number, line_number)
);

CREATE INDEX idx_po_vendor ON erp.purchase_orders(vendor_id);
