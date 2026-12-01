# E8 dev re-check: how stable is the dev score? (M4)

v0 and the selected prompt (v3) re-scored once more on the same 20 dev questions with identical settings (temperature 0, seed 42, same judge). Differences between the two runs of the same prompt show the noise in the score the loop used for selection.

| Prompt | Run | Dev score | Correct | Faithful + cited | Cited |
|---|---|---|---|---|---|
| v0 | loop | 0.438 | 13/20 | 9/20 | 15/20 |
| v0 | re-check | 0.463 | 14/20 | 9/20 | 15/20 |
| v3 | loop | 0.6584 | 15/20 | 16/20 | 18/20 |
| v3 | re-check | 0.7084 | 16/20 | 17/20 | 18/20 |
