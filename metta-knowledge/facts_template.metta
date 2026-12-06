;; Per-ticket fact schema. Python asserts one row per ticket.
;; Replace <ORDER_ID> with the actual id (snake_case, [a-z0-9_]+).

;; (within-window <ORDER_ID> true)
;; (no-dispute <ORDER_ID> true)
;; (country-ok <ORDER_ID> true)
;; (high-value <ORDER_ID> false)
;; (duplicate-charge <ORDER_ID> false)
