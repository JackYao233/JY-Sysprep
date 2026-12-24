# JY Sysprep Alpha 0.6

Alpha 0.6 checks the system before sealing, saves and loads your settings, and no longer leaves account passwords or its own temporary files in the deployed system.

**Changed behaviour: test mode is now off by default.** Alpha 0.5 started in test mode. Alpha 0.6 runs Sysprep after you confirm. Select test mode yourself if you only want to generate and review the answer file.

**If you created accounts with Alpha 0.5:** the answer file, including the plain-text password, can remain at `C:\Windows\System32\Sysprep\unattend.xml` on deployed systems, where standard users may be able to read it. Delete that file and change the password.

- **Readiness checks (read-only):** BitLocker, pending restarts and updates, apps installed for one user only, upgraded installations, activation rearm count, domain membership and EFS.
- **Saved settings:** save the wizard's settings to a file and load them later. Passwords are never saved.
- **Passwords:** the answer file is readable by administrators only and is deleted after a successful seal once Windows has taken its own copy.
- **Clean-up:** JY's temporary files are removed at the next startup, so they are not copied to new users.
- **Deployment background:** optionally show your own picture while Windows is being set up.
- **Personalization:** default wallpaper, turning off Windows Spotlight, removing default taskbar pins (Windows 11) and copying the Administrator profile to new users.
- **Regional settings** are listed from the target system.
- **Sealing is refused when Windows is not on drive C:.**

Run as administrator in Windows Audit Mode. Take a snapshot or backup first.

**Fully updated systems:** in our tests, fully updated Windows 11 25H2 could be sealed directly. Fully updated Windows 10 22H2 was refused by Windows until `MicrosoftWindows.CrossDevice` was removed for all users. The readiness check points this out.

**Validation limits:** this release was sealed once on each of 16 clean x64 virtual machines, covering Windows Vista SP2 to 11 and Server 2008 to 2025, with settings loaded from a file and one account created. The fully updated Windows 10 and 11 systems were tested with an earlier preview. The drive C: restriction and domain check were only tested with simulated data. Multiboot systems, customized systems, Server Core, configured server roles, x86 and ARM64 were not tested in this round. Wallpaper, Spotlight, taskbar and regional settings were not checked individually on every system.

**SHA256**

```text
7A62C69C227E3190610F5903C7F80C0046CB778980E4CC2A1F2C1558A3063272
```

This is an **Alpha prerelease**.
