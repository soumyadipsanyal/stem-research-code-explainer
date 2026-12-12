# Research Library for VS Code

Shortcuts that pull up the theory behind your code from your own books and papers. The extension is the
front end of the Research Library app in the folder above this one: it starts the app's local server,
sends it your code, and shows the passages and explanations in a panel beside your code. It also keeps links
from your functions to the pages they come from, and shows them above the functions. See the README in that
folder for setting up the app, which also puts this extension into VS Code.

## Commands

| Command | Shortcut (Mac) | |
|---|---|---|
| Research Library: Theory for this code | Ctrl+Alt+T (Control+Option+T) | passages from your library that explain the selected code, or the function the cursor is in |
| Research Library: Explain this code with theory | Ctrl+Alt+E (Control+Option+E) | the passages and an explanation of the code that uses only them |
| Research Library: Ask the library | Ctrl+Alt+Q (Control+Option+Q) | a question in your own words, with your selected code if there is any |
| Research Library: Show saved links | | the links of the open folder, those to check again first |
| Research Library: Restart server | | after changing config.toml |
| Research Library: Show server log | | |

Click a citation in the panel to see its page beside your code, and "Link to ..." under a passage to keep it as
the page that the function comes from. "Open the PDF", above the page, opens the whole PDF: at the same page with
the default viewer on Windows (Edge), or with the viewer you set in `[viewer]` in config.toml.

The links are kept in `theory-links.json`, in the folder that is open. Commit it with your code.

## Settings

| Setting | Default | |
|---|---|---|
| researchLibrary.projectFolder | filled in by setup | The folder the Research Library is installed in. If it is not there, the first shortcut you use asks for it. |
| researchLibrary.serverUrl | http://127.0.0.1:8765 | Must match `[server]` in config.toml. |
| researchLibrary.autoStartServer | true | Start the library server with VS Code and stop it when VS Code closes. |
| researchLibrary.searchOnSave | true | While the panel is open, refresh the passages (without the language model) each time you save. |
| researchLibrary.contextLines | 60 | Lines around the cursor to read when nothing is selected and the cursor is not inside a function. |

## Changing it

It is plain JavaScript and CSS, with nothing to compile. Change the files in the app's `vscode-extension` folder, run
`python -m rlib vscode` in the app's folder with the app's Python, and restart VS Code. The command makes the
package `research-library.vsix` from that folder and installs it. `extension.js` starts the server and runs the
searches, `code.js` reads the code in the editor, `savedlinks.js` and `links.js` keep the links, `pageview.js` is the
tab with the page, `media/` has what runs inside the panel and that tab, and `lib/` has the two libraries that the
panel uses. `node --test tests/links.test.js`, in the app's folder, tests how linked code is found again.

## Licence

GPL-3.0-or-later, like the rest of the Research Library (see LICENSE). `lib/` has KaTeX (MIT, its fonts under the SIL
Open Font License 1.1) and marked (MIT), each with its licence beside it.
