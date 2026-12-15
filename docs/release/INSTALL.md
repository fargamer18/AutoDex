# Installing AutoDex (beta testers)

AutoDex is an **experimental alpha**. It recognises 24 car models and will sometimes be wrong. Thank you for testing it.

You need an Android phone with **Android 13 or newer**, and an invitation code from the person who invited you.

## First install

1. On your phone, open the GitHub page you were invited to, go to **Releases**, and tap **AutoDex-v0.1.0-alpha.apk** to
   download it. (The repository is public; the release is shared with invited testers only.)
2. Optional, to check the file is genuine: the release also has `SHA256SUMS.txt`. Its long code must match the file's
   SHA-256, which a "hash checker" or a computer (`sha256sum AutoDex-v0.1.0-alpha.apk`) shows.
3. Open the downloaded file. Android will say the app is from an unknown source. Tap **Settings**, allow **this browser or
   file manager** to install apps, then go back and tap **Install**.
4. If Google Play Protect warns that it does not recognise the app, choose **Install anyway**. It warns because AutoDex is not
   on the Play Store.
5. Open AutoDex. Type the **server address** you were given (it starts with `https://`), a username, a password of at least
   10 characters and your **invitation code**, then tap **Create account**.
6. Write your password down. There is no email, so a forgotten password cannot be reset.

You can switch "install unknown apps" back off afterwards.

## Updating

Download the new APK from Releases the same way and install it **over** the old app. Do not uninstall first. Your account,
catches and photos are kept. If Android says the update "conflicts with an existing package", the file is not a genuine
AutoDex release, so do not install it. Report it instead.

## Removing

Long-press AutoDex → **Uninstall**. This deletes the photos AutoDex keeps (photos you picked from your gallery stay in the
gallery). Your account stays on the server until you delete it under **Me → Delete account**.

## Reporting a problem

In the app: **Me → Report a problem (GitHub Issues)**. For a wrong answer, choose "Wrong recognition" and say which car it
really was. Please don't attach photos that show people or readable number plates.
