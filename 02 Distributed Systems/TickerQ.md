# TickerQ

Reviewed: 2026-11-24. Scope: current 5.x documentation; older package lines have different APIs and licence terms.

## What it does

TickerQ schedules background work in .NET: immediate jobs, delayed execution and recurring schedules. It also provides workflow capabilities. Source generation is an implementation choice, not proof that an application will be faster: measure database contention, queue latency and throughput on your workload.

The old saved recommendation said that TickerQ did not support job orchestration. That statement is outdated for the documented 5.x line: it supports sequential chains, parallel branches, joins and retries of failed paths. Check the installed version before copying examples.

## Should I pay if Hangfire already solves the problem?

Usually there is no reason to replace a working Hangfire installation without a concrete benefit. “Enterprise” does not automatically mean that a different scheduler is required.

| Situation | Decision to evaluate |
|---|---|
| Existing Hangfire jobs meet reliability and operations requirements | Keep Hangfire |
| A new project has a workflow that maps well to TickerQ | Prototype that workflow and compare operational effort |
| A team spends substantial time maintaining custom dependency handling | Compare built-in workflow features with the cost of maintaining that code |
| The main issue is lost integration events or duplicate payments | Apply [[Transactional Outbox]] and [[Idempotency]]; changing schedulers alone does not fix it |
| A process waits days for human approval | Evaluate durable workflow semantics and recovery requirements explicitly |

The economic question is whether the measured savings exceed licence, migration, training and operational costs. A successful prototype should include worker crashes and retries, not just a happy-path demo.

## Licence considerations

The current 5.x line is source-available under a commercial agreement. Community eligibility includes qualifying companies below USD 5 million consolidated gross revenue; client and control-group rules matter. Older MIT/Apache artifacts retain their original terms. Check the exact package and agreement before adoption; a public repository does not imply unrestricted use. No price is assumed in this note.

Sources: [licensing guide](https://tickerq.net/docs/5.x/getting-started/licensing), [agreement](https://github.com/Arcenox-co/TickerQ/blob/main/LICENSE.md).

## Hangfire comparison

| Capability | Meaning | Hangfire reference point |
|---|---|---|
| Scheduling | Execute now, later or periodically | Core supports these job types |
| Continuation | Start B after A | Core job continuations |
| Batch and join | Start a group, then continue after the group | Batches and batch continuations are Pro features |
| Rate limiting | Restrict execution frequency | Hangfire.Throttling belongs to Ace; validate supported storage |
| Concurrency control | Restrict simultaneous work | Storage and failure behaviour matter; a lock is not an exactly-once guarantee |
| Workflow recovery | Resume a multistep process after failure | Define the required recovery boundary before comparing products |
| Monitoring | Inspect job state and failures | A dashboard helps operations; end-to-end observability needs more context |

Sources: [Hangfire overview](https://www.hangfire.io/overview), [batches](https://docs.hangfire.io/en/latest/background-methods/using-batches.html), [throttling limitations](https://docs.hangfire.io/en/latest/background-processing/throttling.html).

## Concepts behind the feature checklist

| Concept | Question it answers |
|---|---|
| [[Transactional Outbox]] | How do I save business data and the intent to publish together? |
| [[Idempotency]] | What if the operation is repeated? |
| [[At-Least-Once Delivery]] | Why can delivery happen more than once? |
| [[Distributed Locks]] | How do multiple workers coordinate access? |
| [[Saga Pattern]] | How do I recover a business process across services? |
| [[Durable Execution]] | How does process progress survive a restart? |
| [[Job Orchestration]] | Which step runs next, and under which conditions? |
| [[Observability]] | How do I understand a failure across the whole process? |

## Evaluation exercise

- [ ] Implement import → parallel document processing → summary notification.
- [ ] Stop a worker after an external side effect but before success is recorded.
- [ ] Verify duplicate handling and which steps rerun.
- [ ] Measure queue wait, processing time, storage load and recovery effort.
- [ ] Compare the same scenario with the existing Hangfire setup.

Official references: [overview](https://tickerq.net/docs/5.x/what-is-tickerq), [job chains](https://tickerq.net/docs/5.x/guides/job-chaining).
