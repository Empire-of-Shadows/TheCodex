# Board Builder - Getting Started

The info board is a **static message** that sits in one of your channels and holds
information. Unlike the greeting, it is not sent to anyone - you post it once and it
stays there.

What makes it different from a plain pinned embed: the buttons and dropdown on it
can reply **privately**. Someone clicks "Server Rules", and only they see the rules.
The channel stays clean, and one tidy message can hold a whole handbook.

## Before you start

1. You need Manage Server (or a staff role) on the server.
2. Nothing else - you pick the board's channel when you post it.

## A tour of the screen

**Top bar**
- **Guide JSON Builder / Greeting Message Builder / Board Builder** - switches between
  the three builders. Your work in the others is kept, so you can flip back and
  forth freely.
- **Accent** - the colour of the stripe down the left edge of the message.
- **Import JSON / Export JSON** - save a backup to your computer, or load one back in.
- **Save draft** - keeps your work with the bot. Members do not see it until you publish it.
  Point at it to see which server it saves to.
- **Publish** and **Recall**, beside Save - see Publishing below. The button before them says where
  the board stands, such as **Published**. Press it to see what members see now and who did the last step.

**Left sidebar**
- The component palette, same as the other builders - drag blocks onto the canvas.
- The **Board** list. This is the part that is unique to boards:
  - **Board message** - the message everyone sees in the channel.
  - **Private responses** - the extra pages a button or dropdown option reveals.
    Click one to edit it; the canvas switches to that response.

**Canvas** - what your message will look like. Hit **Preview** to click through it:
buttons open their response below the board, exactly like Discord's "Only you can
see this" reply.

**Right panel** - properties for whatever block you have selected, and any errors.

**On a phone or a narrow window** the three parts are behind tabs instead: **Add and responses**, **Message** and
**Edit**. Press **Add** beside a block to put it after the one you have selected, or at the end, and
drag a selected block by its handle to move it.

## Building your first board

1. Start on **Board message** and drop a **Container** onto the canvas.
2. Put a **Text** block inside it with a heading, e.g.
   `# Welcome to {guild_name}` and a line about what the channel is for.
3. In the left sidebar, click **+ Response**, name it *Server Rules*. The canvas
   switches to the new response - write your rules there.
4. Click **Board message** to go back, add an **Action Row** with a button, and in
   the right panel set its action to **Send a private reply** and pick *Server Rules*.
5. Repeat for anything else worth its own page: roles, FAQ, getting started.
6. **Save draft**, pick a channel in the line under the top bar, then **Publish**.

## Publishing

Saving a draft changes nothing in Discord. The top bar holds every step, its state button
(such as **Published**) opens the channel and message options, and **Info Board -> Board Builder** in the `/admin panel` has the
same ones. Publish waits while you have unsaved changes, so what goes out is what you saved.

- **Not posted yet?** Pick a channel in the line under the top bar, then press
  **Publish**, or **Post message** if the board is published already.
- **Already posted?** Press **Publish**, or the state button and then **Update message** when
  there is nothing new to publish. That **edits the message already in the channel** rather than
  posting a new one, so the board never duplicates.
- **Want it in a different channel?** Press the state button, pick the new channel there and
  press **Move message**. The board is posted there and the old copy is removed, so you
  never end up with two.
- **Want to take it down?** Press **Recall**. The message is deleted and the board is
  kept, so **Restore last published** can post it again.
- **Done with it for good?** Press **Clear**. It removes every saved version, and a published
  board has to be recalled first.
- **Something did not go through?** What you published stays saved. The notice under the top bar says
  what happened, and its button (such as **Update message**) tries that part again.

**Info Board -> View Status**, in the `/admin panel`, tells you where the board is
currently posted, how many blocks and private responses it has, and whether the
layout is valid.

## Things worth knowing

- If you delete the board message in Discord by hand, **Post message** under the
  top bar puts a fresh one back in the same channel.
- A button pointing at a response you later delete will fail validation, and the
  builder tells you exactly which button is dangling. Fix it before saving.
- Responses can have their own buttons pointing at other responses, so you can build
  a small branching handbook.
- The board survives bot restarts. Nothing needs re-posting after a deploy.
