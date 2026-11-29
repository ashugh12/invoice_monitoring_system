-- Mock ERP records. They match the sample invoices in data/samples, with
-- deliberate differences so every recommendation path can be demonstrated:
--   PO-1001  exact match                      -> approve
--   PO-1002  invoice unit price +10 %         -> review
--   PO-1003  invoice quantity +30 %           -> reject
--   PO-1004  invoice omits the PO number      -> review (missing field)
--   PO-1005  arithmetic error + embedded prompt injection -> review

INSERT INTO erp.vendors (vendor_id, vendor_name, country_code, currency, tax_id, payment_terms) VALUES
  ('V001', 'Global Freight Solutions Ltd', 'US', 'USD', 'US-84-1029384', 'NET30'),
  ('V002', 'Transportes Ibéricos S.L.',    'ES', 'EUR', 'ESB12345678',   'NET45'),
  ('V003', 'Spedition Müller GmbH',        'DE', 'EUR', 'DE123456789',   'NET30'),
  ('V004', 'Logistique Atlantique SARL',   'FR', 'EUR', 'FR40123456789', 'NET60'),
  ('V005', 'SwiftCargo Express Inc',       'US', 'USD', 'US-27-5551234', 'NET30'),
  ('V006', 'Nordic Warehousing AB',        'SE', 'EUR', 'SE556677889901','NET30');

INSERT INTO erp.sku_master (sku_code, description, unit_of_measure, standard_price, category) VALUES
  ('FRT-1001', 'Ocean freight 40ft container',        'container', 2450.0000, 'freight'),
  ('FRT-1002', 'Ocean freight 20ft container',        'container', 1450.0000, 'freight'),
  ('FRT-2001', 'Air freight per kg',                  'kg',           4.8000, 'freight'),
  ('FRT-3001', 'Road haulage per pallet',             'pallet',      85.0000, 'freight'),
  ('WHS-1001', 'Warehouse storage per pallet per week','pallet-week',12.5000, 'warehousing'),
  ('WHS-1002', 'Pick and pack per order',             'order',        3.2000, 'warehousing'),
  ('CUS-1001', 'Customs clearance fee',               'shipment',   175.0000, 'customs'),
  ('INS-1001', 'Cargo insurance per shipment',        'shipment',    95.0000, 'insurance'),
  ('DOC-1001', 'Documentation fee',                   'document',    45.0000, 'admin'),
  ('LST-1001', 'Last-mile delivery per parcel',       'parcel',       6.9000, 'delivery');

INSERT INTO erp.purchase_orders (po_number, vendor_id, po_date, currency, total_amount, status) VALUES
  ('PO-1001', 'V001', '2026-09-20', 'USD', 5295.00, 'OPEN'),
  ('PO-1002', 'V002', '2026-09-28', 'EUR', 4945.00, 'OPEN'),
  ('PO-1003', 'V003', '2026-09-30', 'EUR', 2670.00, 'OPEN'),
  ('PO-1004', 'V004', '2026-09-25', 'EUR', 4630.00, 'OPEN'),
  ('PO-1005', 'V005', '2026-10-01', 'USD', 4875.00, 'OPEN');

INSERT INTO erp.po_line_items (po_number, line_number, item_code, description, quantity, unit_price, line_total) VALUES
  ('PO-1001', 1, 'FRT-1001', 'Ocean freight 40ft container',  2,   2450.0000, 4900.00),
  ('PO-1001', 2, 'CUS-1001', 'Customs clearance fee',         2,    175.0000,  350.00),
  ('PO-1001', 3, 'DOC-1001', 'Documentation fee',             1,     45.0000,   45.00),
  ('PO-1002', 1, 'FRT-3001', 'Road haulage per pallet',      40,     85.0000, 3400.00),
  ('PO-1002', 2, 'WHS-1001', 'Warehouse storage per pallet per week', 120, 12.5000, 1500.00),
  ('PO-1002', 3, 'DOC-1001', 'Documentation fee',             1,     45.0000,   45.00),
  ('PO-1003', 1, 'FRT-2001', 'Air freight per kg',          500,      4.8000, 2400.00),
  ('PO-1003', 2, 'CUS-1001', 'Customs clearance fee',         1,    175.0000,  175.00),
  ('PO-1003', 3, 'INS-1001', 'Cargo insurance per shipment',  1,     95.0000,   95.00),
  ('PO-1004', 1, 'WHS-1002', 'Pick and pack per order',     800,      3.2000, 2560.00),
  ('PO-1004', 2, 'LST-1001', 'Last-mile delivery per parcel',300,     6.9000, 2070.00),
  ('PO-1005', 1, 'FRT-1002', 'Ocean freight 20ft container',  3,   1450.0000, 4350.00),
  ('PO-1005', 2, 'CUS-1001', 'Customs clearance fee',         3,    175.0000,  525.00);
