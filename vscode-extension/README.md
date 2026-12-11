# Research Library for VS Code

Shortcuts that pull up the theory behind your code from your own books and papers. The extension is the
front end of the Research Library app in the folder above this one: it starts the app's local server,
sends it your code, and shows the passages and explanations in a panel beside your code. See the README
in that folder for setting up the app.

## Commands

| Command | Shortcut (Mac) | |
|---|---|---|
| Research Library: Theory for this code | Ctrl+Alt+T (Control+Option+T) | passages from your library that explain the selected code, or the function the cursor is in |
| Research Library: Explain this code with theory | Ctrl+Alt+E (Control+Option+E) | the passages and an explanation of the code that uses only them |
| Research Library: Ask the library | Ctrl+Alt+Q (Control+Option+Q) | a question in your own words, with your selected code if there is any |
| Research Library: Restart server | | after changing config.toml |
| Research Library: Show server log | | |

Click a citation in the panel to open its PDF: at the cited page with the default viewer on Windows (Edge),
or with the viewer you set in `[viewer]` in config.toml.

## Settings

| Setting | Default | |
|---|---|---|
| researchLibrary.projectFolder | (empty) | The folder you installed the Research Library in. If it is empty, the first shortcut you use asks for it. |
| researchLibrary.serverUrl | http://127.0.0.1:8765 | Must match `[server]` in config.toml. |
| researchLibrary.autoStartServer | true | Start the library server with VS Code and stop it when VS Code closes. |
| researchLibrary.searchOnSave | true | While the panel is open, refresh the passages (without the language model) each time you save. |
| researchLibrary.contextLines | 60 | Lines around the cursor to read when nothing is selected and the cursor is not inside a function. |

## Building and installing

You need Node.js. In this folder:

    npm install
    npx @vscode/vsce package --allow-missing-repository -o ../dist/
    code --install-extension ../dist/research-library-0.1.0.vsix

Or, in VS Code: Extensions, the ... menu, Install from VSIX, and choose the file in `dist/`. Once the .vsix
is in `dist/`, the app's setup script installs it too.

## Licence

GPL-3.0-or-later, like the rest of the Research Library (see LICENSE).
