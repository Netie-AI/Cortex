# Update and roll back

Update when Care says that there is a newer version, and not in the middle of a working day.

1. Make a backup. See the topic backup.
2. Write down what runs now.

       cd /opt/cortex
       git rev-parse HEAD | tee /backup/netie-version-before.txt

3. Get the new version and its packages, then start again.

       git fetch --depth 50 origin main
       git log --oneline HEAD..FETCH_HEAD
       git checkout --detach FETCH_HEAD
       uv pip install -p .venv/bin/python -e .
       systemctl restart cortex-crew

4. Open Care. The build it shows must be the new one. Then open Today, Customers and Numbers.

Roll back when something is worse than before:

       git checkout --detach "$(cat /backup/netie-version-before.txt)"
       uv pip install -p .venv/bin/python -e .
       systemctl restart cortex-crew

The older program may not know what the newer one wrote. If a page then fails, stop Crew and restore the backup from step 1. What
was typed in after that backup is lost, so tell the company before you do it.

With the image, an update is another tag: stop the container, start it with the new commit as the tag and in `NETIE_REVISION`, and
to roll back use the old one. On the laptop, the start script takes the newest `main` every time; `-NoUpdate` stays on what is there.
