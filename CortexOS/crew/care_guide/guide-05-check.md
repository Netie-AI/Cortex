# Check that it is well

On the page: open **Care**. On the computer, also when Crew is not running:

       CREW_DATA_DIR=<the data folder> .venv/bin/python -m CortexOS.crew.care health

It ends with code 1 when something does not work, so a timer can use it. Look deeper at one thing with:

       CREW_DATA_DIR=<the data folder> .venv/bin/python -m CortexOS.crew.care check saved_work

`saved_work` reads every database from end to end. The other checks are listed under Tools and checks in the guidebook. A setting
that is only in the settings file of the service is not seen from your own window, so for those trust the page.

| State | Meaning |
|---|---|
| ok | Looked at just now, and it works |
| warn | It works, and somebody should do something |
| bad | It does not work |
| off | Not connected or switched off. That can be right |

What the checks do not show: they do not call the AI model, because a call costs money, and they do not know whether a figure is
right. For the model, write one message to a helper.
