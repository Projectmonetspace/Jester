# Signing the downloads

**Today nothing is signed with a certificate that Windows or macOS know**, so each warns once. What you can check now, without
trusting anybody's word: every release file has a checksum and a signed proof that GitHub built it from this repository:

```
gh attestation verify FILE --repo Projectmonetspace/Jester
```

Jester checks the same proof by itself before it installs an update.

The Android APK is signed with the project's own key, which is what makes updates install over each other.

## What it would take (prices looked up in December 2026)

| Way | For | Cost | Shown as the publisher | What it needs |
|---|---|---|---|---|
| [SignPath Foundation](https://signpath.org/terms) | Windows | free for open source | "SignPath Foundation" | an application by the maintainer, two-factor sign-in on GitHub, a published signing policy, a person who approves every release |
| [Certum, Open Source Code Signing in the cloud](https://shop.certum.eu/open-source-code-signing-on-simplysign.html) | Windows | about €49 a year plus tax | "Open Source Developer" and the maintainer's own name | proof of identity |
| [Microsoft Artifact Signing](https://azure.microsoft.com/en-us/products/artifact-signing) | Windows | $9.99 a month | the maintainer or company | reported to be open to private persons only in the USA and Canada, and at times closed to new ones |
| Apple Developer Program | macOS | $99 a year | the maintainer or company | proof of identity; then also notarisation |

**Suggestion:** apply to SignPath Foundation first. It costs nothing, and the builds here already come from GitHub Actions, as it asks.
For macOS there is no free way that ends the warning.

A Windows signature doesn't end the SmartScreen warning at once: Microsoft builds up trust per file and publisher as people download
it. It does show who made the file, and that nobody changed it.

Nobody but the maintainer can take these steps: they need a person's identity, a contract and, for some, money.

## macOS

The app is signed "ad hoc": the system can tell that it is undamaged, not who made it. Two things follow. The first start needs
*Privacy & Security → Open Anyway*. And after each update macOS asks for *Accessibility* and *Screen Recording* again, because it knows
the app only by its contents. An Apple certificate ends both.
