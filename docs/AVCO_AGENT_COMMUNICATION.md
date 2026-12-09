# AVCO natural-language Agent collaboration

## Objective

AVCO Agents collaborate as professional colleagues. The application may keep
structured objects for persistence, validation, tool permissions and UI events,
but the content sent to reasoning models must read like a clear natural-language
brief. JSON is retained only where a machine boundary requires it, including
planner result schemas and workspace tool calls.

## Reasoning sequence

1. **Understand the request.** The Project Manager receives the original user
   request and neutral instructions only. It identifies the desired outcome,
   requested deliverables, explicit constraints, assumptions, defaults,
   dependencies and observable success criteria. No Agent or Skill catalog is
   included in this first pass.
2. **Validate grounding.** Explicit deliverables and constraints must carry
   quotations that occur in the original request. Unsupported items trigger one
   corrective analysis pass. If the second result is still ungrounded, AVCO
   returns `ANALYSIS_INVALID` and does not begin execution.
3. **Match capabilities.** A separate model call receives the validated request
   interpretation and the complete live Agent/Skill manifest. It selects the
   smallest useful set of real Agent/Skill combinations. Skill names describe
   available capabilities; they are not user requirements.
4. **Plan the work.** The Project Manager receives the verified request contract
   plus the validated candidate capabilities. It creates an ordered plan with
   a responsible Agent, assignment, required inputs, expected output, tools and
   next recipient for each work item.
5. **Execute and hand off.** Each Agent receives a natural-language work brief
   containing the original goal, its specific task, prior Agent results,
   assumptions, relevant evidence and available tools. It writes a useful
   deliverable and a dedicated handoff section describing completed work,
   decisions, evidence, unresolved issues and the next action.
6. **Review and synthesize.** The Quality Auditor examines the actual work and
   evidence. The Project Manager then reads the handoffs and outputs and writes
   a final report in natural language.

## Message contract

A useful Agent assignment answers:

- What is the user's actual goal?
- Why is this Agent receiving this task?
- What exactly must this Agent do, and what is outside its scope?
- Which original requirements and previous deliverables must it preserve?
- What concrete output must it produce?
- Which tools are actually available and authorized?
- What must be handed to the next Agent?

Every handoff should explain:

- What was completed.
- Which decisions were made and why.
- Which evidence, files or checks actually exist.
- Which assumptions and unresolved problems remain.
- What the receiving Agent should do next.

## Guardrails

- Never choose a workflow based on fixed topic keywords or a hardcoded industry
  template.
- Never let an Agent or Skill name change the user's original intent.
- Never invent Agent/Skill IDs or assign a Skill to an Agent that does not own it.
- Do not turn assumptions, internal estimates or optional preferences into user
  acceptance criteria.
- Keep factual claims, assumptions, proposals and items needing evidence distinct.
- Never claim a file write, research action, build or test succeeded without
  the corresponding tool result.
- Natural language is the collaboration format; structured output is used only
  where the application needs a strict machine-readable contract.


## Request understanding and grounding

Request understanding separates the main deliverable, individual functional
requirements, explicit constraints, assumptions and professional defaults.
Compound feature lists must be decomposed into one functional requirement per
feature, each linked to a short contiguous quote from the user's original text.
For example, a list of income/expense tracking, budgets, statistics, charts,
accounts and reports is represented as six separate functions, not six
constraints or one generic deliverable.

The backend verifies every source quote against the original request. Invalid
model-generated rows are retried once; if some remain unsupported, only those
rows are quarantined and exposed as warnings. Verified rows remain in the
authoritative contract, and the original request is still supplied to later
reasoning stages. A partially grounded analysis can proceed only when its
objective exists and at least one deliverable, function or constraint is
verified. If no meaningful requirement can be grounded, AVCO stops rather than
executing an unrelated interpretation.

The API exposes the grounding status, verified counts, rejected rows and a
bounded model-response preview for diagnosis. Quality review treats verified
functional requirements as explicit scope, separately from assumptions and
defaults.

## Capability-matching reliability

The capability-matching prompt includes the complete live catalog, but the
model selects Skill IDs only. It does not emit Agent IDs. The backend resolves
the real owners of each selected Skill from the authoritative catalog and
checks that the ownership relationship exists.

A second, independent model call reviews every proposed Skill against the
original request and verified deliverables. It must either connect the Skill to
a concrete deliverable or reject it. Tangential capabilities are removed, and
missing specialist capabilities are reported as gaps. The system therefore
separates three checks: whether a Skill exists, which Agents own it, and whether
it materially contributes to the user's requested outcome.

The old `required_capabilities` candidate-list schema is rejected because it
allowed a valid ownership relationship to be mistaken for a relevant assignment.
If the first response is malformed or contains an unknown Skill, AVCO makes one
corrective model call. If selection or the independent relevance review still
produces no verified specialist assignment, AVCO assigns the generalist Project
Manager with its `task_decomposition` Skill rather than pretending that a
specialist was selected. The API exposes selection retries, ownership errors,
relevance-review decisions and fallback diagnostics.

This is a model-driven capability analysis with catalog validation, not a
topic router: no user-domain keyword rules, fixed team templates or
subject-specific Agent assignments are used.
