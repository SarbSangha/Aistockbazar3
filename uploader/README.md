# AIStockBazar Uploader

A Windows app that turns a folder of images with random names into a searchable catalogue. Claude Code,
running on your PC, writes each image's title, description, category, tags, moods and type; the app then
sends the images to the website, which only shows them.

## Before the first start

- Python 3.10 or newer from python.org.
- Claude Code, installed and signed in (open a terminal, run `claude`, sign in).
- An owner or contributor account on the website (Admin > Team).

Double-click **StartUploader.bat**. The first start takes about a minute to set itself up.

## Use

1. Sign in with your website account.
2. **Choose folder**: a downloaded folder, or your drive in Google Drive for desktop. Sub-folders are included.
   Drive files that are only online are downloaded as they are read, so the first look can take a while.
3. Write what you know about the images (place, event). Claude is told not to guess these.
4. Press **Start**.

Images Claude has doubts about are saved as drafts: publish them from the website's Library. Images that fit no
category wait in the list; double-click one to edit it. To check everything first, untick "Upload each image as
soon as it is described".

You can stop at any time. Choose the same folder again and it carries on: images already on the site are skipped, and
nothing is read by Claude twice. When your Claude plan's limit is reached, the app waits for it to reset and goes on.

## How it is kept safe

- It talks to the site over HTTPS only (except localhost). Your password is not stored; the 7-day sign-in is
  encrypted with Windows' own protection for your Windows user.
- It uses the admin API, not the database: the server makes the thumbnails, watermarks and search data, checks
  the account's rights and writes the staff log.
- Claude Code gets 1024 px copies without location data and has no tools, so it cannot open or change files.
- It uses your own Claude Code sign-in and plan. Another person running the app must use their own.

Details are remembered in `%LOCALAPPDATA%\AIStockBazar Uploader`.
Tests: `backend\.venv\Scripts\python -m pytest -q uploader/test_core.py`
