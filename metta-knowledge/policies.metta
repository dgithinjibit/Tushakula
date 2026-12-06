;; Tushakula policy rules.
;; Facts are asserted per-ticket by the Python policy orchestrator.
;; Only core match/equality — no fragile builtins.

;; Rule 1: refund allowed if within 14-day window, no dispute, country OK, not high-value
(= (refund-allowed $o)
   (match &self (within-window $o true)
     (match &self (no-dispute $o true)
       (match &self (country-ok $o true)
         (match &self (high-value $o false) approved)))))

;; Rule 2: high-value always escalates to human
(= (must-escalate $o)
   (match &self (high-value $o true) escalate-human))

;; Rule 3: duplicate charge auto-approves regardless of window
(= (refund-allowed $o)
   (match &self (duplicate-charge $o true) approved))

;; Rule 4: active dispute blocks refund
(= (refund-blocked $o)
   (match &self (no-dispute $o false) dispute-active))
