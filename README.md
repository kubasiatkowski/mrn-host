# mrn-host

Hosting for a private podcast feed. This repo holds only code: each episode's script
arrives in a `repository_dispatch` event, is read aloud with free Edge neural voices
(Piper as fallback), and is published to GitHub Pages under a folder name that is not
stored here. Nothing else is served: the site root is empty.
