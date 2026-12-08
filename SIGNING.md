# Code signing

An unsigned program makes Windows show "Unknown publisher" and often "Windows protected your PC"
(SmartScreen). A signature shows who made the program and that nobody changed it. The SmartScreen
warning fades as more people download the signed program; no certificate removes it on the first day.

There are two ways. Both are prepared in this repository, and nothing breaks while neither is set up.

## A. Free signing on GitHub (SignPath Foundation)

GitHub builds the installer, SignPath signs it, and the signed installer is attached to the release.
Nothing has to be installed on your computer. The publisher shown is "SignPath Foundation".

Conditions of the SignPath Foundation, already met in this repository:
- open-source licence (`LICENSE`, GPL-3.0); the README has the **Code signing policy** section (attribution
  line, team roles) and the privacy policy (also `PRIVACY.md`);
- the signed installer and the program inside it carry the same product name (`YouTube Explorer`) and version:
  `YouTubeExplorer.spec` and `build_installer.cmd` both take it from `ytx\__init__.py`;
- the installer is built only by GitHub Actions from this public source.

Conditions for the team: two-factor sign-in (MFA) for everyone with write access and every SignPath user,
and every release signing request approved by hand in SignPath by an approver (an owner of Computer-access).

1. The repository must be **public** and have an open-source licence (this one has `LICENSE`).
2. Apply at <https://signpath.org> (Apply for code signing) with the repository address.
   Each program is a separate application. Approval can take a few weeks.
3. After approval, in the SignPath web app:
   - create a project; its slug is written as `project-slug` in `.github/workflows/build.yml`
   - a signing policy with the slug `release-signing`
   - an artifact configuration with the slug `installer`, whose content is
     `.signpath/installer-artifact-configuration.xml` from this repository
   - link the project to this GitHub repository (Trusted Build System: GitHub.com)
4. On GitHub: Settings, Secrets and variables, Actions:
   - secret `SIGNPATH_API_TOKEN`: the API token of a SignPath CI user
   - variable `SIGNPATH_ORGANIZATION_ID`: the organization ID shown in SignPath

Until the variable exists, the signing step is skipped and the unsigned installer is used.

Making a release: give the version a tag and send it, for example in cmd:

    git tag v1.2.0
    git push origin v1.2.0

You can also start it by hand on GitHub: Actions, Build, Run workflow.

## B. Your own certificate, on your computer

Buy a code signing certificate in your own name, for example Certum "Open Source Code Signing"
(cloud version with the SimplySign phone app) or SSL.com "IV Code Signing". Since 2023 the key is
kept on a USB token or in the provider's cloud; the certificate then appears in the Windows store.

1. Install `signtool.exe`: run the Windows SDK installer from Microsoft and tick only
   "Windows SDK Signing Tools for Desktop Apps".
2. Set environment variables once (System Properties, Environment Variables). They are shared by
   all your programs:
   - `CODESIGN_SHA1` = the thumbprint of the certificate (certmgr.msc, Personal, Certificates,
     open it, Details, Thumbprint), or
   - `CODESIGN_PFX` = path of a .pfx file and `CODESIGN_PASSWORD` = its password
   - optional `CODESIGN_TIMESTAMP` (Certum: `http://time.certum.pl`)
3. Build the installer as usual. The build script calls `sign.cmd` for the program and the installer.
   Without the variables it prints "Not signed" and goes on.

To sign other files by hand: `sign.cmd file.exe`.
To check a file: right-click it, Properties, Digital Signatures; or `signtool verify /pa /v file.exe`.
