# Model and reasoning recommendations

Use `agent-team recommendations modeldial` to inspect the current review.
`--cli` filters to an Agent, `--scene` filters to a task scenario, and
`--family deepseek` or `--family gemini` filters the family coverage audit.
Workbench uses the same review in the direction's Executor defaults. Choosing a result
fills the selected role, scene and tier with the launch IDs advertised by the
Owner's node. Saving uses the existing settings revision. The execution node
checks model and effort at launch.

## Evidence and coverage

The ModelDial overview archives every published configuration alongside its
source connection, available quality and consumption fields, and eligibility.
The recommendation uses the public C2 and C3 autonomous delivery score and
their paired execution time and API reference cost. It requires a matching
configuration, result ID, scoring policy, and accounting scope. The Coding
leaderboard's five-axis score measures a broader set of tasks and appears in
the raw publication. [ModelDial overview](https://modeldial.com/data/overview.json)
· [Evaluation methodology](https://modeldial.com/en/method)

Live CLI catalogs verify model identity and exact reasoning levels in the
review process's credential and environment context. The supported namespace
aliases cover Gemini, DeepSeek, and Claude. Claude's local aliases require an
exact provider-resolved model. AGY effort presets require an advertised ID and
matching effort label. A version suffix, a free variant, and a model name ending
in `-high` keep their identities. A public `xhigh` display label on a `default`
execution is shown alongside the recorded `default`. Only the latter can match
the measurement. The audit shows product-level rows and incomplete observations
alongside the published inventory. Live model discovery uses read-only commands.

A cohort uses the published board, case contract, evaluation profile,
scoring policy, source connection, and cost coverage. The family audit and
external family options also group by reference pricing snapshot. Each point
retains its published evaluation cycle. Results from different release waves
can share a cohort when the applicable measurement conditions match. The runs
are unpaired. Observations with the same model and effort remain traceable by
source. When two usable observations match a local pair, select exact native
evidence if unique and report a tie in evidence as ambiguous otherwise. A pair
with multiple eligible launch IDs also requires an explicit choice. Prices with complete coverage are
reference API costs, while the separately grouped estimated figures may use
a weaker cost basis. Partial costs and estimated durations are excluded from
the frontier. Benchmark time describes the reported runs. Subscription usage,
run variance, and local task quality remain unknown.
The audit preserves the publication's execution notes, including persistent
threads, verified baseline replay, and an unfinalized C3 run. These notes
qualify the observed scores without changing the published values.

Cohorts are evaluated independently. If an Agent only has evidence from a
different connection, it displays the results for explicit selection. A
single measured model or combination is labeled. Automatic Codex scene
selection requires multiple exact choices from a comparable, complete
`codex-local` cohort. The worker ceiling still applies and can restrict the
worker to the already measured lead pair. OpenCode and Pi can contribute
advisory family coverage when their live catalog gives an explicit effort
mapping. The Executor settings offer drafts only for supported launch profiles.
DeepSeek Harness and Gemini CLI are labeled when a verifiable prelaunch effort
catalog is unavailable.

## Calculation

Filter to the target catalog and quality floor. A point dominates another
when quality is at least as high, reference cost and time are both no higher,
and at least one of the three differences is strict. All equal and
non-dominated points remain in the CLI review. The direction settings show
each eligible DeepSeek or Gemini frontier point and the first choice for other
cohorts. Below-floor family measurements remain visible for review.

```text
U = Q − a × log₂(C / 1 USD) − b × log₂(T / 10 minutes)
```

Choose the lowest-cost point within one utility point of the highest
utility, with ties broken by lower duration, higher utility, model and effort.
The margin is a policy preference. ModelDial publishes no confidence interval
for these two cases.

| Scenario | ModelDial quality floor /100 | Lead a/b | Worker a/b |
| --- | ---: | --- | --- |
| Daily development | 75 | 2/1 | 5/2 |
| Complex problem solving | 85 | 1/1 | 5/2 |
| Small, verifiable background tasks | 60 | 12/1 | 18/1.5 |

Desktop automation remains a ModelDial scene with insufficient evidence. Its
published autonomous cases cover container engineering, its coding frontend
score covers frontend implementation, and its Harness Rankings vary tools
around one reference model. A desktop recommendation needs comparable GUI
task results by model and reasoning effort, including quality, elapsed time,
and cost. This scene offers manual profiles while that evidence is unavailable.
Historical recommendation IDs remain resolvable from recent saved generations.
[ModelDial methodology](https://modeldial.com/en/method)
· [Harness Rankings](https://modeldial.com/en/leaderboard/harness)

## Refresh and attribution

The optional user timer checks every five minutes and refreshes ModelDial
after 24 hours, with a five-minute retry after failure. Refresh records
publication hashes, retains the latest 12 ModelDial raw snapshots under
`$XDG_STATE_HOME/agent-team/modeldial`, and publishes advisory coverage.
Source or catalog failure is visible in the review. Existing direction
settings and active sessions keep their saved configuration.

The source is ModelDial Public Radar. The review records batch and publication
time. Derived comparisons and scores used for routing have been modified,
and ModelDial has not endorsed them. [ModelDial Radar](https://modeldial.com/radar)
· [Data license](https://modeldial.com/data-license)
· [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)
