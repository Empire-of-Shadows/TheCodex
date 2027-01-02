# Guide JSON Builder - Getting Started

The guide is your server's built-in handbook. Members open it from a button or by
mentioning the bot, and they get a menu they can click through: rules, channel
explanations, FAQs, role info, whatever you want to put in it.

This builder is where you create that handbook. You drag blocks onto a page,
type your text, save it as a draft, and publish it when it is ready. No file
editing, no code.

## The big idea: pages inside pages

A guide is a set of **pages**. A page can hold content, or it can hold other
pages, or both.

```
Main Menu
  Getting Started        (has its own text, plus two pages inside it)
    About Us
    Server Rules
  Channel Guide          (has two pages inside it)
    Chat Channels
    Gaming Channels
  FAQ                    (just content, nothing inside)
```

When a member opens a page that has pages inside it, the bot automatically adds a
dropdown so they can go deeper. It also adds Back, Main Menu, and Search buttons
to every page for you. You never have to build navigation yourself - just build
the pages.

## A tour of the screen

**Top bar**
- **Guide JSON Builder / Greeting Message Builder / Board Builder** - switches between
  the three builders. Your work in the others is kept, so you can flip back and
  forth freely.
- **Accent** - the color of the stripe down the left edge of your guide.
- **Import JSON / Export JSON** - save a backup to your computer, or load one back
  in. Handy for copying a guide between servers.
- **Save draft** - keeps your work with the bot. Members do not see it until you publish
  it. It stays greyed out until you have changes, and it will not let you save while there
  are errors.
- **Beside Save** - a button that says where things stand, such as **Published**. Press it for what
  members see right now and who did the last step. After it come the buttons that change it:
  - **Publish** - members get the saved draft. It waits while you have unsaved changes, so what
    goes live is always what you see here.
  - **Recall** - members no longer get the guide. It is kept.
  - **Restore last published** - brings the recalled guide back.
  - **Clear** - removes every saved version for good. A published guide has to be recalled first.
- If somebody else changes the guide while you work, nothing is overwritten. Your work stays on
  the page, and you can load the latest version.
- A server with nothing saved opens with a starter guide. Publish it as it is, or edit it and
  save it as a draft.

**Left sidebar**
- **Components** - the blocks you can drag onto the page.
- **Page Tree** - your pages. Add, rename, duplicate, delete, and drag pages
  around to reorder or nest them.

**Middle**
- The canvas, showing the page you have selected. Drag blocks here from the left,
  click a block to select it, drag blocks up and down to reorder.
- **Preview** - switches to a live mock-up of what members will see. Buttons and
  dropdowns actually work in preview, so you can walk your whole guide the way a
  member would.
- **Docs** - this panel.
- The counter shows how many blocks the current page has. The limit is 10.

**On a phone or a narrow window** the three parts are behind tabs instead: **Add and pages**, **Message** and
**Edit**. Press **Add** beside a block to put it after the one you have selected, or at the end, and
drag a selected block by its handle to move it.

**Right panel**
- Properties for whatever block you have selected: text, button labels, colors,
  where a button goes.
- Below that, any problems with your guide. Fix everything listed here and the
  Save draft button turns back on.

## Building your first guide

1. In the **Page Tree** on the left, click add and name your first page, for
   example "Server Rules".
2. Drag a **Text** block onto the canvas.
3. Click it and type your rules in the right panel. Discord formatting works:
   `**bold**`, `*italic*`, `# Heading`, `- bullet`, and `-# small text`.
4. Add more pages the same way. Drag a page onto another page in the tree to nest
   it inside.
5. Hit **Preview** and click through it as a member would.
6. Hit **Save draft**, then **Publish**.

Members see the change the next time they open the guide.

## Keyboard shortcuts

| Keys | What it does |
|---|---|
| `Ctrl` + `S` | Save the draft |
| `Ctrl` + `D` | Duplicate the selected block |
| `Delete` | Remove the selected block |
| `Esc` | Deselect |

## Good habits

- **Short pages beat long pages.** If a page needs a lot of scrolling, split it
  into child pages and let people pick what they need.
- **Preview before publishing.** It is the fastest way to catch a button that points
  at the wrong place.
- **Export a backup** before a big rewrite. If you do not like the result, import
  the old file, save the draft and publish it.
- **Write for someone who joined five minutes ago.** They do not know your
  in-jokes, channel names, or role hierarchy yet.

## The other pages of these docs

- **Schema Reference** - every block, every field, and every limit.
- **Placeholders** - words like `{member_name}` that fill themselves in.
- **Examples** - ready-made layouts you can copy.
