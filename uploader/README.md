# AIStockBazar Uploader

A Windows app that turns a folder of images with random names into a searchable catalogue. Claude Code,
running on your PC, writes each image's title, description, category, tags, moods and type; the app then
sends the images to the website, which only shows them.

## Before the first start

- Python 3.10 or newer from python.org.
- Claude Code, installed. The app shows whether it is signed in; **Sign in to Claude** opens Claude Code's own sign-in
  in the browser. Use an account with a paid Claude plan.
- An owner or contributor account on the website (Admin > Team).

Double-click **StartUploader.bat**. The first start takes about a minute to set itself up.

## Use

1. Sign in with your website account.
2. **Choose folder**: a downloaded folder, or your drive in Google Drive for desktop. Sub-folders are included.
   Drive files that are only online are downloaded as they are read, so the first look can take a while.
3. Write what you know about the images (place, event). Claude is told not to guess these.
4. Press **Start**.

Images Claude has doubts about, and those with a recognisable person, are saved as drafts: look at them in the
website's Library (**Needs a look**) and publish them there. Images that fit no
category wait in the list; double-click one to edit it. To check everything first, untick "Upload each image as
soon as it is described".

You can stop at any time. Choose the same folder again and it carries on: images already on the site are skipped, and
nothing is read by Claude twice. When your Claude plan's limit is reached, or the
internet drops, the app waits and goes on by itself. If extra usage is switched on for your plan, at most one call goes
to it before the app waits.

To have an image described again after changing the note or the model, select it and press **Let Claude read it again**.
HEIC, TIFF, GIF and camera raw files are left out: save them as JPEG first.

## How it is kept safe

- It talks to the site over HTTPS only (except localhost). Your password is not stored; the 7-day sign-in is
  encrypted with Windows' own protection for your Windows user.
- It uses the admin API, not the database: the server makes the thumbnails, watermarks and search data, checks
  the account's rights and writes the staff log.
- Claude Code gets 1024 px copies without location data and has no tools, so it cannot open or change files.
- It uses your own Claude Code sign-in and plan. Another person running the app must use their own.

Details are remembered in `%LOCALAPPDATA%\AIStockBazar Uploader`; unexpected problems are written to `problems.log` there.
Tests: `backend\.venv\Scripts\python -m pytest -q uploader/test_core.py`
