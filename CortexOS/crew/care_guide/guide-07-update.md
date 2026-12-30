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

4. **Sign-in turns on** when a copy that had none is updated (customer mode). The page asks for a setup code before it shows
   anything. Read the code on the server, then open `/signin` and make the first owner:

       cat /var/lib/cortex-crew/signin-setup-code.txt

   The window that runs Crew shows the same code: `journalctl -u cortex-crew` for the service, `docker logs netie-crew`
   for the image. The person who makes the first owner should be the one who used the copy before.
5. Sign in as that owner and press **Make them mine** in the bar at the bottom of the page. Private chats, files, flows and
   the rest from before sign-in are then that owner's. Until the press they are hidden, not lost.
6. Open Care. The build it shows must be the new one. Then open Today, Customers and Numbers. Make a second backup: it has
   the owner in it.

## Roll back

When something is worse than before. **Keep sign-in on**: without the setting an older program may open to anybody who can
reach it.

1. If the bar with **Make them mine** still shows, press it now. The older program cannot do that, and what was private
   would stay hidden in it.
2. Stop Crew and keep sign-in on.

       systemctl stop cortex-crew
       echo CREW_SIGNIN=1 >> /etc/cortex-crew/crew.env

3. Get the data folder ready, while the newer program is still in place. Everybody is signed out.

       sudo -u cortex-crew .venv/bin/python -m CortexOS.crew.before_signin older /var/lib/cortex-crew

4. Go back and start.

       git checkout --detach "$(cat /backup/netie-version-before.txt)"
       uv pip install -p .venv/bin/python -e .
       systemctl start cortex-crew

5. Check that the door is shut. This must answer `401`:

       curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8020/crew/company/accounts

   Any other number: run `systemctl stop cortex-crew` and go forward to the newer version again. Then open `/signin` and
   sign in with the same email address and password as before.

While an older program runs, do not invite new people: it may fail to add them. The older program may also not know other
things the newer one wrote. If a page then fails, go back to the newer version
(`git checkout --detach FETCH_HEAD`, install, start), stop it, restore the second backup, and do the roll back from step 2.
What was typed in after that backup is lost, so tell the company before you do it.

With the image, an update is another tag: stop the container, start it with the new commit as the tag and in `NETIE_REVISION`.
To roll back, stop it, run step 3 with the newer image, then start the older tag with `-e CREW_SIGNIN=1` and do step 5:

       docker run --rm -v /srv/netie/data:/data ghcr.io/netie-ai/cortex:<newer commit> \
         python -m CortexOS.crew.before_signin older /data

On the laptop, the start script takes the newest `main` every time; `-NoUpdate` stays on what is there.
