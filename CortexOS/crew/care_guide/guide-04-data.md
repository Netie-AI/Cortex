# Connect the company's data

1. Tell Crew where DMS is. The address must be on the same computer; Crew refuses another one.

       CREW_DMS_URL=http://127.0.0.1:8090

   Use the port your DMS really listens on. For slides, add `CREW_DECK_URL` in the same way.
2. Give the helpers a model. With the company's own key, one of these is enough: `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`,
   `DEEPSEEK_API_KEY`. For a model service that speaks the OpenAI way:

       CREW_PROVIDER=openai-compatible
       CREW_OPENAI_BASE_URL=http://127.0.0.1:8092/v1
       CREW_OPENAI_MODEL=claude
       OPENAI_API_KEY=local-shim

   Put keys into the settings file of the service, never on a command line and never into git.
3. Start Crew again and open **Set up**. Drop in the company's files, answer the date questions, check the skipped rows, then press
   load. That makes the data space, and Crew keeps to it.
4. Open **Numbers** and let it work out the figures. Compare at least three with the company's own papers before anybody
   relies on them.

Try the whole way first with the made-up company. It writes files with known answers and counts what came out right:

       python -m bench.new_company.make /tmp/new_company
       python bench/new_company/run.py --base http://127.0.0.1:8021 --dms http://127.0.0.1:8090 --dir /tmp/new_company

Do that in a copy of its own, never in the copy of a real company: a copy belongs to the first company it loads.
