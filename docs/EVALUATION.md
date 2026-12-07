# Scam-check accuracy (step 7)

How well the scam check spots fraud messages, measured on labelled examples. Every example is
**synthetic** (written for this project) or taken from public awareness material. No real victim's
message is used.

## Data

| File | Rows | What it is |
|---|---|---|
| `backend/ai/eval/dataset.jsonl` | 132 (97 tune / 35 holdout) | The original set, mostly English. |
| `backend/ai/eval/synthetic_draft.jsonl` | 50 (38 tune / 12 holdout) | **Draft, needs review.** UPI-fraud and genuine messages in Hindi (10), Hinglish (13) and English (27): 32 scams covering every detector, and 18 genuine messages (bank alerts, OTPs from real senders, family chat). Made by `scripts/generate_synthetic.py`. |

The draft rows are **not** in the dataset yet. A person reads them first, fixes or deletes rows, then runs
`python scripts/generate_synthetic.py --approve`, which appends the rows it has not seen before to
`dataset.jsonl`. Every 4th row goes to the **holdout** split. Rules are tuned only against the tune split,
so the holdout numbers show how the rules do on messages nobody tuned them for.

## How to run

```powershell
docker compose exec backend python scripts/evaluate_risk.py                     # rules only, tune + holdout
docker compose exec backend python scripts/evaluate_risk.py --llm               # rules + local LLM (Ollama must be up)
docker compose exec backend python scripts/evaluate_risk.py --dataset backend/ai/eval/synthetic_draft.jsonl --split all
```

Two thresholds (`RISK_MEDIUM_THRESHOLD` = 25, `RISK_HIGH_THRESHOLD` = 50):

- **Warning** (score ≥ 25): the reply says "be careful, this looks like a scam".
- **Scam** (score ≥ 50): the reply says "this is a scam".

## Results: rules only

"Before" means the rules as they were at the end of step 5. "After" means with the Hindi and Hinglish
patterns added in step 7 (`backend/ai/patterns.py`). No weights or thresholds were changed.

### Warning level (score ≥ 25)

| Data | Split | n | Before P / R / F1 | After P / R / F1 | False alarms (before → after) | Missed (before → after) |
|---|---|---|---|---|---|---|
| Original set | tune | 97 | 1.00 / 1.00 / 1.00 | 1.00 / 1.00 / 1.00 | 0 → 0 | 0 → 0 |
| Original set | holdout | 35 | 1.00 / 1.00 / 1.00 | 1.00 / 1.00 / 1.00 | 0 → 0 | 0 → 0 |
| Synthetic draft | all | 50 | 0.96 / 0.75 / 0.84 | **0.97 / 1.00 / 0.98** | 1 → 1 | 8 → 0 |
| Both together | tune | 135 | 0.99 / 0.90 / 0.94 | 0.99 / 1.00 / 0.99 | 1 → 1 | 8 → 0 |
| Both together | holdout | 47 | 1.00 / 1.00 / 1.00 | 1.00 / 1.00 / 1.00 | 0 → 0 | 0 → 0 |

P = precision (of the messages we warned about, how many were scams); R = recall (of the scams, how many
we warned about).

By language, after the change (synthetic draft): Hindi 6/6 scams caught, Hinglish 9/9, English 17/17. One
genuine English message was flagged (see "Known false alarm").

### Scam level (score ≥ 50)

| Data | Split | Before P / R | After P / R |
|---|---|---|---|
| Original set | tune | 1.00 / 0.73 | 1.00 / 0.73 |
| Original set | holdout | 1.00 / 0.55 | 1.00 / 0.55 |
| Synthetic draft | all | 1.00 / 0.44 | 1.00 / 0.56 |

At the scam level the rules never call a genuine message a scam. They also miss about half of the
scams: a single red flag (only urgency, or only a link) is not enough to reach 50 on purpose. Those messages
still get the **warning** reply, which tells the person what looks wrong and what to check.

### What the 8 misses were (all in the tune split)

| Row | Language | Kind | Why the rules missed it | Fix |
|---|---|---|---|---|
| 1002 | Hindi | collect request | "रिक्वेस्ट को अप्रूव करें और UPI PIN डालें" had no Hindi pattern | Hindi collect-request patterns |
| 1009 | Hindi | bank impersonation | "CVV बताइए": the polite form was not matched | credential request: बताइए / दीजिए / भेजिए |
| 1013 | Hindi | lottery + fee | "लॉटरी में चुना गया … ₹3,000 GST जमा करें" | lottery "चुना / निकला"; Hindi advance fee |
| 1017 | Hinglish | wrong transfer | "galti se … chale gaye … wapas bhej do" | "chale gaye / aa gaye" |
| 1019 | Hindi | guaranteed returns | "पक्का पाइए … 100% गारंटी … कोई जोखिम नहीं" | three Hindi patterns |
| 1025 | Hinglish | FOMO | "Sirf aaj ke liye … last 10 seats … warna mauka gaya" | Hinglish FOMO and urgency |
| 1026 | Hindi | fear | "2 घंटे में …" was not seen as urgency | Hindi deadlines ("2 घंटे में") |
| 1031 | English | digital arrest | "Transfer Rs 20,000 to the safe account" | "transfer … safe / secure / RBI account" |

All 12 synthetic holdout rows were already caught before the change, and they still are.

### Known false alarm

Row 1050, a genuine UIDAI message ("Download e-Aadhaar from the official UIDAI website uidai.gov.in"),
scores 35 (warning) because "download … Aadhaar … website" matches the phishing pattern. We left this
alone on purpose: excluding one government domain would teach the rules to trust any message that
names `uidai.gov.in`, and scammers copy official names. The warning reply tells the person to type the
official address themselves instead of tapping a link, which is safe advice even for this message.

## Results: rules + local LLM

The LLM's opinion is added to the rule score. It can only **raise** the score, never lower what the rules
found (score fusion, docs/PROJECT_PLAN.md §8). This needs Ollama with the local model, so it was not run
in the cloud build. On the laptop:

```powershell
docker compose exec backend python scripts/evaluate_risk.py --llm
docker compose exec backend python scripts/evaluate_risk.py --llm --dataset backend/ai/eval/synthetic_draft.jsonl --split all
```

Because of the fusion rule, adding the LLM cannot lower recall at either level. It can raise the
scam-level recall (single-flag messages), and it can add false alarms, so check precision in that run.
Write the numbers here:

| Data | Split | Warning P / R | Scam P / R |
|---|---|---|---|
| Original set | holdout | _run on laptop_ | _run on laptop_ |
| Synthetic draft | all | _run on laptop_ | _run on laptop_ |

## Limits of this evaluation

- 182 examples is small. One message changes a holdout percentage by 2 to 3 points.
- The synthetic rows were written by the same team that wrote the rules. Real scam messages are messier:
  spelling mistakes, mixed scripts, and new tricks every month. The real test is messages from users,
  added through the feedback loop.
- Only Hindi, Hinglish and English were tested. The other 9 languages of the replies have no
  language-specific patterns. Their messages are judged only by the patterns that work in any language
  (links, UPI IDs, amounts, OTP requests in English words).
- The holdout split was not looked at while adding patterns, but it has only 12 synthetic rows.
