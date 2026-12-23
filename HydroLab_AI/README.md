# HydroLab AI — Assignment 02
**Intelligent Hydraulic Laboratory Equipment Reservation and Experiment Management System**
Yangzhou University | Y999G013 | Hrithik Majumader | MH26085

## What this is
A standalone local teaching prototype with eight fictional hydraulic instruments, five interconnected modules, SQLite persistence, optional DeepSeek and GLM-4.7-Flash tool-calling and an offline workflow agent. It builds on the business requirements of the previously uploaded general lab system but is a new domain-oriented implementation. No university assets, real lab schedules or real users are represented.

**Final evidence:** the student submitted nine original screenshots, including all five UI modules, a real GLM reservation-list tool call, 44 passing automated tests and 10 passing HTTP checks. Reconstructed final source (original plus both GLM patches) independently passed 44 tests and 10 checks. DeepSeek is implemented and mock-tested; the student’s live probe returned HTTP 402 insufficient balance. GLM passed a direct test, experienced HTTP 429 on some calls, and returned a real tool result on a subsequent request. No successful live GLM booking completion is claimed. The student's raw database and raw terminal log files were not in the supplied screenshot ZIP.

## First run (Windows or WSL)
1. Extract the ZIP. Locate the HydroLab_AI directory with server.py.
2. In Windows PowerShell, e.g.:

```powershell
cd "$HOME\Downloads\HydroLab_AI"
python --version
python server.py
```

Or in your **Ubuntu WSL** terminal:

```bash
conda activate s2s-dft
mkdir -p ~/projects
cp -r "/mnt/c/Users/Hrithik/Downloads/HydroLab_AI" ~/projects/
cd ~/projects/HydroLab_AI
python --version
python server.py
```

Adjust the source path if extraction created another parent directory. Do not copy over your own edited work. Requires Python 3.10+ and a modern browser. No pip install or API key needed for the offline mode. If port 8000 is taken, run `python server.py --port 8081` instead.

3. Open Chrome/Edge at **http://127.0.0.1:8000/** (or chosen port). Keep the server terminal open.
4. To open VS Code, run `code .` in a second WSL terminal from the project directory.
5. The first run creates `data/hydrolab.db` automatically. Closing and re-launching the server retains records. To use a separate clean demo database without deleting existing data: `python server.py --port 8000 --db data/another_demo.db`. Stop the earlier process first with Ctrl+C.

## Demonstration — 5 modules / full workflow
Use fictitious user names, not real personal data.

1. **Equipment**: inspect eight assets. Search "flume" and try adding a demo device.
2. **Reservations**: set demo user to Researcher B. Choose HL-01, tomorrow, 10:00–12:00, purpose "Hydraulic jump observation". Click Reserve.
3. **Lab assistant**: change demo user to Researcher A. Select Offline workflow. Ask "Book flume A tomorrow 10:00–12:00". Tool activity shows search, conflict check, proposal. Verify the alternative HL-02 at the original time. Select Confirm option 1. The pending proposal itself writes no reservation. The confirmation tool re-checks and commits it.
4. **Reservations / Experiment records**: under Researcher A, check in reservation 2; then Return. Select Abnormal, enter "Simulated flume leakage noticed during return". Save. Experiment record appears and a major maintenance request is generated.
5. **Maintenance**: observe major repair on HL-02. It is unavailable for new bookings until all major repairs are resolved. Existing bookings affected by faults are retained, not silently moved. Start or resolve the simulated repair.
6. Stop the server (Ctrl+C), restart with the same database, refresh the browser, and see the records still present.

The interface allows check-in and return outside scheduled times intentionally for classroom demonstration; it does not operate real equipment. Reservation dates are checked against the server's local clock. The test scripts use a fixed date solely for reproducibility.

## Run evidence-producing tests
Open a second terminal in HydroLab_AI:

```bash
python -m unittest discover -s tests -v
python tests/http_demo.py
```

Expected: 44 tests pass and 10 HTTP checks pass. Both scripts use temporary isolated databases, not your working data. The HTTP demo writes new actual evidence to evidence/http_results.json and evidence/http_workflow.json. Preserve supplied original test logs and your own run separately. Use:
```bash
python -m unittest discover -s tests -v 2>&1 | tee evidence/student_test_run.txt
python tests/http_demo.py 2>&1 | tee evidence/student_http_run.txt
```

## Student run evidence (already collected)
See evidence/student_screenshots/ for all nine original screenshots and the report appendix for their captions. See evidence/student_checks.md for observations derived from the screenshots, evidence/provider_trials.md for the supplied terminal outcomes, and evidence/final_test_results.txt and evidence/final_http_run.txt for the independent final run of this reconstructed source. The student test screenshots are separate from these independently generated raw logs. The original automated browser script is optional, not needed to reproduce the provided manual screenshots. The interactive UI data and isolated scripted test data differ.

## Optional genuine LLM modes
The offline agent really calls local registered functions but is a deterministic planner, not a large language model. DeepSeek and GLM modes use tool-call requests with a bounded allowlist and the same local confirmation gate. The GLM adapter serializes requests, spaces them and retries temporary rate limits at most twice. It honors short Retry-After headers and does not retry known billing errors or switch models. API calls may incur charges depending on entitlement; use your own authorized account and fictional data only.

For Ubuntu WSL, stop the server with Ctrl+C and enter the key(s) privately:
```bash
read -rsp "DeepSeek API key: " DEEPSEEK_API_KEY; echo
export DEEPSEEK_API_KEY
read -rsp "GLM API key: " GLM_API_KEY; echo
export GLM_API_KEY
export GLM_REGION=international
python server.py
```
Only configure the provider you intend to use. DeepSeek model can be overridden with DEEPSEEK_MODEL (default: deepseek-v4-flash). GLM_REGION=china is for a key issued by the Chinese platform; international is for a Z.ai key. Choose the respective planner in the UI. Do not copy secrets into GitHub, source files, screenshots, the report or chat. Revoke any previously disclosed key. The browser only sees configuration booleans. If provider access fails, use Offline workflow; the local database remains safe.

Provider documentation: https://api-docs.deepseek.com/guides/tool_calls/ and https://docs.z.ai/guides/overview/quick-start.

## Submission checklist
- Review report and document your own work. Do not claim you executed or tested tasks before actually doing them.
- Use TRAE or another coding agent to genuinely inspect/refine the code if the teacher expects that tool specifically; archive the actual prompts, changes and results. Suggested prompts are in evidence/prompt_record.md.
- Review the five screenshot-based verification records in evidence/student_checks.md; add any personal reflection requested by the instructor.
- The final report includes all nine genuine student screenshots. Verify English length and formatting with the teacher.
- Export PDF named MH26085_Hrithik Majumader_作业二.pdf. The assignment says "compressed package" but supplies a PDF extension, so confirm whether teacher also expects the ZIP or GitHub link.
- Do not upload secrets, live database, original unrelated ZIP, or .git internals. Use the clean source and fictional data. The project is local only, with no genuine user authentication. Do not expose it on a public server.

## Project map
server.py – local HTTP API, serves UI
db.py – SQLite schema and connection discipline
services.py – common rules, workflows, persistence
agent.py – bounded offline planner and optional DeepSeek / GLM live tool protocol
static/ – browser interface
data/equipment.json – simulated hydraulic inventory
tests/ – 44 tests, end-to-end HTTP workflow, optional screenshot script
evidence/ – actual logs, source check, prompt record, verification worksheet
report/ – final editable report, PDF and diagrams
