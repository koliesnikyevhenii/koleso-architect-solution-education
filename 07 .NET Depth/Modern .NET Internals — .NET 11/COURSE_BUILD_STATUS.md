# COURSE_BUILD_STATUS.md

- Build date: 2026-12-13
- Course: Modern .NET Internals — .NET 11
- Location in this repository: `07 .NET Depth/Modern .NET Internals — .NET 11`
- Dataview: not detected among installed community plugins; dashboard uses Markdown checklists.
- Existing course-related notes identified: `How .Net Actually Works.md` (short stub), `dotnet-performance-tips-1m-users.md`, `Race condition.md`, `HttpClient Best Practices ? Minimal API.md`; Kubernetes/Redis/Terraform notes are unrelated to this course. No existing `Modern .NET Internals` folder found.
- Existing notes are linked by WikiLinks in the course/dashboard where useful; none are copied into the package.
- **.NET 11 release status (checked 2026-12-18 via web search: Microsoft .NET blog announcement, InfoQ, ComponentSource): .NET 11 is GA since 2026-11-10 (.NET Conf 2026), STS release (2 years of support); .NET 10 remains the LTS; C# 15 is the default language version; .NET 8 and 9 reached end of support the same day.** Note: learn.microsoft.com "What's new in .NET 11" was still the RC1 snapshot at check time.
- Runtime Async status re-checked 2026-12-18 against learn.microsoft.com "Runtime async" (updated 2026-12-10): **still preview in .NET 11 GA**; runtime/BCL are built with it, user code opts in; supports Native AOT and R2R: opt-in documented as `<Features>runtime-async=on</Features>` for `net11.0`; `<UseRuntimeAsync>false</UseRuntimeAsync>` opt-out; old environment variables removed. Recheck release notes on every new preview/RC/GA.

## Content status

- **2026-12-18 rewrite:** all 129 template topic notes and chapter guides 01–05, 07, 08 rewritten with real content (~175k words; ⚠️ marks where unverified); labs and reference sections (Glossary, Whats New, Resources, Interview Questions) rewritten in the same pass. Total ≈163 h. Course lives in `07 .NET Depth/`. Code samples were not compiled — compile while studying.

### Original build notes (2026-12-13)

- Substantive: dashboard, eight weekly chapter guides, interview bank, resources, labs index, .NET 11 update note, glossary; Async chapter includes worked compiler-lowering model, runnable callback state-machine example, comparison table and Runtime Async source check.
- Scaffolds: each listed lesson has an individual note, metadata, learning checklist, practical task, senior questions, .NET Framework/current .NET comparison prompts, diagram and official-source entry. Lesson-specific IL/assembly evidence, version history and measurements still need to be completed while studying; they are deliberately not invented.
- Labs: 15 individual instructions, C# code and commands. Commands/tool behavior depend on installed SDK/diagnostic tools and may need adjustment for the exact .NET 11 SDK build (written against previews; .NET 11 is GA since 2026-11-10 — re-run labs on the GA SDK).
- Verified 2026-12-18: .NET 11 GA (2026-11-10). Not verified: which preview-era details changed at GA (feature flags, defaults, API names), every topic's precise change across .NET 6–11, every tooling command on the reader's machine, and benchmark results. No benchmarks are claimed.
