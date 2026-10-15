# NOVA — instructions for every session

NOVA is the owner's "Alexa for PC" voice assistant (Windows desktop app + sync server + Android app).

## Session rules (mandatory)
1. **Start:** read the project log below (status, pending work, gotchas) before doing anything.
2. **During:** when you finish a meaningful piece of work, fix a bug, or the owner makes a decision,
   add it to the current session's entry in `docs/PROJECT_LOG.md`.
3. **End / before the owner leaves:** make sure today's entry is complete and update the
   "Current status" and "Pending / next steps" sections at the top of the log.
4. Ask the owner multiple-choice questions before building new features or phases.
5. Test the real launch path (`Open Nova.bat`, no console) after changes to startup code, and run
   `.venv\Scripts\python -m pytest tests` before saying something works.
6. Before saying a piece of work is done, run `.venv\Scripts\python tools\check_all.py` (all tests, phone
   typecheck/lint, live Nova smoke test, Firebase AI call, new errors in nova.log, phone crash log) and fix
   every FAIL. Every bug fixed gets a regression test.

## Project log
@docs/PROJECT_LOG.md

## Key docs
- Spec, roadmap and owner decisions: `README.md`
- Install / run / link accounts: `docs/SETUP.md`
