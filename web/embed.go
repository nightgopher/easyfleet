package web

import "embed"

// FS embeds the workbench and monitoring static assets so binaries are self-contained.
//
//go:embed *.html *.js *.css *.svg *.png *.webmanifest *.txt *.py
var FS embed.FS
