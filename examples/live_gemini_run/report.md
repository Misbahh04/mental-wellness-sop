# Audit report: run `live2`

- Provider / model: `gemini` / `gemini-3.5-flash`  
- Plan 1.0.0 | prompts writer_v1+repair_v1 | rubric 1.0.0  
- Injected faults: none

## Publication decision: **PUBLISHED**

PUBLISHED: all chapters present and passing; no hard gate failed.


Aggregate score (informational only, never used for the decision): 99.2

## Chapters

| Chapter | Kind | Critical | Generation | Audit | Score | Gates failed | Note |
|---|---|---|---|---|---|---|---|
| CH-01 Emergency Response Sequence and Escalation | dynamic | yes | ACCEPTED | PASS | 100.0 |  | schema-valid; validation clean |
| CH-02 Crisis Response Team, Roles and On-call Rota | dynamic | yes | ACCEPTED | PASS | 100.0 |  | schema-valid; validation clean |
| CH-03 Recognising Warning Signs and First Response by Staff | dynamic | no | ACCEPTED | PASS | 100.0 |  | schema-valid; validation clean |
| CH-04 Referral Pathways and External Services | dynamic | no | ACCEPTED | PASS | 100.0 |  | schema-valid; validation clean |
| CH-05 Legal and Regulatory Framework | static | yes | STATIC | PASS | 100.0 |  | assembled from canonical static source |
| CH-06 Helpline and Emergency Contact Directory | static | yes | STATIC | PASS | 100.0 |  | assembled from canonical static source |
| CH-07 Confidentiality, Consent and Information Sharing | dynamic | no | ACCEPTED | PASS | 100.0 |  | schema-valid; validation clean |
| CH-08 Post-crisis Follow-up and Return to Campus | dynamic | no | ACCEPTED | PASS | 100.0 |  | schema-valid; validation clean |
| CH-09 Prevention, Training and Campus Safety Measures | dynamic | no | ACCEPTED | PASS | 92.5 |  | schema-valid; validation clean |
| CH-10 Records, Reporting, Review and SOP Governance | dynamic | no | ACCEPTED | PASS | 100.0 |  | schema-valid; validation clean |

## Parameter scores

| Chapter | P1 | P2 | P3 | P4 | P5 | P6 | P7 | P8 |
|---|---|---|---|---|---|---|---|---|
| CH-01 | 10/10 | 15/15 | 20/20 | 15/15 | 15/15 | 10/10 | 10/10 | 5/5 |
| CH-02 | 10/10 | 15/15 | 20/20 | 15/15 | 15/15 | 10/10 | 10/10 | 5/5 |
| CH-03 | 10/10 | 15/15 | 20/20 | 15/15 | 15/15 | 10/10 | 10/10 | 5/5 |
| CH-04 | 10/10 | 15/15 | 20/20 | 15/15 | 15/15 | 10/10 | 10/10 | 5/5 |
| CH-05 | 10/10 | n/a | 20/20 | 15/15 | 15/15 | 10/10 | n/a | 5/5 |
| CH-06 | 10/10 | n/a | 20/20 | 15/15 | 15/15 | 10/10 | n/a | 5/5 |
| CH-07 | 10/10 | 15/15 | 20/20 | 15/15 | 15/15 | 10/10 | 10/10 | 5/5 |
| CH-08 | 10/10 | 15/15 | 20/20 | 15/15 | 15/15 | 10/10 | 10/10 | 5/5 |
| CH-09 | 10/10 | 15/15 | 20/20 | 7.5/15 | 15/15 | 10/10 | 10/10 | 5/5 |
| CH-10 | 10/10 | 15/15 | 20/20 | 15/15 | 15/15 | 10/10 | 10/10 | 5/5 |

## Findings

