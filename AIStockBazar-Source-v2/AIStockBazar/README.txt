AIStockBazar | Version 2
========================

Run locally
-----------
Extract the ZIP before starting. Open a terminal in the extracted AIStockBazar
folder, alongside dist. With Python 3 installed, run one of these commands.

Windows
    py -m http.server 8000 --bind 127.0.0.1 --directory dist

macOS or Linux
    python3 -m http.server 8000 --bind 127.0.0.1 --directory dist

Open http://127.0.0.1:8000/ in your browser. Press Ctrl+C to stop the server.
Use a local server for image colour matching and canvas downloads. Opening
the HTML file directly may restrict those features in some browsers.

Project files
-------------
dist/index.html             Homepage, navigation and section markup
dist/style.css              Main layout and responsive styles
dist/app.js                 Search, gallery, filters, favourites and Style Match
dist/data.js                Catalogue metadata, image dimensions and collections
dist/studio.js              Colour search, Layout Studio and moodboard exports
dist/studio.css             Additional section and component styles
dist/img/                   Bundled catalogue and banner images
dist/fonts/                 Local fonts, font CSS and licence notices
dist/mark.svg               Brand icon
.openai/hosting.json        Hosting configuration for the original project

Hosting
-------
Serve the contents of dist as the web root on any static host. No build step,
package installation or API key is required. The original hosting configuration
identifies the existing site. For a separate deployment, use the new host's
configuration and access settings. The original site's private access controls
are provided by its host and do not transfer to a different host.

Favourites live in browser storage. Reference colours are compared locally.
Exports are watermarked previews. Commercial licensing, payments and customer
accounts are outside this version. Check image rights before commercial use.
