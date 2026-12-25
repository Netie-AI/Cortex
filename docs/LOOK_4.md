# The look, round four

Written before the build, then corrected after looking at it. Owner: part B. Tokens are in `ui/look.css`.

## What an ordinary dark dashboard would be, and what we do instead

| Ordinary | Here |
|---|---|
| Near-black tinted with the brand colour, one bright accent | Grounds with almost no colour. A colour always means somebody, a state or a figure |
| Equal cards with a thin outline, the same radius and shadow | One lamp, above left. Raised things have a lit upper edge and a shadow, sunk things (fields, the list column) the reverse. No outline that is only there to be seen |
| Four big numbers on top | The counter: the people who work here, standing on one board, with what each does now |
| Initials in coloured circles for helpers | Blocks cut from one square, like the logo tile, each with its own top edge. Circles are for people only |
| Chat bubbles left and right | Only your words have a bubble. A helper's words are the page itself |
| A narrow column in a wide dark window | A list and what it opens into, side by side. At 1920 every page uses the width |

## Decisions

- **The one memorable thing is the row of helpers.** Everything round it is quiet.
- **Characters** (`Look.who`, `characters.py`): twelve outlines, ten colours, four marks, front face and a side in shade, two eyes. The eyes look
  at the work: down while working or while you type, up at you while waiting. An amber dot means "needs you", closed smiling eyes mean done. Blink
  about every 7 seconds. In one company two helpers share an outline only when all twelve are taken, and then a mark sets them apart.
- **Netie is the square logo**, never a block.
- **Type:** the system face. 13 table, 14 body, 15 talk, 16 section, 24 page, 30 one figure. Sentence case.
- **Paper stays white in the dark**: a file is shown by its first page, drawn from its own words and rows (`file_peek.py`).
- **A question and an approval never look alike.** A question is a raised sheet with numbered choices. An approval is amber with every step.
- **Colours:** desk `#e4e7e6` / `#0b0d0d`, sheet `#fbfcfb` / `#161918`, raised `#ffffff` / `#212524`, ink `#131716` / `#eceeed`, logo green `#0d6b5c`, needs you `#f5b041`.

## Places left open for the other parts

- Rail: Mail, Calendar, Docs and Vault have their place and stay hidden until `Co.page("mail", ...)` and so on is registered.
- Home: `Look.needs(name, fn)` adds things to the one list. Shape: top of `ui/shell.js`.
- Chat: `Co.trail("room:" + chatId)` stands at the top of a chat, and `Co.trailRing()` is called on its events. Without `Co.trail`, `Look.slot("chat-trail", fn)` fills the place.
- What a helper may use: a group of tools in `helper_kinds.USES`; it shows once one of its tools is offered.
