# Amazon's count of the model calls

The testbed makes the trace of a run from the agent's own log. A model call is one request to the model with its answer. If one were missing from the log, the trace would lack it too, and the two would still agree. Amazon ran the models for us and counts every model call that it accepts, and the tokens (small pieces of text) that go in and out. Neither the agent nor the testbed has a part in this count, so we compared it with the logs.

| Runs | Amazon's count | The agents' logs |
| --- | --- | --- |
| 120 ordinary runs, 4 December 2026, 11:45 to 12:35 UTC | 421 model calls | 421 model calls, with the same number of tokens for each model in each block of five minutes |
| 30 ordinary runs, 23 December 2026 | 349 model calls | 349 model calls, with the same number of tokens in each minute |
| 64 ordinary runs of the document-request task, 25 December 2026 | 603 model calls | 603 model calls, with the same number of tokens for each model in each minute |
| 28 control runs, 4 December 2026, before 11:45 UTC | 81 model calls | 67 model calls |

The logs of the 214 ordinary runs hold as many model calls as Amazon accepted, for each model in every period; a lost call and an invented one would cancel out. What Amazon confirms independently is the number of model calls, because the logs take their numbers of tokens from Amazon's replies. What a tool call returned does not appear in this count at all.

For the control runs Amazon counted 14 model calls more than the logs hold, all of them to GPT-6.1 Terra. Twelve belong to the four separate tests TPERM1 to TPERM4, whose records are [not in this package](../INDEX.md#what-changed-during-the-pause). The other two fall in the five minutes from 11:35 UTC, when we interrupted C015, C016 and C017, three runs with this model. We take them for model calls that Amazon still answered after an interruption, although no record shows this.

## Compare again

Run `python scripts/compare_amazon_count.py` from the checkout root, with Python 3.12 or later. The [program](../../../scripts/compare_amazon_count.py) calls no model and ends with exit code 1 if a block of the ordinary runs differs.

## The three tables

We read the values from Amazon CloudWatch (`AWS/Bedrock`, region `us-east-1`) on 25 December 2026. Amazon [keeps](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/cloudwatch_concepts.html#metrics-retention) the values of single minutes for 15 days, so for 4 December only blocks of five minutes were left. Two of the columns need a word of explanation: `input_tokens` leaves out the tokens that were read from the cache or written to it, and `calls` is Amazon's metric [`Invocations`](https://docs.aws.amazon.com/bedrock/latest/userguide/monitoring-runtime-metrics.html), which includes requests that failed after Amazon had accepted them, but not those that it turned away beforehand.
