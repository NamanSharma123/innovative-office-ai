# Troubleshooting

For version 0.1.0. Your documents are ordinary files and stay where you saved them, whatever happens to the application.

## The application does not start

| You see | Do this |
|---|---|
| A message about the Microsoft Edge WebView2 Runtime (Windows) | Start the setup again from its complete folder. If it says that the folder does not hold the runtime, ask your administrator for Microsoft's offline installer |
| "Windows has blocked program files that were downloaded from the Internet" | Check where the package came from. Then unblock the ZIP file (Properties, Unblock) and install again |
| macOS says the application cannot be opened | This version is not signed. Do not switch off macOS security; ask your administrator |
| A message about GTK 3 or WebKit (Ubuntu) | Run `sudo sh Install.sh` from the kit again |
| Error code `data_directory_unavailable` | The data folder is missing, full, on a network drive or open to other accounts. Ask your administrator |

## The setup stops (Windows)

| You see | Do this |
|---|---|
| "The package does not belong to this setup program, or it was changed." | Copy the whole setup folder again from the original media |
| "Not enough free space" | Free the amount shown and start again |
| "A newer version" is installed | Use the newer setup. An older one does not replace it |
| "The setup did not finish." | Close the application and start the setup again |

## Work seems to be lost

1. Start the application again and open **Recovery**.
2. Choose **Restore live copy**. Save the document under a name.

If nothing is listed, **AutoSave** may have been off, or the copy was older than the time set there.

## Messages while you work

| You see | It means |
|---|---|
| "Opening existing files is turned off in this build while its security checks are finished." | Files from elsewhere cannot be opened yet |
| "A file with that name already exists. Nothing was replaced." | Choose another name |
| "The file changed after you chose it. Choose it again." | Something else changed the file. Pick it again |
| "This file is password protected. Use Remove a password first. It was not changed." | Open **PDF Studio**, **Remove a password**. You need the password |
| "No text was found. The pages may be scanned pictures." | Use **Document OCR** |
| "Reading text from pictures is switched off" | This computer could not close in the reading process. Your administrator can see the result of the check |
| "Translation files are not installed" | This package came without them |
| "Too many wrong passwords. Wait a little before trying again." | Wait, then try the locker's password again. It cannot be reset |
| "Free space is running low. Saving documents may fail." | Free some space, or use **Clean up** under **Settings**, **Storage** |

## Asking for help

Note the time, what you did and the exact message. Open **Settings**, **Diagnostics** and **About** for the figures and the version. These stay on your computer: copy only what you want to share, and never send passwords, documents or the data folder.
