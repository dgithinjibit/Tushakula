;; Tushakula policy — facts in the Hyperon atomspace.
;; Chain: detected_intent -> intent_policy -> action
;; Refund: refund_window -> refund_policy -> action

(intent_policy human_request escalate)
(intent_policy accessibility escalate)
(intent_policy legal_threat escalate)
(intent_policy account_deletion escalate)
(intent_policy greeting continue)
(intent_policy thanks resolve)

(refund_policy within resolve)
(refund_policy outside escalate)
(refund_policy unknown continue)