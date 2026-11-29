# Evidence gate calibration (answer.py MIN_DENSE)

Best dense cosine (bge-small) among the top 5 chunks for in-scope golden questions vs out-of-scope questions.

| Set | n | min | p5 | median | max |
|---|---|---|---|---|---|
| in-scope (golden/dev) | 35 | 0.796 | 0.803 | 0.850 | 0.899 |
| out-of-scope | 10 | 0.487 | 0.488 | 0.521 | 0.578 |

Any threshold between 0.578 (highest out-of-scope) and 0.796 (lowest in-scope) separates the two sets; answer.py uses MIN_DENSE (see the value in src/answer.py). Below it, the system refuses without calling the LLM (0 LLM tokens).
