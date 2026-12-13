# AutoDex beta: privacy

Short version: your photos stay on your phone, the server keeps only what the game needs, and nothing is used for training
without asking you first.

## What leaves your phone

- **Photos you identify** are sent to the AutoDex server over HTTPS, checked by the model, and **discarded**. The server does
  not save them. It keeps only a short fingerprint of each photo (64 bits) so the same photo cannot be claimed twice.
- **Account:** your username, a password hash (Argon2id), your chosen region (one of five broad markets) and your game
  progress: catches, XP and achievements.
- **Network address:** used briefly for rate limiting. It is not stored with your account.

## What does not

No email, phone number, contacts, GPS location, device identifiers, advertising IDs or analytics. No third-party services or
trackers in the app.

## On your phone

Garage photos and cards are kept in AutoDex's private storage, with number plates covered where the detector finds them.
They are not included in phone backups or transfers to a new phone. **Logging out deletes them**, and AutoDex warns first
if anything would be lost. Your sign-in token is encrypted with a key held by Android's secure key store.

## Who can see what

Friends you add see your username, level, XP and region on the leaderboard. Nothing is public, and sharing a card is
always your own action.

## Training

Tester photos are **not** used to train the model. If that ever changes, it will need your explicit, separate consent for
each photo, which you can withdraw. No such option exists in this version.

## Deleting your data

**Me → Delete account** (needs your password) removes everything the server holds about you, at once. Uninstalling the app
removes its photos from the phone. Questions: ask the person who invited you, or open an issue.

This beta is run privately by one person for invited friends, not by a company.
