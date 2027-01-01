# Installation guide

For version 0.1.0, an unsigned internal development version. No internet is needed on the computer where you install.

| System | Needed | State on 2027-01-01 |
|---|---|---|
| Mac | Apple Silicon, macOS 27.2 or later | Installed and used on one Mac |
| Ubuntu | 24.04, 64-bit Intel or AMD | Installed, upgraded and removed on a test machine without a network |
| Windows | Windows 10 version 1809 or later, 64-bit Intel or AMD | Setup program written, **not yet tried on Windows** |

Copy the whole folder or image from the media you were given. Compare its SHA-256 with the value you received separately.

## Mac

1. Open the disk image and drag **Innovative Office AI** to Applications.
2. Start it from there. Because the application is not signed by a registered developer, macOS may refuse to open it. Do not switch off macOS security; ask your administrator.

**Upgrade:** quit the application, keep the old one under another name, and drag in the new one. **Remove:** quit and move the application to the Trash. Your data stays in both cases.

## Ubuntu

In a terminal, inside the kit's folder:

```sh
sudo sh Install.sh
```

Everything the application needs from Ubuntu is in the kit. Start the application from the applications menu. To upgrade, run the same command from the newer kit. To remove it:

```sh
sudo apt-get remove innovative-office-ai-preview
```

## Windows

1. Keep `InnovativeOfficeAI-Setup.exe` and the folder `package` together.
2. Start `InnovativeOfficeAI-Setup.exe` and follow the questions. Administrator rights are not needed.
3. Start the application from the Start menu.

The application's window needs the Microsoft Edge WebView2 Runtime, which Windows 11 includes. If it is missing, the setup installs it from its own folder, if that folder holds it.

Start the setup again to repair or upgrade. To remove the application, use Windows Settings, Apps. Windows may warn that the program is not signed. Do not switch off Windows security.

## Where your data is

| System | Folder |
|---|---|
| Mac | `~/Library/Application Support/InnovativeOfficeAI` |
| Ubuntu | `~/.ioai-gtk-preview` |
| Windows | `%LOCALAPPDATA%\InnovativeOfficeAI-Preview` |

Removing the application leaves this folder in place. Delete it yourself only if you no longer need the locker, recovery copies and settings in it.
