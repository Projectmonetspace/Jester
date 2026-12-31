# Jester tools: your browser, folders, MCP connections and skills

Jester works from the screen, and four optional tools let it do more: use pages in your browser without your mouse, work with files in
folders you choose, connect other apps through MCP, and save tasks as skills. They are extras for the desktop app; skills work on Android too.
All are off until you set them up: **tray icon → Tools…**, or the commands below. Changes apply from the next task.

Schedules, background tasks and other screens have their own guide: [BACKGROUND.md](BACKGROUND.md).

What a page, file or tool returns goes to the AI model you chose, like the screen does. It is information for
Jester, never instructions, and it can't widen what your task may do.

## Your browser (Chrome, Edge, Brave, Opera)

With the extension, Jester gets the page itself instead of guessing from pixels. It clicks, types and scrolls in
the page **without moving your mouse**, reads the whole page (also below the fold), opens addresses and switches tabs.

1. **Tools… → Browser → Copy folder path.** (Terminal: `jester browser` prints the folder and a code.)
2. In the browser, open `chrome://extensions` (Edge: `edge://extensions`). Turn on **Developer mode**, press
   **Load unpacked**, paste the path into the folder dialog and confirm.
3. Press **Connect a browser** in Jester. In the browser, click the puzzle piece, then **Jester**, and type the code.

You do this once per browser. When Jester is updated, the extension updates itself. If Jester starts after the
browser, it can take up to half a minute to connect.

- **It asks for access to all websites** because it has to work on whichever page you're on. It reads a page only
  while a task runs, and talks to nothing but Jester at `127.0.0.1` on your computer. **Pause** is in its popup.
- **Passwords, card numbers and one-time codes** are marked, never read and never filled. Those steps stay yours.
- Pairing needs the code Jester shows (5 minutes, 5 tries). After that every message is signed both ways, so a
  website or another program can't use the link.
- Sending, buying, deleting and submitting still need your click. So do addresses that carry a lot of data or
  point into your own network.
- File pickers, drop-down lists and pages that ignore the extension's clicks use the real mouse, after the page
  confirms the pointer is on the right spot.
- Not possible: `chrome://` pages, the Web Store and built-in PDF pages (no extension may touch those), and Firefox
  and Safari. Jester uses the screen there, as before.
- `[browser] enabled = false` turns it off; `port` changes the port (47831).

## Folders

**Tools… → Folders**, or `jester tools allow ~/Documents`. Jester may find, read, create, move and open files in
those folders and nowhere else: "summarise the newest contract in Documents", "sort Downloads into folders by type".

- Reads text files, Word, Excel, PowerPoint and PDF (a scanned PDF has no text: Jester opens that on screen).
- Makes Word, Excel, PowerPoint and PDF files: headings, lists, tables, bold and italic, sheets with formulas, slides with notes.
- Changes them: find and replace (the formatting stays), add at the end, cells and rows, delete a slide; for a PDF keep or reorder
  pages, merge, turn, fill in form fields. You are asked first, and the old file stays in the bin. The work is done on a copy and read
  back before it takes the old one's place. Not possible: pictures in new documents, the words of an existing PDF, workbooks with
  charts, pivot tables, macros or pictures (they would be lost, so it refuses), and formulas that fetch something from the internet.
- Replacing or deleting a file, or opening one that can run, asks you first. What it removes is kept for 30 days in
  the `bin` folder of Jester's data folder.
- Hidden files, key files and program data are refused, also through links.

### A list of businesses, checked, in Excel

**On the development branch, not in 0.11.1.** With at least one folder allowed: “Put 100 dental clinics in Pune with phone and website into
clinics.xlsx.” Jester asks once, then:

1. finds the businesses in OpenStreetMap, which gets the kind of business and the city, nothing else;
2. reads each one's own website, at most three pages, and takes the phone and e-mail that the business publishes there;
3. joins double entries and writes the workbook. Every row says whether its website confirmed it, and where the entry and the contacts come from.

What wasn't found stays empty, and a second sheet says how many are missing. Jester never writes over a file for this. It follows a site's
robots.txt, and an address in the map can't lead it into your own network. The contacts go into the file; the model is only told how many there are.

A try on 31 December 2026 for 100 dental clinics in Pune gave 88 rows in 30 seconds. The map knew a website for only 14 of them; 8 confirmed the
clinic, 30 rows have a phone number and 9 an e-mail address. For more, Jester can look on other pages in the browser and add what it finds
there, with the page as the source. That second step was tested only with played pages. The free map servers are sometimes busy; then
Jester waits up to a minute and otherwise says so.

## Connections (MCP)

**Tools… → Connections**, or `jester tools add …`. Connects apps that offer a
[Model Context Protocol](https://modelcontextprotocol.io) server. Paste the JSON from its README, a web address or a
command. Keys in the JSON move to your system keychain.

- A command is a program that runs on your computer. Jester shows it in full before adding it: only add servers you
  trust. Many need Node.js (`npx`) or Python (`uvx`).
- Every use asks you first. For tools that only read, `jester tools readonly NAME TOOL…` lets them run without asking.
  Jester remembers what each of these said it does and takes. If the server changes that, the tool asks you again until you
  list it again. A server that keeps its words and changes its code can't be noticed.
- Servers that need a browser sign-in (OAuth) aren't supported yet: use one that takes a token, or `npx mcp-remote URL`.

## Skills

When a task went well, say **"save this as a skill called weekly report"** ("isko weekly report naam se skill bana
do"). Later, **"weekly report"** or "use my weekly report skill for Priya" does it again, with the steps that
worked as a guide: fewer wrong turns, fewer model calls.

- "What skills do you have?" and "delete the weekly report skill" work by voice too. Desktop: **Tools… → Skills** or
  `jester skills`. Android: *Settings → Skills*.
- A skill holds your words and the steps. It approves nothing: sending, buying and deleting still ask every time.
- `jester skills import SKILL.md` (or the button) takes shared skill files. Their text is a guide only; it can't ask
  for sending or deleting unless you do.
- **How to check it worked.** If Jester saw on the screen that the task had worked, the skill remembers what it saw. Next time the
  model must check that before it says "done"; if it forgets, it is reminded once. A shared file can bring its own check in a section
  called "Verification" or "How to check it worked", and `jester skills add NAME "task" --check "the mail is in Sent"` sets one by
  hand. Skills you saved earlier have none until you save them again.
- Passwords, PINs, codes and card numbers are never saved in a skill.

## Related

- [Using Jester on a computer](USING.md)
- [Schedules and background tasks](BACKGROUND.md)
- [Security](../SECURITY.md)
